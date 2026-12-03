"""End-to-end real showcase runner: executes 3-round Vibe Coding + L3 conflict diagnosis + comparison plots."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import trimesh
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

from agentcad.agents.harness_bridge import AgentCADHarnessBridge
from agentcad.cad_engine.templates import generate_flange_coupling_script
from agentcad.core.schema import FlangeCouplingParams
from agentcad.core.session import DesignSessionManager

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HUNTER_ROOT = PROJECT_ROOT.parent
SHOWCASE_SESSION_DIR = PROJECT_ROOT / "artifacts" / "sessions" / "showcase_flange_coupling"
DELIVERABLES_DIR = PROJECT_ROOT / "artifacts" / "deliverables"


def render_stl_comparison_figure(stl_entries: list[tuple[str, Path, str]], out_png: Path) -> None:
    """Render genuine multi-version 3D STL meshes side-by-side to a crisp engineering PNG."""
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig = plt.figure(figsize=(15.5, 5.4), dpi=160, facecolor="#0f172a")
    max_half_span = 58.0

    for idx, (title, stl_path, subtitle) in enumerate(stl_entries):
        ax = fig.add_subplot(1, len(stl_entries), idx + 1, projection="3d", facecolor="#0f172a")
        mesh = trimesh.load(str(stl_path), force="mesh")
        verts = np.asarray(mesh.vertices, dtype=float)
        faces = np.asarray(mesh.faces, dtype=int)
        center = (verts.min(axis=0) + verts.max(axis=0)) * 0.5
        verts_c = verts - center

        # Subsample only if huge; ~14k faces renders cleanly in mpl
        tris = verts_c[faces]
        normals = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
        norms_len = np.linalg.norm(normals, axis=1, keepdims=True) + 1e-9
        normals = normals / norms_len
        light_dir = np.array([0.48, 0.55, 0.68])
        intensity = np.clip(0.32 + 0.65 * np.abs(normals @ light_dir), 0.2, 0.98)
        face_colors = np.column_stack(
            [
                0.42 * intensity,
                0.62 * intensity,
                0.86 * intensity,
                np.ones_like(intensity),
            ]
        )

        poly = Poly3DCollection(tris, facecolors=face_colors, edgecolors="none", linewidths=0.0)
        ax.add_collection3d(poly)
        ax.set_xlim(-max_half_span, max_half_span)
        ax.set_ylim(-max_half_span, max_half_span)
        ax.set_zlim(-max_half_span * 0.65, max_half_span * 0.65)
        ax.set_box_aspect((1.0, 1.0, 0.65))
        ax.view_init(elev=28, azim=38)

        ax.xaxis.pane.fill = False
        ax.yaxis.pane.fill = False
        ax.zaxis.pane.fill = False
        ax.grid(True, color="#334155", linestyle=":", linewidth=0.5)
        ax.tick_params(colors="#94a3b8", labelsize=7)
        ax.set_xlabel("X (mm)", color="#94a3b8", fontsize=8)
        ax.set_ylabel("Y (mm)", color="#94a3b8", fontsize=8)
        ax.set_zlabel("Z (mm)", color="#94a3b8", fontsize=8)
        ax.set_title(f"{title}\n{subtitle}", color="#f8fafc", fontsize=10.5, pad=10)

    fig.suptitle(
        "AgentCAD 自然语言三轮迭代真实 OpenCASCADE B-Rep 导出模型对比 (统一比例尺)",
        color="#f8fafc",
        fontsize=13,
        y=0.97,
    )
    plt.tight_layout(rect=[0, 0.02, 1, 0.92])
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(out_png), dpi=160, facecolor=fig.get_facecolor())
    plt.close(fig)


def main() -> None:
    # Clean fresh showcase session for reproducible real telemetry
    if SHOWCASE_SESSION_DIR.exists():
        shutil.rmtree(SHOWCASE_SESSION_DIR)
    DELIVERABLES_DIR.mkdir(parents=True, exist_ok=True)

    # Clear previous runtime DB so showcase telemetry reflects exact real runs
    runtime_dir = PROJECT_ROOT / "artifacts" / "harness_runtime"
    if runtime_dir.exists():
        shutil.rmtree(runtime_dir)

    bridge = AgentCADHarnessBridge(hunter_root=HUNTER_ROOT, prefer_worker_l3="gemini_pro")
    mgr = DesignSessionManager(
        session_dir=SHOWCASE_SESSION_DIR,
        bridge=bridge,
        hunter_root=HUNTER_ROOT,
    )
    try:
        prompts = [
            "设计一个轴径20mm、法兰外径80mm、4个均布螺栓安装孔的法兰联轴器。",
            "将轴径增加至25mm，法兰外径增加至100mm，螺栓孔数量增加至6个。",
            "增加轮毂长度8mm，并为法兰外缘、轮毂端面及轴孔口添加1.2mm倒角，同时启用平键槽。",
        ]
        records = []
        for idx, p_text in enumerate(prompts, start=1):
            print(f"\n=== Running Showcase Iteration {idx}: {p_text} ===")
            rec = mgr.run_iteration(p_text, use_llm=True)
            print(
                f"  -> {rec.version_id} | origin={rec.code_origin} | passed={rec.validation.passed} | "
                f"metrics={rec.validation.measured_metrics}"
            )
            assert rec.validation.passed, f"Iteration {idx} failed validation!"
            records.append(rec)

        # Also exercise a real L3 conflict diagnosis task via Hunter's L3 queue!
        print("\n=== Exercising L3 Parameter Conflict Diagnosis via Hunter Queue ===")
        conflict_params = FlangeCouplingParams(
            bore_diameter_mm=25.0,
            hub_outer_diameter_mm=52.0,
            flange_outer_diameter_mm=100.0,
            flange_thickness_mm=12.0,
            hub_length_mm=30.0,
            bolt_hole_count=6,
            bolt_circle_diameter_mm=56.0,  # Intentionally collides with hub_od=52!
        )
        l3_diag, l3_tel = bridge.dispatch_l3_diagnosis(
            user_prompt="将轮毂外径加大到52mm，保持原来56mm的螺栓分布圆直径",
            current_params=conflict_params.model_dump(mode="json"),
            failure_summary="G04_WALL_AND_CLEARANCE: 螺栓孔内缘距轮毂根部圆角净距 -2.80mm < 2.0mm（发生干涉）",
            reference_script=generate_flange_coupling_script(conflict_params),
            auto_execute=True,
        )
        print("  -> L3 task:", l3_tel.task_id, l3_tel.worker_id, l3_tel.status)
        if l3_diag is not None:
            print("  -> L3 root cause:", l3_diag.root_cause_zh)
            print("  -> L3 patch:", l3_diag.repaired_parameter_patch)

        # Copy canonical deliverable CAD files & reports into artifacts/deliverables/
        v1, v2, v3 = records[0], records[1], records[2]
        shutil.copy2(v1.step_path, DELIVERABLES_DIR / "initial_v001_flange_coupling.step")
        shutil.copy2(v1.stl_path, DELIVERABLES_DIR / "initial_v001_flange_coupling.stl")
        shutil.copy2(v3.step_path, DELIVERABLES_DIR / "final_v003_flange_coupling.step")
        shutil.copy2(v3.stl_path, DELIVERABLES_DIR / "final_v003_flange_coupling.stl")
        shutil.copy2(v3.script_path, DELIVERABLES_DIR / "final_v003_model_script.py")
        (DELIVERABLES_DIR / "final_v003_params.json").write_text(
            v3.params.model_dump_json(indent=2), encoding="utf-8"
        )
        shutil.copy2(
            Path(v3.validation_report_path).with_suffix(".md"),
            DELIVERABLES_DIR / "final_v003_validation_report.md",
        )

        # Render 3-stage comparison image from real exported STL files
        comp_png = DELIVERABLES_DIR / "model_evolution_v1_v2_v3.png"
        render_stl_comparison_figure(
            [
                (
                    "v001 初始设计",
                    Path(v1.stl_path),
                    f"d={v1.params.bore_diameter_mm}mm, D={v1.params.flange_outer_diameter_mm}mm, {v1.params.bolt_hole_count}x{v1.params.bolt_hole_diameter_mm}mm孔",
                ),
                (
                    "v002 尺寸与孔系扩容",
                    Path(v2.stl_path),
                    f"d={v2.params.bore_diameter_mm}mm, D={v2.params.flange_outer_diameter_mm}mm, {v2.params.bolt_hole_count}孔 (保留盘厚/毂长)",
                ),
                (
                    "v003 轮毂加长+倒角+键槽",
                    Path(v3.stl_path),
                    f"Lh={v3.params.hub_length_mm}mm, C={v3.params.outer_chamfer_mm}mm, GB/T 1095 键槽",
                ),
            ],
            comp_png,
        )
        print("Saved comparison image:", comp_png)

        telemetry = bridge.get_telemetry_overview()
        (DELIVERABLES_DIR / "agent_telemetry_summary.json").write_text(
            json.dumps(telemetry, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            "Telemetry summary: tasks=",
            telemetry["task_count"],
            "prompt_tok=",
            telemetry["total_prompt_tokens"],
            "comp_tok=",
            telemetry["total_completion_tokens"],
            "cost_cny=",
            telemetry["total_cost_cny"],
        )
    finally:
        mgr.close()
        bridge.close()


if __name__ == "__main__":
    main()
