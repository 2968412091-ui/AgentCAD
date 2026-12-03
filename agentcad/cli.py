"""Command-line interface for AgentCAD workflows."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Sequence

from agentcad.agents.harness_bridge import AgentCADHarnessBridge
from agentcad.core.session import DesignSessionManager


def _default_sessions_root() -> Path:
    return (Path(__file__).resolve().parent.parent / "artifacts" / "sessions").resolve()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentcad",
        description="AgentCAD: Natural-language parametric mechanical CAD system",
    )
    parser.add_argument(
        "--harness-root",
        "--hunter-root",
        dest="hunter_root",
        default=None,
        help="Optional root directory of parent multi-agent harness configs (auto-detected if omitted)",
    )
    parser.add_argument(
        "--sessions-root",
        default=str(_default_sessions_root()),
        help="Directory storing AgentCAD session folders",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    vibe_p = sub.add_parser("vibe", help="Run initial design or natural-language iteration")
    vibe_p.add_argument("--session", default="demo_flange_coupling", help="Session ID")
    vibe_p.add_argument("--prompt", required=True, help="Natural-language CAD requirement")
    vibe_p.add_argument(
        "--deterministic",
        action="store_true",
        help="Use zero-token deterministic NL parser instead of online LLM worker",
    )

    rb_p = sub.add_parser("rollback", help="Roll back session to a previous version snapshot")
    rb_p.add_argument("--session", default="demo_flange_coupling", help="Session ID")
    rb_p.add_argument("--to", required=True, dest="target_version", help="Target version ID (e.g. v001)")

    st_p = sub.add_parser("status", help="Show session versions and multi-agent task/token telemetry")
    st_p.add_argument("--session", default="demo_flange_coupling", help="Session ID")

    ui_p = sub.add_parser("ui", help="Launch Streamlit 3D engineering workbench")
    ui_p.add_argument("--port", type=int, default=8505, help="HTTP port for Streamlit UI")
    ui_p.add_argument("--headless", action="store_true", help="Run Streamlit without opening OS browser")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    sessions_root = Path(args.sessions_root).resolve()

    if args.command == "ui":
        app_file = Path(__file__).resolve().parent / "frontend" / "app.py"
        cmd = [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(app_file),
            "--server.port",
            str(args.port),
            "--browser.gatherUsageStats",
            "false",
        ]
        if args.headless:
            cmd.extend(["--server.headless", "true"])
        return subprocess.call(cmd)

    bridge = AgentCADHarnessBridge(hunter_root=args.hunter_root)
    mgr = DesignSessionManager(
        session_dir=sessions_root / args.session,
        bridge=bridge,
        hunter_root=args.hunter_root,
    )
    try:
        if args.command == "vibe":
            rec = mgr.run_iteration(
                args.prompt,
                use_llm=not args.deterministic,
            )
            print(
                json.dumps(
                    {
                        "session_id": mgr.manifest.session_id,
                        "version_id": rec.version_id,
                        "code_origin": rec.code_origin,
                        "validation_passed": rec.validation.passed,
                        "step_path": rec.step_path,
                        "stl_path": rec.stl_path,
                        "measured_metrics": rec.validation.measured_metrics,
                        "param_diffs": [d.model_dump(mode="json") for d in rec.param_diffs],
                        "agent_tasks": rec.agent_tasks,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0 if rec.validation.passed else 1

        if args.command == "rollback":
            rec = mgr.rollback_to(args.target_version)
            print(
                json.dumps(
                    {
                        "session_id": mgr.manifest.session_id,
                        "new_version_id": rec.version_id,
                        "restored_from": args.target_version,
                        "step_path": rec.step_path,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        if args.command == "status":
            active = mgr.get_active_version()
            print(
                json.dumps(
                    {
                        "session_id": mgr.manifest.session_id,
                        "active_version_id": mgr.manifest.active_version_id,
                        "version_count": len(mgr.manifest.versions),
                        "active_metrics": active.validation.measured_metrics if active else None,
                        "telemetry": bridge.get_telemetry_overview(),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
    finally:
        mgr.close()
        bridge.close()

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
