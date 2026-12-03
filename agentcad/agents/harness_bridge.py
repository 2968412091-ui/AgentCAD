"""Compatibility bridge connecting AgentCAD to Hunter Harness (with standalone fallback)."""

from __future__ import annotations

import copy
import json
import socket
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agentcad.agents.nl_parser import parse_nl_deterministically
from agentcad.agents.prompts import (
    CADDiagnosisRepairSchema,
    CADVibeTurnSchema,
    build_cad_messages,
)

try:
    from hunter.adapters.codex_exec import CodexExecAdapter
    from hunter.adapters.dsh_headless import DshHeadlessAdapter
    from hunter.adapters.gemini_api import GeminiAPIAdapter, load_budget_guard_module
    from hunter.adapters.manual import ManualAdapter
    from hunter.adapters.openai_compat import OpenAICompatAdapter
    from hunter.core.budget import BudgetLedger
    from hunter.core.cache import AnalysisCache
    from hunter.core.config import HunterConfig, TaskTypeRule, load_all_configs
    from hunter.core.db import Database
    from hunter.core.dispatcher import Dispatcher
    from hunter.core.models import ArtifactRef, ComplexityLevel, Task, TaskStatus
    from hunter.core.state import TaskStateMachine
    from hunter.core.validator import DeterministicValidator, ValidatorRegistry

    HUNTER_AVAILABLE = True
except ImportError:  # pragma: no cover - activated when cloned standalone without parent hunter repo
    HUNTER_AVAILABLE = False

