"""Comprehensive unit and integration tests for AgentCAD."""

from __future__ import annotations

from pathlib import Path

import pytest

from agentcad.agents.harness_bridge import AgentCADHarnessBridge
from agentcad.agents.nl_parser import parse_nl_deterministically
from agentcad.cad_engine.sandbox import audit_cad_script_ast, execute_cad_in_sandbox
from agentcad.cad_engine.templates import generate_flange_coupling_script
from agentcad.core.schema import BoltHoleSpec, FlangeCouplingParams, HoleFitType
from agentcad.core.session import DesignSessionManager
from agentcad.core.units import UnitDimensionError, to_mm
from agentcad.validators.cad_validator import validate_parameters_pre_modeling


def test_unit_conversion_and_dimension_guard() -> None:
    assert to_mm(20) == 20.0
    assert to_mm("25mm") == 25.0
    assert to_mm("8 cm") == 80.0
    assert to_mm("0.1 m") == 100.0
    assert to_mm("1 inch") == 25.4
    assert to_mm("12毫米") == 12.0
    with pytest.raises(UnitDimensionError):
        to_mm("5 kg", field_name="bore_diameter_mm")


def test_bolt_hole_spec_distinguishes_nominal_tap_and_clearance() -> None:
    spec_med = BoltHoleSpec(fastener_standard="M8", hole_type=HoleFitType.CLEARANCE_MEDIUM)
    assert spec_med.nominal_thread_diameter_mm == 8.0
    assert spec_med.tap_drill_diameter_mm == 6.8
    assert spec_med.clearance_diameter_mm == 9.0
    assert spec_med.bolt_hole_diameter_mm == 9.0

    spec_tap = BoltHoleSpec(fastener_standard="M8", hole_type=HoleFitType.TAPPED_PILOT)
    assert spec_tap.bolt_hole_diameter_mm == 6.8

    # Conflating nominal diameter (8.0) or tap drill (6.8) with a clearance hole must raise ValueError
    with pytest.raises(ValueError, match="孔径规格混用错误"):
        BoltHoleSpec(
            fastener_standard="M8",
            hole_type=HoleFitType.CLEARANCE_MEDIUM,
            bolt_hole_diameter_mm=8.0,
        )
    with pytest.raises(ValueError, match="孔径规格混用错误"):
        BoltHoleSpec(
            fastener_standard="M8",
            hole_type=HoleFitType.CLEARANCE_MEDIUM,
            bolt_hole_diameter_mm=6.8,
        )


def test_ast_sandbox_blocks_dangerous_code(tmp_path: Path) -> None:
    malicious_scripts = [
        "import os\nos.system('calc.exe')",
        "import subprocess\nsubprocess.run(['whoami'])",
        "x = eval('1+1')",
        "f = open('secrets.txt', 'r')",
        "x = ().__class__.__base__.__subclasses__()",
    ]
    for bad in malicious_scripts:
        violations = audit_cad_script_ast(bad)
        assert len(violations) >= 1

    res = execute_cad_in_sandbox(
        script_code="import os\nprint(os.getcwd())",
        params_dict={},
        output_dir=tmp_path / "blocked",
    )
    assert not res.success
    assert res.error_code == "AST_SECURITY_BLOCKED"


def test_precheck_detects_geometric_interference() -> None:
    # Bolt circle too close to hub outer diameter -> G04 must fail
    bad_params = FlangeCouplingParams(
        bore_diameter_mm=20.0,
        hub_outer_diameter_mm=50.0,
        flange_outer_diameter_mm=80.0,
        flange_thickness_mm=12.0,
        hub_length_mm=20.0,
        bolt_hole_count=4,
        bolt_circle_diameter_mm=54.0,
    )
    ok, checks, _ = validate_parameters_pre_modeling(bad_params)
    assert not ok
    failed_ids = {c.gate_id for c in checks if c.status.value == "FAIL"}
    assert "G04_WALL_AND_CLEARANCE" in failed_ids


