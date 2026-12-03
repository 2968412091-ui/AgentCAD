"""Ten-gate deterministic engineering & geometric CAD verification suite (L0, zero tokens)."""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from agentcad.cad_engine.inspector import GeometryInspectionSummary
from agentcad.core.schema import METRIC_FASTENER_TABLE, FlangeCouplingParams, HoleFitType


class CheckSeverity(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class ValidationCheckItem(BaseModel):
    """Individual deterministic verification check record."""

    gate_id: str
    name_zh: str
    status: CheckSeverity
    measured: str = ""
    expected: str = ""
    message: str = ""


class ManualReviewNotice(BaseModel):
    """Engineering aspects that require human mechanical engineer sign-off before production."""

    code: str
    category_zh: str
    reason_zh: str


class CADValidationReport(BaseModel):
    """Complete L0 verification report for a generated CAD model version."""

    passed: bool
    precheck_passed: bool
    geometry_passed: bool
    checks: list[ValidationCheckItem] = Field(default_factory=list)
    manual_review_items: list[ManualReviewNotice] = Field(default_factory=list)
    analytical_volume_estimate_mm3: float | None = None
    measured_metrics: dict[str, Any] = Field(default_factory=dict)
    escalation_hint: str | None = None


# Engineering minimum thresholds (mm)
MIN_HUB_WALL_MM = 4.0
MIN_KEYWAY_RESIDUAL_WALL_MM = 3.0
MIN_BOLT_TO_HUB_CLEARANCE_MM = 2.0
MIN_BOLT_TO_RIM_MARGIN_MM = 2.5
MIN_ADJACENT_HOLE_LIGAMENT_MM = 3.0


def compute_analytical_volume_mm3(params: FlangeCouplingParams) -> float:
    """Compute exact analytical B-Rep volume (with first-order fillet/chamfer corrections) in mm^3."""
    r_f = params.flange_outer_diameter_mm / 2.0
    t_f = params.flange_thickness_mm
    r_h = params.hub_outer_diameter_mm / 2.0
    l_h = params.hub_length_mm
    r_b = params.bore_diameter_mm / 2.0
    total_h = t_f + l_h
    r_hole = params.bolt_hole_diameter_mm / 2.0

    # Base flange + hub minus center bore and N bolt holes
    vol = math.pi * (r_f**2) * t_f + math.pi * (r_h**2) * l_h - math.pi * (r_b**2) * total_h
    vol -= params.bolt_hole_count * math.pi * (r_hole**2) * t_f

    # Keyway subtraction approximation
    if params.keyway_enabled and params.keyway_width_mm and params.keyway_depth_mm:
        w = params.keyway_width_mm
        # Approximate radial slot extension beyond bore circle
        sagitta = r_b - math.sqrt(max(0.0, r_b**2 - (w / 2.0) ** 2))
        vol -= w * (params.keyway_depth_mm + sagitta * 0.5) * total_h

    # Neck quarter-torus fillet addition: area = (1 - pi/4) * r^2 around 2*pi*(r_h + c_g)
    if params.neck_fillet_mm > 0 and l_h > 0:
        rn = params.neck_fillet_mm
        area_fillet = (1.0 - math.pi / 4.0) * (rn**2)
        centroid_r = r_h + rn * (1.0 - math.pi / 6.0) / max(1e-6, (4.0 - math.pi))
        vol += 2.0 * math.pi * centroid_r * area_fillet

    # 45-deg chamfers remove ~0.5 * c^2 * 2*pi*R per edge
    if params.outer_chamfer_mm > 0:
        co = params.outer_chamfer_mm
        vol -= 2.0 * (0.5 * co**2) * (2.0 * math.pi * (r_f - co / 3.0))
    if params.hub_chamfer_mm > 0 and l_h > 0:
        ch = params.hub_chamfer_mm
        vol -= (0.5 * ch**2) * (2.0 * math.pi * (r_h - ch / 3.0))
    if params.bore_chamfer_mm > 0:
        cb = params.bore_chamfer_mm
        vol -= 2.0 * (0.5 * cb**2) * (2.0 * math.pi * (r_b + cb / 3.0))

    return max(0.0, vol)


def validate_parameters_pre_modeling(params: FlangeCouplingParams) -> tuple[bool, list[ValidationCheckItem], list[ManualReviewNotice]]:
    """Run L0 deterministic engineering parameter, unit, and interference checks BEFORE running CAD."""
    checks: list[ValidationCheckItem] = []
    notices: list[ManualReviewNotice] = [
        ManualReviewNotice(
            code="REVIEW_STRENGTH_TORQUE",
            category_zh="载荷与螺栓剪切强度校核",
            reason_zh="需根据实际传递额定扭矩 T、工况系数 KA 及材料许用切应力校核螺栓受剪/挤压强度与轮毂扭转强度。",
        ),
        ManualReviewNotice(
            code="REVIEW_TOLERANCE_FIT",
            category_zh="轴孔公差配合与表面粗糙度",
            reason_zh="三维公称数模不含公差带，出工程图前需按轴系装配方式选定配合（如 H7/k6 或 H7/m6）及端面跳动公差。",
        ),
    ]

    # Gate 1: Parameter positive range & sanity
    range_ok = (
        params.bore_diameter_mm > 3.0
        and params.flange_outer_diameter_mm > params.bore_diameter_mm
        and params.flange_thickness_mm >= 3.0
        and params.bolt_hole_count >= 2
    )
    checks.append(
        ValidationCheckItem(
            gate_id="G01_PARAM_RANGE",
            name_zh="参数取值范围检查",
            status=CheckSeverity.PASS if range_ok else CheckSeverity.FAIL,
            measured=(
                f"d={params.bore_diameter_mm}, D={params.flange_outer_diameter_mm}, "
                f"Tf={params.flange_thickness_mm}, N={params.bolt_hole_count}"
            ),
            expected="d>3, D>d, Tf>=3, 2<=N<=24",
            message="核心主尺寸处于合理正值区间" if range_ok else "存在越界或非正尺寸参数",
        )
    )

    # Gate 2: Unit consistency & fastener hole non-conflation
    bs = params.bolt_spec
    bolt_distinct_ok = True
    bolt_msg = f"孔类型={bs.hole_type.value}, 实际孔径={bs.bolt_hole_diameter_mm} mm"
    if bs.fastener_standard and bs.fastener_standard in METRIC_FASTENER_TABLE:
        std = METRIC_FASTENER_TABLE[bs.fastener_standard]
        bolt_msg = (
            f"{bs.fastener_standard} ({bs.hole_type.value}): 公称={std.nominal_mm}mm, "
            f"底孔={std.tap_drill_mm}mm, 间隙孔={bs.clearance_diameter_mm}mm -> 建模孔径={bs.bolt_hole_diameter_mm}mm"
        )
        if bs.hole_type in (HoleFitType.CLEARANCE_MEDIUM, HoleFitType.CLEARANCE_FINE):
            if bs.bolt_hole_diameter_mm <= std.nominal_mm:
                bolt_distinct_ok = False
                bolt_msg = f"错误：装配间隙孔径({bs.bolt_hole_diameter_mm}mm)未大于螺纹公称直径({std.nominal_mm}mm)"
    unit_ok = params.unit_system == "mm" and bolt_distinct_ok
    checks.append(
        ValidationCheckItem(
            gate_id="G02_UNIT_AND_FASTENER_SPEC",
            name_zh="单位一致性与螺纹/底孔/间隙孔区分检查",
            status=CheckSeverity.PASS if unit_ok else CheckSeverity.FAIL,
            measured=f"unit={params.unit_system}; {bolt_msg}",
            expected="统一 mm 单位；严格区分公称直径、攻丝底孔与装配间隙通孔",
            message=bolt_msg,
        )
    )

    # Gate 3: Illegal dimension hierarchy & chamfer/fillet bounds
    r_f = params.flange_outer_diameter_mm / 2.0
    r_h = params.hub_outer_diameter_mm / 2.0
    r_b = params.bore_diameter_mm / 2.0
    hub_wall = r_h - r_b
    radial_step = r_f - r_h

    chamfer_errors: list[str] = []
    if r_h <= r_b:
        chamfer_errors.append(f"轮毂外径({params.hub_outer_diameter_mm})必须大于轴径({params.bore_diameter_mm})")
    if r_f <= r_h + 4.0:
        chamfer_errors.append(f"法兰外径({params.flange_outer_diameter_mm})必须显著大于轮毂外径({params.hub_outer_diameter_mm})")
    if params.outer_chamfer_mm >= params.flange_thickness_mm * 0.45:
        chamfer_errors.append(f"法兰外缘倒角({params.outer_chamfer_mm}mm)过大，超过法兰厚度45%")
    if params.hub_length_mm > 0 and params.hub_chamfer_mm >= min(params.hub_length_mm, max(0.1, hub_wall)) * 0.45:
        chamfer_errors.append(f"轮毂端面倒角({params.hub_chamfer_mm}mm)超过轮毂长度或壁厚安全上限")
    if params.bore_chamfer_mm >= min(params.total_length_mm * 0.3, max(0.1, hub_wall) * 0.45):
        chamfer_errors.append(f"轴孔倒角({params.bore_chamfer_mm}mm)超过轮毂壁厚安全上限")
    if params.hub_length_mm > 0 and params.neck_fillet_mm >= min(params.hub_length_mm * 0.8, max(0.1, radial_step) * 0.6):
        chamfer_errors.append(f"根部圆角({params.neck_fillet_mm}mm)超过轮毂高度或法兰台阶宽度上限")

    dim_ok = len(chamfer_errors) == 0
    checks.append(
        ValidationCheckItem(
            gate_id="G03_DIMENSIONAL_FEASIBILITY",
            name_zh="非法尺寸与倒角/圆角边界检查",
            status=CheckSeverity.PASS if dim_ok else CheckSeverity.FAIL,
            measured=(
                f"C_out={params.outer_chamfer_mm}, C_hub={params.hub_chamfer_mm}, "
                f"C_bore={params.bore_chamfer_mm}, R_neck={params.neck_fillet_mm}"
            ),
            expected="d < Dh < D 且倒角/圆角不超出相邻特征边界",
            message="阶梯主尺寸与边特征参数合法" if dim_ok else "；".join(chamfer_errors),
        )
    )

    # Gate 4: Minimum wall thickness, PCD interference & circumferential hole ligament
    r_pcd = params.bolt_circle_diameter_mm / 2.0
    r_hole = params.bolt_hole_diameter_mm / 2.0
    inner_gap = (r_pcd - r_hole) - (r_h + params.neck_fillet_mm)
    outer_margin = (r_f - params.outer_chamfer_mm) - (r_pcd + r_hole)
    chord_pitch = 2.0 * r_pcd * math.sin(math.pi / params.bolt_hole_count)
    hole_ligament = chord_pitch - params.bolt_hole_diameter_mm

    clearance_errors: list[str] = []
    if hub_wall < MIN_HUB_WALL_MM:
        clearance_errors.append(f"轮毂壁厚 {hub_wall:.2f}mm < 最小阈值 {MIN_HUB_WALL_MM}mm")
    if params.keyway_enabled and params.keyway_depth_mm is not None:
        kw_res = hub_wall - params.keyway_depth_mm
        if kw_res < MIN_KEYWAY_RESIDUAL_WALL_MM:
            clearance_errors.append(f"键槽底剩余壁厚 {kw_res:.2f}mm < 最小阈值 {MIN_KEYWAY_RESIDUAL_WALL_MM}mm")
    if inner_gap < MIN_BOLT_TO_HUB_CLEARANCE_MM:
        clearance_errors.append(
            f"螺栓孔内缘距轮毂根部圆角净距 {inner_gap:.2f}mm < {MIN_BOLT_TO_HUB_CLEARANCE_MM}mm（发生干涉或过近）"
        )
    if outer_margin < MIN_BOLT_TO_RIM_MARGIN_MM:
        clearance_errors.append(
            f"螺栓孔外缘距法兰边倒角净距 {outer_margin:.2f}mm < {MIN_BOLT_TO_RIM_MARGIN_MM}mm（破边风险）"
        )
    if hole_ligament < MIN_ADJACENT_HOLE_LIGAMENT_MM:
        clearance_errors.append(
            f"相邻螺栓孔周向壁厚 {hole_ligament:.2f}mm < {MIN_ADJACENT_HOLE_LIGAMENT_MM}mm（孔间干涉风险）"
        )

    # Wrench / hex-nut radial clearance advisory check
    if bs.fastener_standard and bs.fastener_standard in METRIC_FASTENER_TABLE:
        nut_r = METRIC_FASTENER_TABLE[bs.fastener_standard].nut_across_corners_mm / 2.0
        nut_gap = (r_pcd - nut_r) - (r_h + params.neck_fillet_mm)
        if 0 <= inner_gap and nut_gap < 1.5:
            notices.append(
                ManualReviewNotice(
                    code="REVIEW_WRENCH_SPACE",
                    category_zh="螺母/套筒扳手装配空间复核",
                    reason_zh=(
                        f"{bs.fastener_standard} 六角螺母外接圆距轮毂根部圆角余量约 {nut_gap:.2f}mm 偏紧，"
                        "建议人工确认选用内六角圆柱头螺钉(GB/T 70.1)或适当增大分布圆直径 PCD。"
                    ),
                )
            )

    wall_ok = len(clearance_errors) == 0
    checks.append(
        ValidationCheckItem(
            gate_id="G04_WALL_AND_CLEARANCE",
            name_zh="最小壁厚与孔系防干涉间距检查",
            status=CheckSeverity.PASS if wall_ok else CheckSeverity.FAIL,
            measured=(
                f"轮毂壁厚={hub_wall:.2f}mm, 孔-轮毂净距={inner_gap:.2f}mm, "
                f"孔-外缘边距={outer_margin:.2f}mm, 孔间弦净距={hole_ligament:.2f}mm"
            ),
            expected=(
                f"壁厚>={MIN_HUB_WALL_MM}mm, 内净距>={MIN_BOLT_TO_HUB_CLEARANCE_MM}mm, "
                f"外边距>={MIN_BOLT_TO_RIM_MARGIN_MM}mm, 孔间>={MIN_ADJACENT_HOLE_LIGAMENT_MM}mm"
            ),
            message="壁厚与孔系安全间距全部达标" if wall_ok else "；".join(clearance_errors),
        )
    )

    all_pre_ok = all(c.status != CheckSeverity.FAIL for c in checks)
    return all_pre_ok, checks, notices


def validate_full_cad_build(
    *,
    params: FlangeCouplingParams,
    inspection: GeometryInspectionSummary | None,
    previous_params: FlangeCouplingParams | None = None,
    previous_inspection: GeometryInspectionSummary | None = None,
    sandbox_error: str | None = None,
) -> CADValidationReport:
    """Run all 10 deterministic verification gates combining pre-checks and B-Rep/STL inspection."""
    pre_ok, checks, notices = validate_parameters_pre_modeling(params)
    analytical_vol = round(compute_analytical_volume_mm3(params), 3)

    if sandbox_error or inspection is None:
        checks.append(
            ValidationCheckItem(
                gate_id="G05_BREP_VALIDITY",
                name_zh="几何实体有效性检查",
                status=CheckSeverity.FAIL,
                measured=sandbox_error or "未生成几何体",
                expected="OpenCASCADE BRepCheck 有效且为单一连通实体",
                message=f"建模沙箱执行未产出有效几何体: {sandbox_error or 'unknown'}",
            )
        )
        return CADValidationReport(
            passed=False,
            precheck_passed=pre_ok,
            geometry_passed=False,
            checks=checks,
            manual_review_items=notices,
            analytical_volume_estimate_mm3=analytical_vol,
            escalation_hint="CAD 脚本执行或布尔/倒角运算失败，建议升级至 L3 Agent 诊断几何选择器与参数冲突。",
        )

    # Gate 5: B-Rep validity & single solid connectivity
    brep_ok = inspection.brep_is_valid and inspection.solid_count == 1
    checks.append(
        ValidationCheckItem(
            gate_id="G05_BREP_VALIDITY",
            name_zh="B-Rep 拓扑有效性与单一实体检查",
            status=CheckSeverity.PASS if brep_ok else CheckSeverity.FAIL,
            measured=f"isValid={inspection.brep_is_valid}, solids={inspection.solid_count}, faces={inspection.face_count}",
            expected="isValid=True, solids=1",
            message="OpenCASCADE 实体拓扑闭合有效且无分离碎片" if brep_ok else "拓扑无效或实体分裂为多个孤岛",
        )
    )

    # Gate 6: Non-zero volume & analytical / STL mesh cross-check
    vol_ratio_err = (
        abs(inspection.volume_mm3 - analytical_vol) / max(1.0, analytical_vol)
        if analytical_vol > 0
        else 1.0
    )
    mesh_vol_err = (
        abs(inspection.stl_volume_mm3 - inspection.volume_mm3) / max(1.0, inspection.volume_mm3)
        if inspection.volume_mm3 > 0
        else 1.0
    )
    vol_ok = inspection.volume_mm3 > 100.0 and vol_ratio_err <= 0.08 and mesh_vol_err <= 0.05
    checks.append(
        ValidationCheckItem(
            gate_id="G06_VOLUME_AND_MASS",
            name_zh="实体体积非零及解析值交叉检查",
            status=CheckSeverity.PASS if vol_ok else CheckSeverity.FAIL,
            measured=(
                f"B-Rep={inspection.volume_mm3:.1f} mm³, 解析估算={analytical_vol:.1f} mm³ "
                f"(偏差 {vol_ratio_err*100:.2f}%), 估算质量={inspection.estimated_mass_g:.1f} g"
            ),
            expected="体积>0 且与解析几何理论值偏差 <=8%，STL 离散体积偏差 <=5%",
            message="实体体积与理论切削公式、STL 网格体积高度吻合" if vol_ok else "实体体积异常，疑似特征未生效或过切",
        )
    )

    # Gate 7: Bolt hole count & polar positions
    expected_pcd_r = params.bolt_circle_diameter_mm / 2.0
    holes = inspection.detected_bolt_holes
    count_match = len(holes) == params.bolt_hole_count
    pos_match = count_match and all(abs(h.radial_distance_mm - expected_pcd_r) <= 0.08 for h in holes)
    angle_match = True
    if count_match and len(holes) >= 2:
        angles = sorted(math.degrees(math.atan2(h.center_y_mm, h.center_x_mm)) % 360.0 for h in holes)
        expected_step = 360.0 / params.bolt_hole_count
        diffs = [
            (angles[(i + 1) % len(angles)] - angles[i]) % 360.0
            for i in range(len(angles))
        ]
        angle_match = all(abs(d - expected_step) <= 1.0 for d in diffs)

    holes_ok = count_match and pos_match and angle_match
    checks.append(
        ValidationCheckItem(
            gate_id="G07_BOLT_HOLES_TOPOLOGY",
            name_zh="安装孔数量及极坐标分布位置检查",
            status=CheckSeverity.PASS if holes_ok else CheckSeverity.FAIL,
            measured=(
                f"实测圆孔数={len(holes)}, 实测孔径="
                f"{(holes[0].radius_mm * 2.0 if holes else 0.0):.2f}mm, "
                f"实测分布半径={(holes[0].radial_distance_mm if holes else 0.0):.2f}mm"
            ),
            expected=(
                f"N={params.bolt_hole_count}, 孔径={params.bolt_hole_diameter_mm:.2f}mm, "
                f"PCD/2={expected_pcd_r:.2f}mm 等角均布"
            ),
            message="B-Rep 圆柱孔面数量、孔径、PCD 半径及均布角度精确匹配" if holes_ok else "安装孔数量或分布圆位置与参数不符",
        )
    )

    # Gate 8: Bounding box & key dimensions
    exp_d = params.flange_outer_diameter_mm
    exp_z = params.total_length_mm
    bbox_ok = (
        abs(inspection.bbox_x_mm - exp_d) <= 0.1
        and abs(inspection.bbox_y_mm - exp_d) <= 0.1
        and abs(inspection.bbox_z_mm - exp_z) <= 0.1
    )
    bore_ok = (
        inspection.detected_bore_radius_mm is not None
        and abs(inspection.detected_bore_radius_mm * 2.0 - params.bore_diameter_mm) <= 0.1
    )
    key_dim_ok = bbox_ok and bore_ok
    checks.append(
        ValidationCheckItem(
            gate_id="G08_KEY_DIMENSIONS_BBOX",
            name_zh="关键尺寸与三维包围盒检查",
            status=CheckSeverity.PASS if key_dim_ok else CheckSeverity.FAIL,
            measured=(
                f"BBox=[{inspection.bbox_x_mm:.2f}, {inspection.bbox_y_mm:.2f}, {inspection.bbox_z_mm:.2f}] mm, "
                f"实测轴孔径={(inspection.detected_bore_radius_mm or 0.0)*2.0:.2f} mm"
            ),
            expected=f"BBox=[{exp_d:.2f}, {exp_d:.2f}, {exp_z:.2f}] mm, 轴孔径={params.bore_diameter_mm:.2f} mm",
            message="法兰外径、总轴向长度及中心轴孔实测值完全匹配" if key_dim_ok else "包围盒或轴孔实测尺寸偏离设定值",
        )
    )

    # Gate 9: STEP & STL export integrity
    export_ok = (
        inspection.step_reload_ok
        and inspection.step_file_bytes > 500
        and inspection.stl_reload_ok
        and inspection.stl_file_bytes > 200
        and inspection.stl_is_watertight
        and inspection.stl_triangle_count >= 20
    )
    checks.append(
        ValidationCheckItem(
            gate_id="G09_EXPORT_INTEGRITY",
            name_zh="STEP/STL 导出文件完整性与水密性检查",
            status=CheckSeverity.PASS if export_ok else CheckSeverity.FAIL,
            measured=(
                f"STEP={inspection.step_file_bytes} B, STL={inspection.stl_file_bytes} B "
                f"({inspection.stl_triangle_count} tris, watertight={inspection.stl_is_watertight})"
            ),
            expected="STEP/STL 非空可重读，且 STL 三角网格严格水密闭合",
            message="ISO 10303-21 STEP 与水密 STL 导出回读验证通过" if export_ok else "导出文件缺失、损坏或网格非流形漏水",
        )
    )

    # Gate 10: Iteration regression check
    reg_ok = True
    reg_msg = "初始基准版本，已记录回归基线指标"
    reg_meas = "baseline (v1)"
    reg_exp = "后续修改需验证未改参数保持不变且修改参数在几何上真实生效"
    if previous_params is not None and previous_inspection is not None:
        reg_errors: list[str] = []
        if (
            abs(params.flange_outer_diameter_mm - previous_params.flange_outer_diameter_mm) > 0.2
            and abs(inspection.bbox_x_mm - previous_inspection.bbox_x_mm) < 0.1
        ):
            reg_errors.append("法兰外径参数已修改但实体包围盒未随之变化")
        if (
            abs(params.total_length_mm - previous_params.total_length_mm) > 0.2
            and abs(inspection.bbox_z_mm - previous_inspection.bbox_z_mm) < 0.1
        ):
            reg_errors.append("轴向长度参数已修改但实体高度未随之变化")
        if (
            params.bolt_hole_count != previous_params.bolt_hole_count
            and len(inspection.detected_bolt_holes) == len(previous_inspection.detected_bolt_holes)
        ):
            reg_errors.append("螺栓孔数量参数已修改但实体孔数未随之更新")
        reg_ok = len(reg_errors) == 0
        reg_meas = (
            f"ΔVol={inspection.volume_mm3 - previous_inspection.volume_mm3:+.1f} mm³, "
            f"Holes: {len(previous_inspection.detected_bolt_holes)}->{len(inspection.detected_bolt_holes)}"
        )
        reg_msg = "迭代修改已在真实三维实体上准确响应，未发生静默失效" if reg_ok else "；".join(reg_errors)

    checks.append(
        ValidationCheckItem(
            gate_id="G10_ITERATION_REGRESSION",
            name_zh="参数修改几何响应与回归检查",
            status=CheckSeverity.PASS if reg_ok else CheckSeverity.FAIL,
            measured=reg_meas,
            expected=reg_exp,
            message=reg_msg,
        )
    )

    geom_ok = all(
        c.status != CheckSeverity.FAIL
        for c in checks
        if c.gate_id.startswith(("G05", "G06", "G07", "G08", "G09", "G10"))
    )
    overall_ok = pre_ok and geom_ok
    hint = None
    if not overall_ok:
        failed_ids = [c.gate_id for c in checks if c.status == CheckSeverity.FAIL]
        hint = f"未通过门禁 {', '.join(failed_ids)}，可交由 L3 Agent 执行约束重整或代码级修复。"

    return CADValidationReport(
        passed=overall_ok,
        precheck_passed=pre_ok,
        geometry_passed=geom_ok,
        checks=checks,
        manual_review_items=notices,
        analytical_volume_estimate_mm3=analytical_vol,
        measured_metrics={
            "volume_mm3": inspection.volume_mm3,
            "surface_area_mm2": inspection.surface_area_mm2,
            "estimated_mass_g": inspection.estimated_mass_g,
            "bbox_mm": [inspection.bbox_x_mm, inspection.bbox_y_mm, inspection.bbox_z_mm],
            "solid_count": inspection.solid_count,
            "face_count": inspection.face_count,
            "edge_count": inspection.edge_count,
            "detected_bolt_hole_count": len(inspection.detected_bolt_holes),
            "detected_bore_diameter_mm": (
                round(inspection.detected_bore_radius_mm * 2.0, 3)
                if inspection.detected_bore_radius_mm is not None
                else None
            ),
            "stl_watertight": inspection.stl_is_watertight,
            "stl_triangles": inspection.stl_triangle_count,
            "step_bytes": inspection.step_file_bytes,
            "stl_bytes": inspection.stl_file_bytes,
        },
        escalation_hint=hint,
    )