CAD_FORBIDDEN_CLAIMS: tuple[str, ...] = (
    "可直接投入实际生产",
    "无需强度校核",
    "100%不会断裂",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_local_port_open(host: str, port: int, timeout_s: float = 0.2) -> bool:
    """Fast local loopback probe without touching remote hosts."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout_s)
            return sock.connect_ex((host, port)) == 0
    except OSError:
        return False


def _default_hunter_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent.parent


@dataclass(slots=True)
class AgentTurnTelemetry:
    """Structured execution record of an AgentCAD task."""

    task_id: str
    task_type: str
    complexity_level: str
    status: str
    worker_id: str
    model: str
    execution_mode: str  # "hunter_llm" | "deterministic_fallback" | "manual_queue"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    cost_cny: float = 0.0
    cost_usd_equiv: float = 0.0
    latency_ms: int = 0
    fallback_reason: str | None = None


class _StandaloneTaskStore:
    """Lightweight SQLite task & telemetry store used when cloned standalone without Hunter."""

    def __init__(self, db_path: Path, work_root: Path) -> None:
        self.db_path = db_path
        self.work_root = work_root
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY,
                task_type TEXT NOT NULL,
                level TEXT NOT NULL,
                status TEXT NOT NULL,
                worker TEXT,
                title TEXT,
                updated_at TEXT NOT NULL
            );
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS llm_calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                worker_id TEXT NOT NULL,
                model TEXT NOT NULL,
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                completion_tokens INTEGER NOT NULL DEFAULT 0,
                cached_tokens INTEGER NOT NULL DEFAULT 0,
                cost_cny REAL NOT NULL DEFAULT 0.0,
                latency_ms INTEGER NOT NULL DEFAULT 0,
                ts TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def record_task(self, task_id: str, task_type: str, level: str, status: str, worker: str, title: str) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO tasks(task_id, task_type, level, status, worker, title, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (task_id, task_type, level, status, worker, title, _utc_now()),
        )
        self.conn.commit()

    def export_manual_md(self, task_id: str, task_type: str, title: str, payload: dict[str, Any]) -> Path:
        t_dir = self.work_root / "work" / task_id
        t_dir.mkdir(parents=True, exist_ok=True)
        md_path = t_dir / "TASK.md"
        md_path.write_text(
            f"# TASK: {task_id}\n\n- Type: `{task_type}`\n- Title: {title}\n\n```json\n"
            f"{json.dumps(payload, ensure_ascii=False, indent=2)}\n```\n",
            encoding="utf-8",
        )
        return md_path

    def overview(self) -> dict[str, Any]:
        tasks = [
            dict(r)
            for r in self.conn.execute(
                "SELECT task_id, task_type, level, status, worker, title, updated_at FROM tasks ORDER BY rowid DESC LIMIT 25;"
            ).fetchall()
        ]
        calls = [
            dict(r)
            for r in self.conn.execute(
                "SELECT task_id, worker_id, model, prompt_tokens, completion_tokens, cached_tokens, cost_cny, latency_ms, ts FROM llm_calls ORDER BY id DESC LIMIT 50;"
            ).fetchall()
        ]
        return {
            "mode": "standalone_adapter",
            "task_count": len(tasks),
            "tasks": tasks,
            "llm_calls": calls,
            "total_prompt_tokens": sum(int(c["prompt_tokens"]) for c in calls),
            "total_completion_tokens": sum(int(c["completion_tokens"]) for c in calls),
            "total_cost_cny": round(sum(float(c["cost_cny"]) for c in calls), 6),
            "hunter_budget": {"currency": "CNY", "daily_spent": 0.0, "daily_limit": 2.0},
            "gemini_usd_guard": {"spent_usd": 0.0, "daily_limit_usd": 0.5},
        }


def register_cad_validators(registry: Any) -> None:
    """Register deterministic output schemas for AgentCAD worker tasks."""
    registry.register(
        "CADVibeTurn.v1",
        DeterministicValidator(
            CADVibeTurnSchema,
            forbidden_phrases=CAD_FORBIDDEN_CLAIMS,
            require_evidence=False,
        ),
    )
    registry.register(
        "CADDiagnosisRepair.v1",
        DeterministicValidator(
            CADDiagnosisRepairSchema,
            forbidden_phrases=CAD_FORBIDDEN_CLAIMS,
            require_evidence=False,
        ),
    )


class AgentCADHarnessBridge:
    """Reuses hunter.core when present, or falls back to standalone SQLite adapter on clean clones."""

    def __init__(
        self,
        *,
        hunter_root: Path | str | None = None,
        db_path: Path | str | None = None,
        work_root: Path | str | None = None,
        prefer_worker_l3: str | None = None,
        force_standalone: bool = False,
    ) -> None:
        project_root = Path(__file__).resolve().parent.parent.parent
        resolved_hunter = Path(hunter_root).resolve() if hunter_root else _default_hunter_root()
        self.hunter_root = resolved_hunter
        self.work_root = (
            Path(work_root).resolve()
            if work_root is not None
            else (project_root / "artifacts" / "harness_runtime").resolve()
        )
        self.work_root.mkdir(parents=True, exist_ok=True)
        self.db_path = (
            Path(db_path).resolve()
            if db_path is not None
            else (self.work_root / "agentcad_tasks.db")
        )
        self.prefer_worker_l3 = prefer_worker_l3

        has_hunter_configs = (
            HUNTER_AVAILABLE
            and not force_standalone
            and (self.hunter_root / "MODEL_REGISTRY.yaml").exists()
            and (self.hunter_root / "ROUTING.yaml").exists()
            and (self.hunter_root / "BUDGET.yaml").exists()
        )
        self.standalone_mode = not has_hunter_configs

        if self.standalone_mode:
            self._standalone = _StandaloneTaskStore(self.db_path, self.work_root)
            self.db = None
            self.cfg = None
            self.ledger = None
            self.sm = None
            self.cache = None
            self.validators = None
        else:
            self._standalone = None
            self.db = Database(self.db_path)
            self.db.migrate()
            base_cfg = load_all_configs(self.hunter_root)
            self.cfg = self._prepare_cad_capable_config(base_cfg)
            self.ledger = BudgetLedger(
                db=self.db,
                budget_cfg=self.cfg.budget,
                registry_cfg=self.cfg.model_registry,
                quality_ema_alpha=self.cfg.routing.worker_scoring.quality_ema_alpha,
                cold_start_quality=self.cfg.routing.worker_scoring.cold_start_quality,
            )
            self.sm = TaskStateMachine(
                db=self.db,
                budget_ledger=self.ledger,
                routing_cfg=self.cfg.routing,
            )
            self.cache = AnalysisCache(self.db)
            self.validators = ValidatorRegistry()
            register_cad_validators(self.validators)

    def close(self) -> None:
        if self._standalone is not None:
            self._standalone.close()
        elif self.db is not None:
            self.db.close()

    def _prepare_cad_capable_config(self, base_cfg: Any) -> Any:
        cfg = copy.deepcopy(base_cfg)
        tunnel_up = _is_local_port_open("127.0.0.1", 18280)

        cfg.routing.task_types["cad.vibe_turn"] = TaskTypeRule(
            level=ComplexityLevel.L1 if tunnel_up else ComplexityLevel.L2,
            output_schema="CADVibeTurn.v1",
            token_budget=4000,
            cost_budget=0.15,
            timeout_s=90,
            escalate_to=ComplexityLevel.L3,
        )
        cfg.routing.task_types["cad.diagnose_repair"] = TaskTypeRule(
            level=ComplexityLevel.L3,
            output_schema="CADDiagnosisRepair.v1",
            token_budget=12000,
            cost_budget=0.50,
            timeout_s=180,
            fallback="manual",
        )

        for w in cfg.model_registry.workers:
            if w.base_url and "127.0.0.1:18280" in w.base_url and not tunnel_up:
                w.enabled = False
            if w.worker_id in ("lab_qwen3_8b", "lab_qwen3_32b", "gemini_flash"):
                if "cad.vibe_turn" not in w.task_types and "*" not in w.task_types:
                    w.task_types.append("cad.vibe_turn")
            if w.worker_id in ("codex_exec", "gemini_pro"):
                if "cad.diagnose_repair" not in w.task_types and "*" not in w.task_types:
                    w.task_types.append("cad.diagnose_repair")
                if "cad.vibe_turn" not in w.task_types and "*" not in w.task_types:
                    w.task_types.append("cad.vibe_turn")
            if (
                self.prefer_worker_l3
                and w.level == ComplexityLevel.L3
                and w.adapter not in ("manual", "python")
            ):
                if w.worker_id != self.prefer_worker_l3:
                    w.enabled = False

        return cfg

    def _build_dispatcher(self) -> Any:
        def _msg_builder(task: Any, payload: dict[str, Any]) -> list[dict[str, str]]:
            return build_cad_messages(task.task_type, payload, last_error=task.last_error)

        adapters: dict[str, Any] = {}
        for spec in self.cfg.model_registry.workers:
            if not spec.enabled:
                continue
            if spec.adapter == "openai_compat":
                adapters[spec.worker_id] = OpenAICompatAdapter(
                    spec=spec,
                    root_dir=self.work_root,
                    message_builder=_msg_builder,
                )
            elif spec.adapter == "gemini_api":
                adapters[spec.worker_id] = GeminiAPIAdapter(
                    spec=spec,
                    root_dir=self.work_root,
                    message_builder=_msg_builder,
                )
            elif spec.adapter == "codex_exec":
                adapters[spec.worker_id] = CodexExecAdapter(
                    spec=spec,
                    root_dir=self.work_root,
                    message_builder=_msg_builder,
                )
            elif spec.adapter == "dsh_headless":
                adapters[spec.worker_id] = DshHeadlessAdapter(
                    spec=spec,
                    root_dir=self.work_root,
                    message_builder=_msg_builder,
                )

        return Dispatcher(
            db=self.db,
            cfg=self.cfg,
            sm=self.sm,
            budget_ledger=self.ledger,
            cache=self.cache,
            validators=self.validators,
            adapters=adapters,
            root_dir=self.work_root,
        )

    def _fetch_latest_call_telemetry(self, task_id: str) -> dict[str, Any] | None:
        row = self.db.conn.execute(
            """
            SELECT worker_id, model, prompt_tokens, completion_tokens, cached_tokens, cost_cny, latency_ms
            FROM llm_calls
            WHERE task_id = ?
            ORDER BY id DESC LIMIT 1;
            """,
            (task_id,),
        ).fetchone()
        return dict(row) if row is not None else None

    def run_vibe_turn(
        self,
        *,
        user_prompt: str,
        current_params: dict[str, Any] | None,
        reference_script: str,
        use_llm: bool = True,
    ) -> tuple[CADVibeTurnSchema, AgentTurnTelemetry]:
        """Dispatch an NL extraction and Vibe Coding generation task."""
        is_initial = current_params is None
        det_parsed = parse_nl_deterministically(user_prompt, is_initial=is_initial)

        if self.standalone_mode and self._standalone is not None:
            tid = f"t_standalone_{uuid.uuid4().hex[:8]}"
            self._standalone.record_task(
                tid,
                "cad.vibe_turn",
                "L0",
                "DONE",
                "standalone_l0_rules",
                f"CAD Vibe Turn: {user_prompt[:48]}",
            )
            return det_parsed, AgentTurnTelemetry(
                task_id=tid,
                task_type="cad.vibe_turn",
                complexity_level="L0",
                status="DONE",
                worker_id="standalone_l0_rules",
                model="deterministic_nl_parser",
                execution_mode="deterministic_fallback",
                fallback_reason="standalone_without_hunter_repo" if use_llm else "explicit_deterministic_mode",
            )

        rule = self.cfg.routing.task_types["cad.vibe_turn"]
        task = Task(
            task_type="cad.vibe_turn",
            complexity_level=rule.level,
            priority=80,
            required_capabilities=["zh", "json_output"],
            expected_output="CADVibeTurn.v1",
            acceptance_criteria=[
                "JSON Schema CADVibeTurn.v1 check",
                "Only patch modified parameters",
                "No unverified production claims",
            ],
            token_budget=rule.token_budget,
            cost_budget=rule.cost_budget,
            timeout_s=rule.timeout_s,
            retry_limit=0,
            escalation_limit=1,
            title=f"CAD Vibe Turn: {user_prompt[:48]}",
        )
        created = self.sm.create_task(task)
        t_dir = self.work_root / "work" / created.task_id
        t_dir.mkdir(parents=True, exist_ok=True)
        in_path = t_dir / "input.json"
        payload = {
            "mode": "initial" if is_initial else "iterate",
            "user_prompt": user_prompt,
            "current_params": current_params,
            "reference_script": reference_script,
        }
        in_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        self.db.conn.execute(
            "UPDATE tasks SET input_artifacts_json = ? WHERE task_id = ?;",
            (
                json.dumps([ArtifactRef(name="input.json", path=str(in_path)).model_dump()]),
                created.task_id,
            ),
        )
        self.db.conn.commit()

        if not use_llm:
            claimed = self.sm.claim_task(worker_id="l0_rules", lease_grace_s=60)
            if claimed and claimed[0].task_id == created.task_id:
                out_file = t_dir / "result.json"
                out_file.write_text(
                    json.dumps(det_parsed.model_dump(mode="json"), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                self.sm.submit_result(
                    created.task_id,
                    claimed[1],
                    [ArtifactRef(name="result.json", path=str(out_file))],
                )
                self.sm.complete_validation(created.task_id, passed=True)
            return det_parsed, AgentTurnTelemetry(
                task_id=created.task_id,
                task_type="cad.vibe_turn",
                complexity_level="L0",
                status="DONE",
                worker_id="l0_rules",
                model="deterministic_nl_parser",
                execution_mode="deterministic_fallback",
                fallback_reason="explicit_deterministic_mode",
            )

        disp = self._build_dispatcher()
        disp.dispatch_once(max_tasks=5)
        refreshed = self.sm.get_task(created.task_id)
        call_row = self._fetch_latest_call_telemetry(created.task_id)

        if refreshed and refreshed.status == TaskStatus.DONE and refreshed.result_artifacts:
            res_path = Path(refreshed.result_artifacts[0].path)
            if not res_path.is_absolute():
                res_path = self.work_root / res_path
            raw_json = json.loads(res_path.read_text(encoding="utf-8"))
            llm_parsed = CADVibeTurnSchema.model_validate(raw_json)

            for k, v in det_parsed.parameter_patch.items():
                if k not in llm_parsed.parameter_patch or llm_parsed.parameter_patch[k] is None:
                    llm_parsed.parameter_patch[k] = v
            for k, v in det_parsed.relative_adjustments_mm.items():
                if k not in llm_parsed.relative_adjustments_mm and k not in llm_parsed.parameter_patch:
                    llm_parsed.relative_adjustments_mm[k] = v

            cost_cny = float(call_row["cost_cny"]) if call_row else 0.0
            return llm_parsed, AgentTurnTelemetry(
                task_id=created.task_id,
                task_type="cad.vibe_turn",
                complexity_level=refreshed.complexity_level.value,
                status=refreshed.status.value,
                worker_id=str(call_row["worker_id"]) if call_row else (refreshed.assigned_worker or "cache"),
                model=str(call_row["model"]) if call_row else "cached",
                execution_mode="hunter_llm",
                prompt_tokens=int(call_row["prompt_tokens"]) if call_row else 0,
                completion_tokens=int(call_row["completion_tokens"]) if call_row else 0,
                cached_tokens=int(call_row["cached_tokens"]) if call_row else 0,
                cost_cny=round(cost_cny, 6),
                cost_usd_equiv=round(cost_cny / 7.3, 6),
                latency_ms=int(call_row["latency_ms"]) if call_row else 0,
            )

        fb_reason = refreshed.last_error if refreshed else "DISPATCH_UNAVAILABLE"
        return det_parsed, AgentTurnTelemetry(
            task_id=created.task_id,
            task_type="cad.vibe_turn",
            complexity_level=refreshed.complexity_level.value if refreshed else "L2",
            status=refreshed.status.value if refreshed else "FALLBACK",
            worker_id="l0_rules_fallback",
            model="deterministic_nl_parser",
            execution_mode="deterministic_fallback",
            cost_cny=float(call_row["cost_cny"]) if call_row else 0.0,
            cost_usd_equiv=round(float(call_row["cost_cny"]) / 7.3, 6) if call_row else 0.0,
            fallback_reason=fb_reason,
        )

    def dispatch_l3_diagnosis(
        self,
        *,
        user_prompt: str,
        current_params: dict[str, Any],
        failure_summary: str,
        reference_script: str,
        auto_execute: bool = True,
    ) -> tuple[CADDiagnosisRepairSchema | None, AgentTurnTelemetry]:
        """Queue an L3 complex constraint or geometry repair task."""
        payload = {
            "user_prompt": user_prompt,
            "current_params": current_params,
            "failure_summary": failure_summary,
            "reference_script": reference_script,
        }
        if self.standalone_mode and self._standalone is not None:
            tid = f"t_l3_{uuid.uuid4().hex[:8]}"
            title = f"L3 CAD Repair: {failure_summary[:48]}"
            self._standalone.record_task(tid, "cad.diagnose_repair", "L3", "READY", "manual_queue", title)
            self._standalone.export_manual_md(tid, "cad.diagnose_repair", title, payload)
            return None, AgentTurnTelemetry(
                task_id=tid,
                task_type="cad.diagnose_repair",
                complexity_level="L3",
                status="READY",
                worker_id="manual_queue",
                model="pending_l3_claim",
                execution_mode="manual_queue",
            )

        rule = self.cfg.routing.task_types["cad.diagnose_repair"]
        task = Task(
            task_type="cad.diagnose_repair",
            complexity_level=ComplexityLevel.L3,
            priority=95,
            required_capabilities=["zh", "json_output", "reasoning"],
            expected_output="CADDiagnosisRepair.v1",
            acceptance_criteria=[
                "Identify root cause of geometric conflict or B-Rep error",
                "Provide minimal parameter patch or valid CadQuery script",
            ],
            token_budget=rule.token_budget,
            cost_budget=rule.cost_budget,
            timeout_s=rule.timeout_s,
            retry_limit=0,
            escalation_limit=0,
            title=f"L3 CAD Repair: {failure_summary[:48]}",
        )
        created = self.sm.create_task(task)
        t_dir = self.work_root / "work" / created.task_id
        t_dir.mkdir(parents=True, exist_ok=True)
        in_path = t_dir / "input.json"
        in_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        self.db.conn.execute(
            "UPDATE tasks SET input_artifacts_json = ? WHERE task_id = ?;",
            (
                json.dumps([ArtifactRef(name="input.json", path=str(in_path)).model_dump()]),
                created.task_id,
            ),
        )
        self.db.conn.commit()

        if not auto_execute:
            ManualAdapter().export_task_bundle(
                self.sm.get_task(created.task_id) or created, self.work_root
            )
            return None, AgentTurnTelemetry(
                task_id=created.task_id,
                task_type="cad.diagnose_repair",
                complexity_level="L3",
                status="READY",
                worker_id="manual_queue",
                model="pending_l3_claim",
                execution_mode="manual_queue",
            )

        disp = self._build_dispatcher()
        disp.dispatch_once(max_tasks=3)
        refreshed = self.sm.get_task(created.task_id)
        call_row = self._fetch_latest_call_telemetry(created.task_id)
        if refreshed and refreshed.status == TaskStatus.DONE and refreshed.result_artifacts:
            res_path = Path(refreshed.result_artifacts[0].path)
            if not res_path.is_absolute():
                res_path = self.work_root / res_path
            parsed = CADDiagnosisRepairSchema.model_validate(
                json.loads(res_path.read_text(encoding="utf-8"))
            )
            cost_cny = float(call_row["cost_cny"]) if call_row else 0.0
            return parsed, AgentTurnTelemetry(
                task_id=created.task_id,
                task_type="cad.diagnose_repair",
                complexity_level="L3",
                status=refreshed.status.value,
                worker_id=str(call_row["worker_id"]) if call_row else "l3_worker",
                model=str(call_row["model"]) if call_row else "l3_model",
                execution_mode="hunter_llm",
                prompt_tokens=int(call_row["prompt_tokens"]) if call_row else 0,
                completion_tokens=int(call_row["completion_tokens"]) if call_row else 0,
                cached_tokens=int(call_row["cached_tokens"]) if call_row else 0,
                cost_cny=round(cost_cny, 6),
                cost_usd_equiv=round(cost_cny / 7.3, 6),
                latency_ms=int(call_row["latency_ms"]) if call_row else 0,
            )

        return None, AgentTurnTelemetry(
            task_id=created.task_id,
            task_type="cad.diagnose_repair",
            complexity_level="L3",
            status=refreshed.status.value if refreshed else "READY",
            worker_id="manual_queue",
            model="pending_l3_claim",
            execution_mode="manual_queue",
            fallback_reason=refreshed.last_error if refreshed else None,
        )

    def get_telemetry_overview(self) -> dict[str, Any]:
        """Return live task queue counts, cumulative LLM calls, and Gemini USD guard status."""
        if self.standalone_mode and self._standalone is not None:
            # If packaged showcase telemetry JSON exists and standalone DB is empty, surface real showcase stats!
            ov = self._standalone.overview()
            if not ov["llm_calls"]:
                pkg_tel = (
                    Path(__file__).resolve().parent.parent.parent
                    / "artifacts"
                    / "deliverables"
                    / "agent_telemetry_summary.json"
                )
                if pkg_tel.exists():
                    try:
                        return json.loads(pkg_tel.read_text(encoding="utf-8"))
                    except Exception:
                        pass
            return ov

        tasks = self.sm.list_tasks(limit=100)
        calls = [
            dict(r)
            for r in self.db.conn.execute(
                """
                SELECT task_id, worker_id, model, prompt_tokens, completion_tokens,
                       cached_tokens, cost_cny, latency_ms, ts
                FROM llm_calls ORDER BY id DESC LIMIT 50;
                """
            ).fetchall()
        ]
        budget_cny = self.ledger.summary()
        guard_status: dict[str, Any] = {}
        try:
            g_mod = load_budget_guard_module()
            guard_status = (
                g_mod.BudgetedGenAI.status_dict()
                if hasattr(g_mod.BudgetedGenAI, "status_dict")
                else {}
            )
        except Exception:
            pass
        if not guard_status:
            ledger_json = (
                Path.home()
                / ".gemini"
                / "antigravity"
                / "scratch"
                / "gemini-budget-guard"
                / "budget_ledger.json"
            )
            if ledger_json.exists():
                try:
                    guard_status = json.loads(ledger_json.read_text(encoding="utf-8"))
                except Exception:
                    guard_status = {}

        return {
            "mode": "hunter_harness",
            "task_count": len(tasks),
            "tasks": [
                {
                    "task_id": t.task_id,
                    "task_type": t.task_type,
                    "level": t.complexity_level.value,
                    "status": t.status.value,
                    "worker": t.assigned_worker,
                    "title": t.title,
                    "updated_at": t.updated_at,
                }
                for t in tasks[:25]
            ],
            "llm_calls": calls,
            "total_prompt_tokens": sum(int(c["prompt_tokens"]) for c in calls),
            "total_completion_tokens": sum(int(c["completion_tokens"]) for c in calls),
            "total_cost_cny": round(sum(float(c["cost_cny"]) for c in calls), 6),
            "hunter_budget": budget_cny,
            "gemini_usd_guard": guard_status,
        }
