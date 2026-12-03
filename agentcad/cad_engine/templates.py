"""Unified parameter-driven CadQuery 2.x modeling script generator."""

from __future__ import annotations

import difflib
import pprint
from typing import Any

from agentcad.core.schema import FlangeCouplingParams


def generate_flange_coupling_script(
    params: FlangeCouplingParams,
    *,
    version_tag: str = "v1",
    generation_note: str = "Generated from unified FlangeCouplingParams",
) -> str:
    """Generate a standalone, human-readable CadQuery Python script with zero scattered literals.

    All dimensions are read from `params.json` passed via `--params` (or default `DEFAULT_PARAMS`
    mirroring the validated schema snapshot for standalone CLI execution). Feature blocks dynamically
    reflect enabled mechanical features (hub, neck fillet, chamfers, GB/T 1095 keyway, polar holes).
    """
    p_dict: dict[str, Any] = params.model_dump(mode="json")
    formatted_params = pprint.pformat(p_dict, width=100, sort_dicts=False)
    lines: list[str] = [
        '"""Parametric Rigid Flange Coupling — CadQuery 2.x B-Rep Modeling Script.',
        "",
        f"Version: {version_tag}",
        f"Note: {generation_note}",
        "WARNING: Demonstration parametric CAD model only. Requires mechanical strength,",
        "tolerance fit, and load verification before any manufacturing use.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "import argparse",
        "import json",
        "import math",
        "from pathlib import Path",
        "import cadquery as cq",
        "",
        f"DEFAULT_PARAMS = {formatted_params}",
        "",
        "",
        "def _find_coaxial_circle_edges(",
        "    solid: cq.Solid, target_radius: float, target_z_list: list[float], tol: float = 0.05",
        ") -> list[cq.Edge]:",
        '    """Select coaxial circular B-Rep edges matching radius and axial Z plane."""',
        "    matched: list[cq.Edge] = []",
        "    for edge in solid.Edges():",
        '        if edge.geomType() == "CIRCLE":',
        "            c = edge.Center()",
        "            if abs(edge.radius() - target_radius) <= tol and math.hypot(c.x, c.y) <= tol:",
        "                if any(abs(c.z - z_val) <= tol for z_val in target_z_list):",
        "                    matched.append(edge)",
        "    return matched",
        "",
        "",
        "def build_model(params: dict) -> cq.Workplane:",
        '    """Construct parametric flange coupling following machining process order."""',
        '    r_flange = float(params["flange_outer_diameter_mm"]) / 2.0',
        '    t_flange = float(params["flange_thickness_mm"])',
        '    r_hub = float(params["hub_outer_diameter_mm"]) / 2.0',
        '    l_hub = float(params["hub_length_mm"])',
        '    r_bore = float(params["bore_diameter_mm"]) / 2.0',
        '    n_bolts = int(params["bolt_hole_count"])',
        '    r_pcd = float(params["bolt_circle_diameter_mm"]) / 2.0',
        '    bolt_spec = params["bolt_spec"]',
        '    r_bolt = float(bolt_spec["bolt_hole_diameter_mm"]) / 2.0',
        '    c_outer = float(params.get("outer_chamfer_mm", 0.0))',
        '    c_hub = float(params.get("hub_chamfer_mm", 0.0))',
        '    c_bore = float(params.get("bore_chamfer_mm", 0.0))',
        '    r_neck = float(params.get("neck_fillet_mm", 0.0))',
        "    total_h = t_flange + l_hub",
        "",
        "    # Step 1: Turn primary flange disk [Z: 0 -> t_flange]",
        '    part = cq.Workplane("XY").circle(r_flange).extrude(t_flange)',
    ]

    if params.hub_length_mm > 0:
        lines.extend(
            [
                "",
                "    # Step 2: Turn coaxial hub boss [Z: t_flange -> t_flange + l_hub]",
                "    if l_hub > 0.0:",
                "        hub = (",
                '            cq.Workplane("XY")',
                "            .workplane(offset=t_flange)",
                "            .circle(r_hub)",
                "            .extrude(l_hub)",
                "        )",
                "        part = part.union(hub)",
            ]
        )

    if params.neck_fillet_mm > 0 and params.hub_length_mm > 0:
        lines.extend(
            [
                "",
                "    # Step 3: Machine hub-to-flange root stress-relief fillet",
                "    if r_neck > 0.0 and l_hub > 0.0:",
                "        solid = part.val()",
                "        neck_edges = _find_coaxial_circle_edges(solid, r_hub, [t_flange])",
                "        if neck_edges:",
                "            part = cq.Workplane(obj=solid.fillet(r_neck, neck_edges))",
            ]
        )

    if params.outer_chamfer_mm > 0:
        lines.extend(
            [
                "",
                "    # Step 4a: Chamfer flange outer cylindrical rims",
                "    if c_outer > 0.0:",
                "        solid = part.val()",
                "        rim_edges = _find_coaxial_circle_edges(solid, r_flange, [0.0, t_flange])",
                "        if rim_edges:",
                "            part = cq.Workplane(obj=solid.chamfer(c_outer, None, rim_edges))",
            ]
        )

    if params.hub_chamfer_mm > 0 and params.hub_length_mm > 0:
        lines.extend(
            [
                "",
                "    # Step 4b: Chamfer hub end-face outer rim",
                "    if c_hub > 0.0 and l_hub > 0.0:",
                "        solid = part.val()",
                "        hub_end_edges = _find_coaxial_circle_edges(solid, r_hub, [total_h])",
                "        if hub_end_edges:",
                "            part = cq.Workplane(obj=solid.chamfer(c_hub, None, hub_end_edges))",
            ]
        )

    lines.extend(
        [
            "",
            "    # Step 5: Bore coaxial shaft through-hole",
            "    bore_cutter = (",
            '        cq.Workplane("XY")',
            "        .workplane(offset=-1.0)",
            "        .circle(r_bore)",
            "        .extrude(total_h + 2.0)",
            "    )",
            "    part = part.cut(bore_cutter)",
        ]
    )

    if params.bore_chamfer_mm > 0:
        lines.extend(
            [
                "",
                "    # Step 5b: Chamfer shaft bore entry/exit lead-in edges",
                "    if c_bore > 0.0:",
                "        solid = part.val()",
                "        bore_edges = _find_coaxial_circle_edges(solid, r_bore, [0.0, total_h])",
                "        if bore_edges:",
                "            part = cq.Workplane(obj=solid.chamfer(c_bore, None, bore_edges))",
            ]
        )

    if params.keyway_enabled:
        lines.extend(
            [
                "",
                "    # Step 6: Broach GB/T 1095 axial flat keyway slot",
                '    if params.get("keyway_enabled"):',
                '        kw_w = float(params["keyway_width_mm"])',
                '        kw_d = float(params["keyway_depth_mm"])',
                "        slot_h = r_bore + kw_d",
                "        keyway_cutter = (",
                '            cq.Workplane("XY")',
                "            .workplane(offset=-1.0)",
                "            .center(0.0, slot_h / 2.0)",
                "            .rect(kw_w, slot_h)",
                "            .extrude(total_h + 2.0)",
                "        )",
                "        part = part.cut(keyway_cutter)",
            ]
        )

    lines.extend(
        [
            "",
            "    # Step 7: Drill polar bolt circle holes through flange",
            "    for idx in range(n_bolts):",
            "        angle_rad = 2.0 * math.pi * idx / n_bolts",
            "        hx = r_pcd * math.cos(angle_rad)",
            "        hy = r_pcd * math.sin(angle_rad)",
            "        hole_cutter = (",
            '            cq.Workplane("XY")',
            "            .workplane(offset=-1.0)",
            "            .center(hx, hy)",
            "            .circle(r_bolt)",
            "            .extrude(t_flange + 2.0)",
            "        )",
            "        part = part.cut(hole_cutter)",
            "",
            "    return part",
            "",
            "",
            "def main() -> None:",
            "    parser = argparse.ArgumentParser(description='Execute parametric flange coupling build')",
            "    parser.add_argument('--params', type=Path, default=None, help='Path to JSON parameters')",
            "    parser.add_argument('--out-step', type=Path, required=True, help='Output STEP file path')",
            "    parser.add_argument('--out-stl', type=Path, required=True, help='Output STL file path')",
            "    args = parser.parse_args()",
            "",
            "    params = DEFAULT_PARAMS",
            "    if args.params is not None:",
            "        params = json.loads(args.params.read_text(encoding='utf-8'))",
            "",
            "    model = build_model(params)",
            "    args.out_step.parent.mkdir(parents=True, exist_ok=True)",
            "    args.out_stl.parent.mkdir(parents=True, exist_ok=True)",
            "    cq.exporters.export(model, str(args.out_step), exportType='STEP')",
            "    cq.exporters.export(",
            "        model,",
            "        str(args.out_stl),",
            "        exportType='STL',",
            "        tolerance=0.05,",
            "        angularTolerance=0.1,",
            "    )",
            "",
            "",
            'if __name__ == "__main__":',
            "    main()",
            "",
        ]
    )
    return "\n".join(lines)


def compute_code_diff(old_code: str, new_code: str, *, from_ver: str = "prev", to_ver: str = "curr") -> str:
    """Generate unified diff between two CAD modeling script versions."""
    diff_lines = difflib.unified_diff(
        old_code.splitlines(keepends=True),
        new_code.splitlines(keepends=True),
        fromfile=f"{from_ver}/model_script.py",
        tofile=f"{to_ver}/model_script.py",
        n=3,
    )
    return "".join(diff_lines)
