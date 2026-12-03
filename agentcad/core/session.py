"""Session manager for multi-turn NL-to-CAD Vibe Coding, diffs, validation, and rollback."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from agentcad.agents.harness_bridge import AgentCADHarnessBridge, AgentTurnTelemetry
from agentcad.cad_engine.inspector import GeometryInspectionSummary, inspect_exported_geometry
from agentcad.cad_engine.sandbox import execute_cad_in_sandbox
from agentcad.cad_engine.templates import compute_code_diff, generate_flange_coupling_script
from agentcad.core.schema import (
    FlangeCouplingParams,
    ParameterDiffEntry,
    compute_parameter_diff,
)
from agentcad.validators.cad_validator import (
    CADValidationReport,
    validate_full_cad_build,
    validate_parameters_pre_modeling,
)


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class DesignVersionRecord(BaseModel):
    """Immutable record of a single CAD design iteration inside a session."""

    version_id: str
    parent_version_id: str | None = None
    created_at: str = Field(default_factory=_utc_iso)
    user_prompt: str
    intent_type: str
    intent_summary_zh: str
    code_origin: str  # "ai_vibe_codegen" | "parametric_template" | "rollback"
    params: FlangeCouplingParams
    param_diffs: list[ParameterDiffEntry] = Field(default_factory=list)
    engineering_notes: list[str] = Field(default_factory=list)
    script_path: str
    code_diff_path: str
    step_path: str
    stl_path: str
    validation_report_path: str
    validation: CADValidationReport
    agent_tasks: list[dict[str, Any]] = Field(default_factory=list)
    sandbox_elapsed_ms: int = 0


class DesignSessionManifest(BaseModel):
    """Persistent manifest tracking all versions and active pointer for a session."""

    session_id: str
    part_type: str = "flange_coupling"
    created_at: str = Field(default_factory=_utc_iso)
    updated_at: str = Field(default_factory=_utc_iso)
    active_version_id: str | None = None
    versions: list[DesignVersionRecord] = Field(default_factory=list)


def _format_validation_markdown(ver: DesignVersionRecord) -> str:
    lines = [
        f"# CAD 自动几何与工程验证报告 ({ver.version_id})",
        "",
        f"- **生成时间**: `{ver.created_at}`",
        f"- **用户需求**: {ver.user_prompt}",
        f"- **工程意图**: {ver.intent_summary_zh}",
        f"- **代码来源**: `{ver.code_origin}`",
        f"- **综合验收结果**: **{'PASS (通过)' if ver.validation.passed else 'FAIL (未通过)'}**",
        "",
        "## 1. 十项确定性自动检验门禁 (L0, 0 Token)",
        "",
        "| 门禁编号 | 检验项 | 状态 | 实测指标 | 期望标准 | 说明 |",
        "|---|---|---|---|---|---|",
    ]
    for c in ver.validation.checks:
        lines.append(
            f"| `{c.gate_id}` | {c.name_zh} | **{c.status.value}** | {c.measured} | {c.expected} | {c.message} |"
        )
    lines.extend(["", "## 2. 需人工工程复核项（投产前必审）", ""])
    for item in ver.validation.manual_review_items:
        lines.append(f"- **[{item.code}] {item.category_zh}**：{item.reason_zh}")
    lines.extend(["", f"> **免责声明**：{ver.params.design_disclaimer}", ""])
    return "\n".join(lines)


class DesignSessionManager:
    """Coordinates NL parsing, Hunter task dispatch, CAD sandbox build, 10-gate check, and rollback."""

    def __init__(
        self,
        *,
        session_dir: Path | str,
        bridge: AgentCADHarnessBridge | None = None,
        hunter_root: Path | str | None = None,
    ) -> None:
        self.session_dir = Path(session_dir).resolve()
        self.project_root = Path(__file__).resolve().parent.parent.parent
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.session_dir / "manifest.json"
        self._owns_bridge = bridge is None
        self.bridge = bridge or AgentCADHarnessBridge(hunter_root=hunter_root)
        self.manifest = self._load_or_init_manifest()

    def resolve_artifact_path(self, version_id: str, raw_path: str) -> Path:
        """Resolve a stored artifact path portably across different git clone directories."""
        cand = Path(raw_path)
        if cand.is_absolute() and cand.exists():
            return cand
        rel_cand = self.project_root / cand
        if rel_cand.exists():
            return rel_cand
        fallback = self.session_dir / version_id / cand.name
        return fallback

    def _to_portable_path_str(self, target: Path) -> str:
        try:
            return target.resolve().relative_to(self.project_root).as_posix()
        except ValueError:
            return target.as_posix()

    def close(self) -> None:
        if self._owns_bridge:
            self.bridge.close()

    def _load_or_init_manifest(self) -> DesignSessionManifest:
        if self.manifest_path.exists():
            return DesignSessionManifest.model_validate(
                json.loads(self.manifest_path.read_text(encoding="utf-8"))
            )
        manifest = DesignSessionManifest(session_id=self.session_dir.name)
        self._save_manifest(manifest)
        return manifest

    def _save_manifest(self, manifest: DesignSessionManifest | None = None) -> None:
        m = manifest or self.manifest
        m.updated_at = _utc_iso()
        self.manifest_path.write_text(
            json.dumps(m.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get_active_version(self) -> DesignVersionRecord | None:
        if not self.manifest.active_version_id:
            return None
        for v in self.manifest.versions:
            if v.version_id == self.manifest.active_version_id:
                return v
        return self.manifest.versions[-1] if self.manifest.versions else None

    def get_version(self, version_id: str) -> DesignVersionRecord:
        for v in self.manifest.versions:
            if v.version_id == version_id:
                return v
        raise KeyError(f"Unknown version_id: {version_id}")

    def _next_version_id(self) -> str:
        return f"v{len(self.manifest.versions) + 1:03d}"

    def _telemetry_to_dict(self, t: AgentTurnTelemetry) -> dict[str, Any]:
        return {
            "task_id": t.task_id,
            "task_type": t.task_type,
            "complexity_level": t.complexity_level,
            "status": t.status,
            "worker_id": t.worker_id,
            "model": t.model,
            "execution_mode": t.execution_mode,
            "prompt_tokens": t.prompt_tokens,
            "completion_tokens": t.completion_tokens,
            "cached_tokens": t.cached_tokens,
            "cost_cny": t.cost_cny,
            "cost_usd_equiv": t.cost_usd_equiv,
            "latency_ms": t.latency_ms,
            "fallback_reason": t.fallback_reason,
        }

    def run_iteration(
        self,
        user_prompt: str,
        *,
        use_llm: bool = True,
        escalate_on_conflict: bool = True,
    ) -> DesignVersionRecord:
        """Execute a complete NL -> Params -> Codegen -> Sandbox -> 10-Gate Validation cycle."""
        prev_ver = self.get_active_version()
        ver_id = self._next_version_id()
        ver_dir = self.session_dir / ver_id
        ver_dir.mkdir(parents=True, exist_ok=True)

        prev_params = prev_ver.params if prev_ver is not None else None
        prev_script_resolved = (
            self.resolve_artifact_path(prev_ver.version_id, prev_ver.script_path)
            if prev_ver is not None
            else None
        )
        prev_code = (
            prev_script_resolved.read_text(encoding="utf-8")
            if prev_script_resolved is not None and prev_script_resolved.exists()
            else generate_flange_coupling_script(
                FlangeCouplingParams(), version_tag="reference_template"
            )
        )

        # 1. Dispatch NL extraction & Vibe Coding turn via Hunter Harness
        vibe_out, turn_tel = self.bridge.run_vibe_turn(
            user_prompt=user_prompt,
            current_params=prev_params.model_dump(mode="json") if prev_params else None,
            reference_script=prev_code,
            use_llm=use_llm,
        )
        agent_tasks: list[dict[str, Any]] = [self._telemetry_to_dict(turn_tel)]
        notes: list[str] = list(vibe_out.engineering_notes)

        # 2. Merge relative adjustments & parameter patch while preserving untouched fields
        effective_patch = dict(vibe_out.parameter_patch)
        if prev_params is not None and vibe_out.relative_adjustments_mm:
            prev_dump = prev_params.model_dump(mode="json")
            for rel_key, delta_val in vibe_out.relative_adjustments_mm.items():
                if rel_key in prev_dump and isinstance(prev_dump[rel_key], (int, float)):
                    effective_patch[rel_key] = round(float(prev_dump[rel_key]) + float(delta_val), 4)

        if prev_params is None:
            candidate_params = FlangeCouplingParams.synthesize_from_partial(effective_patch)
        else:
            candidate_params, adapt_notes = prev_params.apply_patch(
                effective_patch, auto_adapt_coupled=False
            )
            notes.extend(adapt_notes)

        # 3. L0 Pre-Modeling Engineering Check (+ L2/L3 Escalation if parameter conflict occurs!)
        pre_ok, pre_checks, _ = validate_parameters_pre_modeling(candidate_params)
        if not pre_ok:
            fail_summary = "; ".join(
                f"{c.gate_id}: {c.message}" for c in pre_checks if c.status.value == "FAIL"
            )
            if prev_params is not None:
                # First try deterministic coupled secondary adaptation (e.g. expanding hub OD / PCD)
                adapted_params, adapt_notes = prev_params.apply_patch(
                    effective_patch, auto_adapt_coupled=True
                )
                re_ok, _, _ = validate_parameters_pre_modeling(adapted_params)
                if re_ok:
                    candidate_params = adapted_params
                    notes.extend(adapt_notes)
                    pre_ok = True

            if not pre_ok and escalate_on_conflict:
                notes.append(f"检测到工程约束冲突 ({fail_summary})，升级至 Hunter L3 任务队列排障")
                repair_out, l3_tel = self.bridge.dispatch_l3_diagnosis(
                    user_prompt=user_prompt,
                    current_params=candidate_params.model_dump(mode="json"),
                    failure_summary=fail_summary,
                    reference_script=prev_code,
                    auto_execute=use_llm,
                )
                agent_tasks.append(self._telemetry_to_dict(l3_tel))
                if repair_out is not None and repair_out.repaired_parameter_patch:
                    candidate_params, rep_notes = candidate_params.apply_patch(
                        repair_out.repaired_parameter_patch, auto_adapt_coupled=True
                    )
                    notes.append(f"L3 根因诊断与修复: {repair_out.root_cause_zh}")
                    notes.extend(rep_notes)

        # 4. Execute CAD Modeling Code in Restricted Sandbox + Run 10-Gate Verification
        prev_insp: GeometryInspectionSummary | None = None
        if prev_ver is not None:
            p_step = self.resolve_artifact_path(prev_ver.version_id, prev_ver.step_path)
            p_stl = self.resolve_artifact_path(prev_ver.version_id, prev_ver.stl_path)
            if p_step.exists() and p_stl.exists():
                try:
                    prev_insp = inspect_exported_geometry(
                        step_path=p_step,
                        stl_path=p_stl,
                        expected_bolt_radius_mm=prev_ver.params.bolt_hole_diameter_mm / 2.0,
                        expected_bore_radius_mm=prev_ver.params.bore_diameter_mm / 2.0,
                        density_g_cm3=prev_ver.params.material_density_g_cm3,
                    )
                except Exception:
                    prev_insp = None

        part_stem = f"flange_coupling_{ver_id}"
        code_origin = "parametric_template"
        final_code = generate_flange_coupling_script(
            candidate_params,
            version_tag=ver_id,
            generation_note=vibe_out.intent_summary_zh,
        )

        # Try AI Vibe-Coded script first when provided by LLM worker
        ai_code_candidate = (vibe_out.cadquery_code or "").strip()
        sandbox_res = None
        inspection: GeometryInspectionSummary | None = None
        val_report: CADValidationReport | None = None

        if ai_code_candidate and "def build_model" in ai_code_candidate and "--out-step" in ai_code_candidate:
            ai_try_dir = ver_dir / "_ai_candidate"
            ai_res = execute_cad_in_sandbox(
                script_code=ai_code_candidate,
                params_dict=candidate_params.model_dump(mode="json"),
                output_dir=ai_try_dir,
                part_stem=part_stem,
            )
            if ai_res.success and ai_res.step_path and ai_res.stl_path:
                try:
                    ai_insp = inspect_exported_geometry(
                        step_path=ai_res.step_path,
                        stl_path=ai_res.stl_path,
                        expected_bolt_radius_mm=candidate_params.bolt_hole_diameter_mm / 2.0,
                        expected_bore_radius_mm=candidate_params.bore_diameter_mm / 2.0,
                        density_g_cm3=candidate_params.material_density_g_cm3,
                    )
                    ai_val = validate_full_cad_build(
                        params=candidate_params,
                        inspection=ai_insp,
                        previous_params=prev_params,
                        previous_inspection=prev_insp,
                    )
                    if ai_val.passed:
                        code_origin = "ai_vibe_codegen"
                        final_code = ai_code_candidate
                        # Promote verified artifacts to version root
                        step_dst = ver_dir / f"{part_stem}.step"
                        stl_dst = ver_dir / f"{part_stem}.stl"
                        script_dst = ver_dir / "model_script.py"
                        params_dst = ver_dir / "params.json"
                        shutil.copy2(ai_res.step_path, step_dst)
                        shutil.copy2(ai_res.stl_path, stl_dst)
                        script_dst.write_text(final_code, encoding="utf-8")
                        params_dst.write_text(
                            json.dumps(candidate_params.model_dump(mode="json"), ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                        sandbox_res = ai_res
                        sandbox_res.step_path = step_dst
                        sandbox_res.stl_path = stl_dst
                        sandbox_res.script_path = script_dst
                        inspection = ai_insp
                        val_report = ai_val
                        notes.append("AI 生成的 CadQuery 建模代码通过 AST 安全审计与全部 10 项 B-Rep 几何门禁")
                    else:
                        notes.append("AI 候选代码未通过全部几何门禁，已自动回退至受控参数化特征生成器")
                except Exception as exc:
                    notes.append(f"AI 候选代码几何重检异常 ({type(exc).__name__})，已回退受控特征生成器")
            else:
                notes.append(f"AI 候选代码沙箱拦截/失败 ({ai_res.error_code})，已回退受控特征生成器")
            shutil.rmtree(ai_try_dir, ignore_errors=True)

        if sandbox_res is None or val_report is None:
            sandbox_res = execute_cad_in_sandbox(
                script_code=final_code,
                params_dict=candidate_params.model_dump(mode="json"),
                output_dir=ver_dir,
                part_stem=part_stem,
            )
            if sandbox_res.success and sandbox_res.step_path and sandbox_res.stl_path:
                inspection = inspect_exported_geometry(
                    step_path=sandbox_res.step_path,
                    stl_path=sandbox_res.stl_path,
                    expected_bolt_radius_mm=candidate_params.bolt_hole_diameter_mm / 2.0,
                    expected_bore_radius_mm=candidate_params.bore_diameter_mm / 2.0,
                    density_g_cm3=candidate_params.material_density_g_cm3,
                )
                val_report = validate_full_cad_build(
                    params=candidate_params,
                    inspection=inspection,
                    previous_params=prev_params,
                    previous_inspection=prev_insp,
                )
            else:
                val_report = validate_full_cad_build(
                    params=candidate_params,
                    inspection=None,
                    previous_params=prev_params,
                    previous_inspection=prev_insp,
                    sandbox_error=f"{sandbox_res.error_code}: {sandbox_res.error_message}",
                )

        # 5. Compute parameter & code diffs and write audit trail files
        param_diffs = (
            compute_parameter_diff(prev_params, candidate_params)
            if prev_params is not None
            else []
        )
        old_script_for_diff = (
            prev_script_resolved.read_text(encoding="utf-8")
            if prev_script_resolved is not None and prev_script_resolved.exists()
            else ""
        )
        code_diff_txt = compute_code_diff(
            old_script_for_diff,
            final_code,
            from_ver=prev_ver.version_id if prev_ver else "empty",
            to_ver=ver_id,
        )
        code_diff_path = ver_dir / "code_diff.patch"
        code_diff_path.write_text(code_diff_txt, encoding="utf-8")

        param_diff_path = ver_dir / "param_diff.json"
        param_diff_path.write_text(
            json.dumps([d.model_dump(mode="json") for d in param_diffs], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        val_json_path = ver_dir / "validation_report.json"
        val_json_path.write_text(
            json.dumps(val_report.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        record = DesignVersionRecord(
            version_id=ver_id,
            parent_version_id=prev_ver.version_id if prev_ver else None,
            user_prompt=user_prompt,
            intent_type=vibe_out.intent_type,
            intent_summary_zh=vibe_out.intent_summary_zh,
            code_origin=code_origin,
            params=candidate_params,
            param_diffs=param_diffs,
            engineering_notes=notes,
            script_path=self._to_portable_path_str(sandbox_res.script_path or (ver_dir / "model_script.py")),
            code_diff_path=self._to_portable_path_str(code_diff_path),
            step_path=self._to_portable_path_str(sandbox_res.step_path or (ver_dir / f"{part_stem}.step")),
            stl_path=self._to_portable_path_str(sandbox_res.stl_path or (ver_dir / f"{part_stem}.stl")),
            validation_report_path=self._to_portable_path_str(val_json_path),
            validation=val_report,
            agent_tasks=agent_tasks,
            sandbox_elapsed_ms=sandbox_res.elapsed_ms,
        )

        (ver_dir / "validation_report.md").write_text(
            _format_validation_markdown(record), encoding="utf-8"
        )
        (ver_dir / "agent_turn.json").write_text(
            json.dumps(
                {
                    "version_id": ver_id,
                    "user_prompt": user_prompt,
                    "vibe_output": vibe_out.model_dump(mode="json"),
                    "agent_tasks": agent_tasks,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        self.manifest.versions.append(record)
        self.manifest.active_version_id = ver_id
        self._save_manifest()
        return record

    def rollback_to(self, target_version_id: str) -> DesignVersionRecord:
        """Roll back the active design to an earlier snapshot with zero LLM token spend."""
        target = self.get_version(target_version_id)
        current = self.get_active_version()
        ver_id = self._next_version_id()
        ver_dir = self.session_dir / ver_id
        ver_dir.mkdir(parents=True, exist_ok=True)

        part_stem = f"flange_coupling_{ver_id}"
        step_dst = ver_dir / f"{part_stem}.step"
        stl_dst = ver_dir / f"{part_stem}.stl"
        script_dst = ver_dir / "model_script.py"
        params_dst = ver_dir / "params.json"

        shutil.copy2(self.resolve_artifact_path(target.version_id, target.step_path), step_dst)
        shutil.copy2(self.resolve_artifact_path(target.version_id, target.stl_path), stl_dst)
        shutil.copy2(self.resolve_artifact_path(target.version_id, target.script_path), script_dst)
        params_dst.write_text(
            json.dumps(target.params.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        param_diffs = (
            compute_parameter_diff(current.params, target.params)
            if current is not None
            else []
        )
        cur_script = (
            self.resolve_artifact_path(current.version_id, current.script_path)
            if current is not None
            else None
        )
        old_code = (
            cur_script.read_text(encoding="utf-8")
            if cur_script is not None and cur_script.exists()
            else ""
        )
        new_code = Path(script_dst).read_text(encoding="utf-8")
        code_diff_path = ver_dir / "code_diff.patch"
        code_diff_path.write_text(
            compute_code_diff(
                old_code,
                new_code,
                from_ver=current.version_id if current else "empty",
                to_ver=ver_id,
            ),
            encoding="utf-8",
        )
        val_json_path = ver_dir / "validation_report.json"
        val_json_path.write_text(
            json.dumps(target.validation.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        record = DesignVersionRecord(
            version_id=ver_id,
            parent_version_id=current.version_id if current else target.version_id,
            user_prompt=f"[版本回滚] 恢复至历史版本 {target_version_id}",
            intent_type="rollback",
            intent_summary_zh=f"零 Token 确定性回滚至 {target_version_id} 的已验证参数与几何实体",
            code_origin="rollback",
            params=target.params,
            param_diffs=param_diffs,
            engineering_notes=[f"已从 {current.version_id if current else 'none'} 回滚至 {target_version_id}"],
            script_path=self._to_portable_path_str(script_dst),
            code_diff_path=self._to_portable_path_str(code_diff_path),
            step_path=self._to_portable_path_str(step_dst),
            stl_path=self._to_portable_path_str(stl_dst),
            validation_report_path=self._to_portable_path_str(val_json_path),
            validation=target.validation,
            agent_tasks=[
                {
                    "task_id": f"rollback_{ver_id}",
                    "task_type": "cad.rollback",
                    "complexity_level": "L0",
                    "status": "DONE",
                    "worker_id": "l0_rules",
                    "model": "deterministic_snapshot_restore",
                    "execution_mode": "deterministic_fallback",
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "cost_cny": 0.0,
                    "cost_usd_equiv": 0.0,
                    "latency_ms": 5,
                }
            ],
            sandbox_elapsed_ms=0,
        )
        (ver_dir / "validation_report.md").write_text(
            _format_validation_markdown(record), encoding="utf-8"
        )
        self.manifest.versions.append(record)
        self.manifest.active_version_id = ver_id
        self._save_manifest()
        return record