def test_deterministic_nl_parser_three_rounds() -> None:
    r1 = parse_nl_deterministically(
        "设计一个轴径20mm、法兰外径80mm、4个均布螺栓安装孔的法兰联轴器。",
        is_initial=True,
    )
    assert r1.parameter_patch["bore_diameter_mm"] == 20.0
    assert r1.parameter_patch["flange_outer_diameter_mm"] == 80.0
    assert r1.parameter_patch["bolt_hole_count"] == 4

    r2 = parse_nl_deterministically(
        "将轴径增加至25mm，法兰外径增加至100mm，螺栓孔数量增加至6个。",
        is_initial=False,
    )
    assert r2.parameter_patch == {
        "bore_diameter_mm": 25.0,
        "flange_outer_diameter_mm": 100.0,
        "bolt_hole_count": 6,
    }

    r3 = parse_nl_deterministically(
        "增加轮毂长度，并为指定边缘添加倒角。",
        is_initial=False,
    )
    assert r3.relative_adjustments_mm["hub_length_mm"] > 0
    assert r3.parameter_patch["outer_chamfer_mm"] > 0


def test_end_to_end_session_iterations_and_rollback(tmp_path: Path) -> None:
    work_root = tmp_path / "harness"
    sess_dir = tmp_path / "sessions" / "e2e_test"
    bridge = AgentCADHarnessBridge(
        work_root=work_root,
    )
    mgr = DesignSessionManager(
        session_dir=sess_dir,
        bridge=bridge,
    )
    try:
        v1 = mgr.run_iteration(
            "设计一个轴径20mm、法兰外径80mm、4个均布螺栓安装孔的法兰联轴器。",
            use_llm=False,
        )
        assert v1.validation.passed
        assert v1.params.bore_diameter_mm == 20.0
        assert v1.params.flange_outer_diameter_mm == 80.0
        assert v1.validation.measured_metrics["detected_bolt_hole_count"] == 4
        orig_thickness = v1.params.flange_thickness_mm
        orig_hub_len = v1.params.hub_length_mm

        v2 = mgr.run_iteration(
            "将轴径增加至25mm，法兰外径增加至100mm，螺栓孔数量增加至6个。",
            use_llm=False,
        )
        assert v2.validation.passed
        assert v2.params.bore_diameter_mm == 25.0
        assert v2.params.flange_outer_diameter_mm == 100.0
        assert v2.params.bolt_hole_count == 6
        # Untouched parameters must remain preserved!
        assert v2.params.flange_thickness_mm == orig_thickness
        assert v2.params.hub_length_mm == orig_hub_len
        assert v2.validation.measured_metrics["detected_bolt_hole_count"] == 6

        v3 = mgr.run_iteration(
            "增加轮毂长度，并为法兰外缘和轴孔口添加1.2mm倒角。",
            use_llm=False,
        )
        assert v3.validation.passed
        assert v3.params.hub_length_mm > orig_hub_len
        assert v3.params.outer_chamfer_mm == 1.2
        assert v3.params.bore_chamfer_mm == 1.2

        # Rollback to v001
        v4 = mgr.rollback_to("v001")
        assert v4.code_origin == "rollback"
        assert v4.params.bore_diameter_mm == 20.0
        assert v4.params.flange_outer_diameter_mm == 80.0
        assert v4.params.bolt_hole_count == 4
        assert mgr.resolve_artifact_path(v4.version_id, v4.step_path).exists()

        # Verify L3 manual queue bundle creation on conflict in offline mode
        ref_script = generate_flange_coupling_script(v1.params)
        rep_out, l3_tel = bridge.dispatch_l3_diagnosis(
            user_prompt="强制设置轮毂外径76mm但保持外径80mm",
            current_params=v1.params.model_dump(mode="json"),
            failure_summary="G04_WALL_AND_CLEARANCE: 孔位干涉",
            reference_script=ref_script,
            auto_execute=False,
        )
        assert rep_out is None
        assert l3_tel.complexity_level == "L3"
        assert (work_root / "work" / l3_tel.task_id / "TASK.md").exists()
    finally:
        mgr.close()
        bridge.close()


def test_standalone_clone_fallback_mode(tmp_path: Path) -> None:
    """Ensure AgentCAD works out-of-the-box when cloned standalone without parent Hunter configs."""
    bridge = AgentCADHarnessBridge(
        work_root=tmp_path / "standalone_rt",
        force_standalone=True,
    )
    mgr = DesignSessionManager(
        session_dir=tmp_path / "standalone_sess",
        bridge=bridge,
    )
    try:
        assert bridge.standalone_mode is True
        v1 = mgr.run_iteration(
            "设计一个轴径20mm、法兰外径80mm、4个均布螺栓安装孔的法兰联轴器。",
            use_llm=True,
        )
        assert v1.validation.passed
        assert mgr.resolve_artifact_path(v1.version_id, v1.stl_path).exists()
        ov = bridge.get_telemetry_overview()
        assert ov["task_count"] >= 1
    finally:
        mgr.close()
        bridge.close()
