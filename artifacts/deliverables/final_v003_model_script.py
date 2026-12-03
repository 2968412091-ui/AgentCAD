"""Parametric Rigid Flange Coupling — CadQuery 2.x B-Rep Modeling Script.

Version: v003
Note: 解析自然语言需求（parameter_update与feature_addition）：更新hub_length_mm，添加倒角和键槽
WARNING: Demonstration parametric CAD model only. Requires mechanical strength,
tolerance fit, and load verification before any manufacturing use.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import cadquery as cq

DEFAULT_PARAMS = {'part_type': 'flange_coupling',
 'part_name': '参数化凸缘法兰联轴器',
 'unit_system': 'mm',
 'material_name': '45# 碳素结构钢 (演示参考)',
 'material_density_g_cm3': 7.85,
 'bore_diameter_mm': 25.0,
 'flange_outer_diameter_mm': 100.0,
 'flange_thickness_mm': 12.0,
 'hub_outer_diameter_mm': 38.0,
 'hub_length_mm': 30.0,
 'bolt_hole_count': 6,
 'bolt_circle_diameter_mm': 60.5,
 'bolt_spec': {'fastener_standard': 'M6',
               'hole_type': 'clearance_medium',
               'nominal_thread_diameter_mm': 6.0,
               'tap_drill_diameter_mm': 5.0,
               'clearance_diameter_mm': 6.6,
               'bolt_hole_diameter_mm': 6.6},
 'outer_chamfer_mm': 1.2,
 'hub_chamfer_mm': 1.2,
 'bore_chamfer_mm': 1.2,
 'neck_fillet_mm': 1.5,
 'keyway_enabled': True,
 'keyway_width_mm': 8.0,
 'keyway_depth_mm': 3.3,
 'design_disclaimer': '本模型为参数化设计演示件，未经扭矩载荷、材料强度、公差配合及动平衡校核，不得直接投入实际生产。'}


def _find_coaxial_circle_edges(
    solid: cq.Solid, target_radius: float, target_z_list: list[float], tol: float = 0.05
) -> list[cq.Edge]:
    """Select coaxial circular B-Rep edges matching radius and axial Z plane."""
    matched: list[cq.Edge] = []
    for edge in solid.Edges():
        if edge.geomType() == "CIRCLE":
            c = edge.Center()
            if abs(edge.radius() - target_radius) <= tol and math.hypot(c.x, c.y) <= tol:
                if any(abs(c.z - z_val) <= tol for z_val in target_z_list):
                    matched.append(edge)
    return matched


def build_model(params: dict) -> cq.Workplane:
    """Construct parametric flange coupling following machining process order."""
    r_flange = float(params["flange_outer_diameter_mm"]) / 2.0
    t_flange = float(params["flange_thickness_mm"])
    r_hub = float(params["hub_outer_diameter_mm"]) / 2.0
    l_hub = float(params["hub_length_mm"])
    r_bore = float(params["bore_diameter_mm"]) / 2.0
    n_bolts = int(params["bolt_hole_count"])
    r_pcd = float(params["bolt_circle_diameter_mm"]) / 2.0
    bolt_spec = params["bolt_spec"]
    r_bolt = float(bolt_spec["bolt_hole_diameter_mm"]) / 2.0
    c_outer = float(params.get("outer_chamfer_mm", 0.0))
    c_hub = float(params.get("hub_chamfer_mm", 0.0))
    c_bore = float(params.get("bore_chamfer_mm", 0.0))
    r_neck = float(params.get("neck_fillet_mm", 0.0))
    keyway_enabled = bool(params.get("keyway_enabled", False))
    kw = float(params.get("keyway_width_mm", 8.0))
    kh = float(params.get("keyway_depth_mm", 3.3))
    total_h = t_flange + l_hub

    # Step 1: Turn primary flange disk [Z: 0 -> t_flange]
    part = cq.Workplane("XY").circle(r_flange).extrude(t_flange)

    # Step 2: Turn coaxial hub boss [Z: t_flange -> t_flange + l_hub]
    if l_hub > 0.0:
        hub = (
            cq.Workplane("XY")
            .workplane(offset=t_flange)
            .circle(r_hub)
            .extrude(l_hub)
        )
        part = part.union(hub)

    # Step 3: Machine hub-to-flange root stress-relief fillet
    solid = part.val()
    if r_neck > 0.0 and l_hub > 0.0:
        neck_edges = _find_coaxial_circle_edges(solid, r_hub, [t_flange])
        if neck_edges:
            part = cq.Workplane(obj=solid.fillet(r_neck, neck_edges))
            solid = part.val()

    # Step 4: Bore coaxial shaft through-hole
    bore_cutter = (
        cq.Workplane("XY")
        .workplane(offset=-1.0)
        .circle(r_bore)
        .extrude(total_h + 2.0)
    )
    part = part.cut(bore_cutter)
    solid = part.val()

    # Step 5: Add keyway feature if enabled (GB/T 1095)
    if keyway_enabled:
        # Keyway cutter extending along Z axis through the entire coupling
        kw_half = kw / 2.0
        kw_depth_from_center = r_bore + kh - kw_half
        keyway_cutter = (
            cq.Workplane("XY")
            .workplane(offset=-2.0)
            .rect(kw, r_bore * 2.0 + kh + 5.0)
            .extrude(total_h + 4.0)
        )
        # Position the cutter so it intersects the bore appropriately
        # Using rect centered at origin, then translate or union/cut
        # Standard keyway: centered on Y, cutting upwards from shaft center
        keyway_cutter = (
            cq.Workplane("XY")
            .workplane(offset=-2.0)
            .box(kw, r_bore * 2.0 + kh + 5.0, total_h + 4.0)
            .translate((0.0, r_bore + kh / 2.0 - kw_half / 2.0, (total_h + 4.0)/2.0 - 2.0))
        )
        # Simpler robust keyway cutter: box positioned at top of bore
        keyway_box = (
            cq.Workplane("XY")
            .workplane(offset=-2.0)
            .center(0.0, r_bore - kw_half)
            .box(kw, kh + kw_half + 2.0, total_h + 4.0, combine=True)
        )
        part = part.cut(keyway_box)
        solid = part.val()

    # Step 6: Drill polar bolt circle holes through flange
    for idx in range(n_bolts):
        angle_rad = 2.0 * math.pi * idx / n_bolts
        hx = r_pcd * math.cos(angle_rad)
        hy = r_pcd * math.sin(angle_rad)
        hole_cutter = (
            cq.Workplane("XY")
            .workplane(offset=-1.0)
            .center(hx, hy)
            .circle(r_bolt)
            .extrude(t_flange + 2.0)
        )
        part = part.cut(hole_cutter)
    solid = part.val()

    # Step 7: Apply Chamfers (Outer flange, Hub end, Bore entrance)
    if c_outer > 0.0:
        outer_edges = _find_coaxial_circle_edges(solid, r_flange, [t_flange])
        if outer_edges:
            try:
                part = cq.Workplane(obj=solid.chamfer(c_outer, outer_edges))
                solid = part.val()
            except Exception:
                pass

    if c_hub > 0.0:
        hub_edges = _find_coaxial_circle_edges(solid, r_hub, [total_h])
        if hub_edges:
            try:
                part = cq.Workplane(obj=solid.chamfer(c_hub, hub_edges))
                solid = part.val()
            except Exception:
                pass

    if c_bore > 0.0:
        bore_edges_bottom = _find_coaxial_circle_edges(solid, r_bore, [0.0])
        bore_edges_top = _find_coaxial_circle_edges(solid, r_bore, [total_h])
        all_bore_edges = bore_edges_bottom + bore_edges_top
        if all_bore_edges:
            try:
                part = cq.Workplane(obj=solid.chamfer(c_bore, all_bore_edges))
                solid = part.val()
            except Exception:
                pass

    return part


def main() -> None:
    parser = argparse.ArgumentParser(description='Execute parametric flange coupling build')
    parser.add_argument('--params', type=Path, default=None, help='Path to JSON parameters')
    parser.add_argument('--out-step', type=Path, required=True, help='Output STEP file path')
    parser.add_argument('--out-stl', type=Path, required=True, help='Output STL file path')
    args = parser.parse_args()

    params = DEFAULT_PARAMS
    if args.params is not None:
        params = json.loads(args.params.read_text(encoding='utf-8'))

    model = build_model(params)
    args.out_step.parent.mkdir(parents=True, exist_ok=True)
    args.out_stl.parent.mkdir(parents=True, exist_ok=True)
    cq.exporters.export(model, str(args.out_step), exportType='STEP')
    cq.exporters.export(
        model,
        str(args.out_stl),
        exportType='STL',
        tolerance=0.05,
        angularTolerance=0.1,
    )


if __name__ == "__main__":
    main()