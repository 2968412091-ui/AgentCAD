"""Unified Pydantic v2 engineering parameter schemas for AgentCAD."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from agentcad.core.units import to_mm


@dataclass(frozen=True, slots=True)
class MetricFastenerEntry:
    """GB/T 5277 (ISO 273) & GB/T 196 standard metric coarse fastener hole data."""

    code: str
    nominal_mm: float
    pitch_mm: float
    tap_drill_mm: float
    clearance_fine_mm: float
    clearance_medium_mm: float
    nut_across_corners_mm: float


# GB/T 5277-1985 (H12 fine / H13 medium) & GB/T 196 coarse pitch thread standards
METRIC_FASTENER_TABLE: dict[str, MetricFastenerEntry] = {
    "M4": MetricFastenerEntry("M4", 4.0, 0.70, 3.3, 4.3, 4.5, 8.1),
    "M5": MetricFastenerEntry("M5", 5.0, 0.80, 4.2, 5.3, 5.5, 9.2),
    "M6": MetricFastenerEntry("M6", 6.0, 1.00, 5.0, 6.4, 6.6, 11.5),
    "M8": MetricFastenerEntry("M8", 8.0, 1.25, 6.8, 8.4, 9.0, 15.0),
    "M10": MetricFastenerEntry("M10", 10.0, 1.50, 8.5, 10.5, 11.0, 18.5),
    "M12": MetricFastenerEntry("M12", 12.0, 1.75, 10.2, 13.0, 13.5, 20.8),
    "M16": MetricFastenerEntry("M16", 16.0, 2.00, 14.0, 17.0, 17.5, 27.7),
    "M20": MetricFastenerEntry("M20", 20.0, 2.50, 17.5, 21.0, 22.0, 34.6),
}

# GB/T 1095-2003 flat keyway hub slot dimensions: (bore_min_excl, bore_max_incl, width_b, hub_depth_t2)
GB1095_KEYWAY_RANGES: tuple[tuple[float, float, float, float], ...] = (
    (6.0, 8.0, 2.0, 1.0),
    (8.0, 10.0, 3.0, 1.4),
    (10.0, 12.0, 4.0, 1.8),
    (12.0, 17.0, 5.0, 2.3),
    (17.0, 22.0, 6.0, 2.8),
    (22.0, 30.0, 8.0, 3.3),
    (30.0, 38.0, 10.0, 3.3),
    (38.0, 44.0, 12.0, 3.3),
    (44.0, 50.0, 14.0, 3.8),
    (50.0, 58.0, 16.0, 4.3),
    (58.0, 65.0, 18.0, 4.4),
    (65.0, 75.0, 20.0, 4.9),
)


def lookup_gb1095_keyway(bore_mm: float) -> tuple[float, float]:
    """Return standard `(width_b_mm, hub_depth_t2_mm)` for a given shaft bore diameter."""
    for low, high, b_val, t2_val in GB1095_KEYWAY_RANGES:
        if low < bore_mm <= high or (low == 6.0 and math.isclose(bore_mm, 6.0)):
            return b_val, t2_val
    return round(bore_mm * 0.28, 1), round(bore_mm * 0.08, 1)


def recommend_fastener_for_flange(flange_od_mm: float) -> str:
    """Select a reasonable standard metric bolt size based on flange outer diameter."""
    if flange_od_mm <= 65.0:
        return "M5"
    if flange_od_mm <= 95.0:
        return "M6"
    if flange_od_mm <= 135.0:
        return "M8"
    if flange_od_mm <= 185.0:
        return "M10"
    if flange_od_mm <= 240.0:
        return "M12"
    return "M16"


def infer_reference_fastener(hole_diameter_mm: float) -> MetricFastenerEntry | None:
    """Find a standard fastener whose clearance or tap drill matches `hole_diameter_mm` closely."""
    for entry in METRIC_FASTENER_TABLE.values():
        if (
            abs(entry.clearance_medium_mm - hole_diameter_mm) <= 0.25
            or abs(entry.clearance_fine_mm - hole_diameter_mm) <= 0.2
        ):
            return entry
    return None


class HoleFitType(StrEnum):
    """Explicit distinction between clearance through-holes, tapped pilot holes, and custom holes."""

    CLEARANCE_MEDIUM = "clearance_medium"  # GB/T 5277 H13 standard bolt through-hole
    CLEARANCE_FINE = "clearance_fine"      # GB/T 5277 H12 close-fit bolt through-hole
    TAPPED_PILOT = "tapped_pilot"          # Pilot drill hole prior to thread tapping
    CUSTOM_THROUGH = "custom_through"      # User-specified explicit through-hole diameter


class BoltHoleSpec(BaseModel):
    """Bolt hole specification enforcing separation of nominal, tap-drill, and clearance diameters."""

    fastener_standard: str | None = Field(
        default="M6",
        description="Metric fastener designation (e.g. M6, M8, M10) or None for pure custom hole",
    )
    hole_type: HoleFitType = Field(
        default=HoleFitType.CLEARANCE_MEDIUM,
        description="Hole functional category; never conflate thread nominal with clearance or tap drill",
    )
    nominal_thread_diameter_mm: float | None = Field(
        default=6.0, description="Nominal major diameter d of thread (mm)"
    )
    tap_drill_diameter_mm: float | None = Field(
        default=5.0, description="Pilot drill diameter d1 before tapping internal threads (mm)"
    )
    clearance_diameter_mm: float | None = Field(
        default=6.6, description="Through-bolt clearance hole diameter dh per GB/T 5277 (mm)"
    )
    bolt_hole_diameter_mm: float = Field(
        default=6.6, gt=0.0, description="Actual machined cylinder diameter modeled in CAD B-Rep (mm)"
    )

    @model_validator(mode="before")
    @classmethod
    def _normalize_and_guard(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        for dim_key in (
            "nominal_thread_diameter_mm",
            "tap_drill_diameter_mm",
            "clearance_diameter_mm",
            "bolt_hole_diameter_mm",
        ):
            if out.get(dim_key) is not None:
                out[dim_key] = to_mm(out[dim_key], field_name=dim_key)

        raw_std = out.get("fastener_standard")
        std_key = str(raw_std).strip().upper() if raw_std else None
        hole_type = HoleFitType(out.get("hole_type") or HoleFitType.CLEARANCE_MEDIUM)
        out["hole_type"] = hole_type

        if std_key and std_key in METRIC_FASTENER_TABLE:
            entry = METRIC_FASTENER_TABLE[std_key]
            out["fastener_standard"] = std_key
            out["nominal_thread_diameter_mm"] = entry.nominal_mm
            out["tap_drill_diameter_mm"] = entry.tap_drill_mm
            out["clearance_diameter_mm"] = (
                entry.clearance_fine_mm
                if hole_type == HoleFitType.CLEARANCE_FINE
                else entry.clearance_medium_mm
            )
            if hole_type == HoleFitType.CLEARANCE_MEDIUM:
                expected_d = entry.clearance_medium_mm
            elif hole_type == HoleFitType.CLEARANCE_FINE:
                expected_d = entry.clearance_fine_mm
            elif hole_type == HoleFitType.TAPPED_PILOT:
                expected_d = entry.tap_drill_mm
            else:
                expected_d = out.get("bolt_hole_diameter_mm") or entry.clearance_medium_mm

            explicit_d = out.get("bolt_hole_diameter_mm")
            if (
                explicit_d is not None
                and hole_type != HoleFitType.CUSTOM_THROUGH
                and abs(float(explicit_d) - expected_d) > 0.05
            ):
                # Explicit safety guard: prevent mixing M-nominal or tap drill into a clearance spec!
                if math.isclose(float(explicit_d), entry.nominal_mm, abs_tol=0.05):
                    raise ValueError(
                        f"孔径规格混用错误：{std_key} 装配间隙孔(hole_type={hole_type.value})实际孔径应为 "
                        f"{expected_d} mm，不能直接使用螺纹公称直径 {entry.nominal_mm} mm"
                    )
                if (
                    hole_type != HoleFitType.TAPPED_PILOT
                    and math.isclose(float(explicit_d), entry.tap_drill_mm, abs_tol=0.05)
                ):
                    raise ValueError(
                        f"孔径规格混用错误：{std_key} 间隙通孔不能混用攻丝底孔直径 {entry.tap_drill_mm} mm"
                    )
            out["bolt_hole_diameter_mm"] = expected_d
        elif out.get("bolt_hole_diameter_mm") is not None:
            d_val = float(out["bolt_hole_diameter_mm"])
            out["hole_type"] = HoleFitType.CUSTOM_THROUGH
            out["fastener_standard"] = None
            ref = infer_reference_fastener(d_val)
            if ref is not None:
                out.setdefault("nominal_thread_diameter_mm", ref.nominal_mm)
                out.setdefault("tap_drill_diameter_mm", ref.tap_drill_mm)
                out.setdefault("clearance_diameter_mm", ref.clearance_medium_mm)
            else:
                out["nominal_thread_diameter_mm"] = None
                out["tap_drill_diameter_mm"] = None
                out["clearance_diameter_mm"] = d_val
        return out


class FlangeCouplingParams(BaseModel):
    """Single source of truth for parametric rigid flange coupling CAD generation."""

    part_type: Literal["flange_coupling"] = "flange_coupling"
    part_name: str = "参数化凸缘法兰联轴器"
    unit_system: Literal["mm"] = "mm"
    material_name: str = "45# 碳素结构钢 (演示参考)"
    material_density_g_cm3: float = Field(default=7.85, gt=0.1, le=25.0)

    # Primary cylindrical & flange dimensions (all in mm)
    bore_diameter_mm: float = Field(default=20.0, gt=3.0, le=300.0, description="中心配合轴孔直径 d (mm)")
    flange_outer_diameter_mm: float = Field(default=80.0, gt=20.0, le=800.0, description="法兰盘外径 D (mm)")
    flange_thickness_mm: float = Field(default=12.0, gt=2.0, le=150.0, description="法兰盘轴向厚度 Tf (mm)")
    hub_outer_diameter_mm: float = Field(default=38.0, gt=8.0, le=500.0, description="轮毂外径 Dh (mm)")
    hub_length_mm: float = Field(default=22.0, ge=0.0, le=300.0, description="轮毂伸出长度 Lh (mm)")

    # Bolt pattern parameters
    bolt_hole_count: int = Field(default=4, ge=2, le=24, description="周向均布螺栓孔数量 N")
    bolt_circle_diameter_mm: float = Field(default=58.0, gt=12.0, le=750.0, description="螺栓分布圆直径 PCD (mm)")
    bolt_spec: BoltHoleSpec = Field(default_factory=BoltHoleSpec)

    # Edge treatment parameters (chamfers & fillets)
    outer_chamfer_mm: float = Field(default=0.0, ge=0.0, le=15.0, description="法兰外圆边倒角 C_out (mm)")
    hub_chamfer_mm: float = Field(default=0.0, ge=0.0, le=15.0, description="轮毂外端面边倒角 C_hub (mm)")
    bore_chamfer_mm: float = Field(default=0.0, ge=0.0, le=10.0, description="中心轴孔两端引导倒角 C_bore (mm)")
    neck_fillet_mm: float = Field(default=1.5, ge=0.0, le=20.0, description="轮毂与法兰根部过渡圆角 R_neck (mm)")

    # Optional GB/T 1095 shaft keyway feature
    keyway_enabled: bool = Field(default=False, description="是否加工轴孔平键槽 (GB/T 1095)")
    keyway_width_mm: float | None = Field(default=None, ge=1.0, le=50.0, description="平键槽宽 b (mm)")
    keyway_depth_mm: float | None = Field(default=None, ge=0.5, le=25.0, description="轮毂键槽深 t2 (mm)")

    design_disclaimer: str = Field(
        default="本模型为参数化设计演示件，未经扭矩载荷、材料强度、公差配合及动平衡校核，不得直接投入实际生产。"
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_units_and_flat_bolt_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        mm_fields = (
            "bore_diameter_mm",
            "flange_outer_diameter_mm",
            "flange_thickness_mm",
            "hub_outer_diameter_mm",
            "hub_length_mm",
            "bolt_circle_diameter_mm",
            "outer_chamfer_mm",
            "hub_chamfer_mm",
            "bore_chamfer_mm",
            "neck_fillet_mm",
            "keyway_width_mm",
            "keyway_depth_mm",
        )
        for f_name in mm_fields:
            if out.get(f_name) is not None:
                out[f_name] = to_mm(out[f_name], field_name=f_name)

        # Allow flat shorthand inputs (`bolt_hole_diameter_mm`, `fastener_standard`, `hole_type`)
        if "bolt_spec" not in out or out["bolt_spec"] is None:
            spec_dict: dict[str, Any] = {}
            for k in ("fastener_standard", "hole_type", "bolt_hole_diameter_mm"):
                if k in out and out[k] is not None:
                    spec_dict[k] = out.pop(k)
            if spec_dict:
                out["bolt_spec"] = spec_dict
        else:
            for k in ("fastener_standard", "hole_type", "bolt_hole_diameter_mm"):
                out.pop(k, None)

        if out.get("keyway_enabled"):
            bore_val = float(out.get("bore_diameter_mm", 20.0))
            std_b, std_t2 = lookup_gb1095_keyway(bore_val)
            if out.get("keyway_width_mm") is None:
                out["keyway_width_mm"] = std_b
            if out.get("keyway_depth_mm") is None:
                out["keyway_depth_mm"] = std_t2
        return out

    @property
    def bolt_hole_diameter_mm(self) -> float:
        """Actual machined bolt hole diameter in mm."""
        return self.bolt_spec.bolt_hole_diameter_mm

    @property
    def total_length_mm(self) -> float:
        """Total axial height `flange_thickness_mm + hub_length_mm`."""
        return round(self.flange_thickness_mm + self.hub_length_mm, 6)

    @property
    def hub_wall_thickness_mm(self) -> float:
        """Radial wall thickness of the hub `(D_hub - d_bore) / 2`."""
        return round((self.hub_outer_diameter_mm - self.bore_diameter_mm) / 2.0, 6)

    @classmethod
    def synthesize_from_partial(cls, partial: dict[str, Any]) -> FlangeCouplingParams:
        """Build a complete, mechanically proportioned parameter set from partial initial requirements.

        Used ONLY when creating v1 from partial NL inputs (e.g. user only gives bore=20, OD=80, N=4).
        """
        raw = dict(partial)
        bore = to_mm(raw.get("bore_diameter_mm", 20.0), field_name="bore_diameter_mm")
        flange_od = to_mm(
            raw.get("flange_outer_diameter_mm", max(80.0, round(bore * 4.0, 1))),
            field_name="flange_outer_diameter_mm",
        )
        bolt_count = int(raw.get("bolt_hole_count", 4))

        # Proportional hub OD: ~1.8x-1.9x bore, clamped safely inside flange
        default_hub_od = max(bore + 16.0, round(bore * 1.9, 1))
        default_hub_od = min(default_hub_od, round(flange_od * 0.52, 1))
        hub_od = to_mm(raw.get("hub_outer_diameter_mm", default_hub_od), field_name="hub_outer_diameter_mm")

        default_flange_t = max(8.0, round(flange_od * 0.15, 1))
        flange_t = to_mm(raw.get("flange_thickness_mm", default_flange_t), field_name="flange_thickness_mm")

        default_hub_l = max(16.0, round(bore * 1.1, 1))
        hub_l = to_mm(raw.get("hub_length_mm", default_hub_l), field_name="hub_length_mm")

        # Bolt specification
        if "bolt_spec" in raw and raw["bolt_spec"] is not None:
            bolt_spec = BoltHoleSpec.model_validate(raw["bolt_spec"])
        elif raw.get("bolt_hole_diameter_mm") is not None and not raw.get("fastener_standard"):
            bolt_spec = BoltHoleSpec(
                fastener_standard=None,
                hole_type=HoleFitType.CUSTOM_THROUGH,
                bolt_hole_diameter_mm=to_mm(raw["bolt_hole_diameter_mm"], field_name="bolt_hole_diameter_mm"),
            )
        else:
            std_code = str(raw.get("fastener_standard") or recommend_fastener_for_flange(flange_od)).upper()
            h_type = HoleFitType(raw.get("hole_type") or HoleFitType.CLEARANCE_MEDIUM)
            bolt_spec = BoltHoleSpec(fastener_standard=std_code, hole_type=h_type)

        # Centered PCD between hub fillet and flange outer rim
        neck_r = to_mm(raw.get("neck_fillet_mm", 1.5), field_name="neck_fillet_mm")
        inner_limit_r = hub_od / 2.0 + neck_r + bolt_spec.bolt_hole_diameter_mm / 2.0
        outer_limit_r = flange_od / 2.0 - bolt_spec.bolt_hole_diameter_mm / 2.0
        default_pcd = round((inner_limit_r + outer_limit_r), 1)  # 2 * midpoint radius
        pcd = to_mm(raw.get("bolt_circle_diameter_mm", default_pcd), field_name="bolt_circle_diameter_mm")

        merged: dict[str, Any] = {
            "bore_diameter_mm": bore,
            "flange_outer_diameter_mm": flange_od,
            "flange_thickness_mm": flange_t,
            "hub_outer_diameter_mm": hub_od,
            "hub_length_mm": hub_l,
            "bolt_hole_count": bolt_count,
            "bolt_circle_diameter_mm": pcd,
            "bolt_spec": bolt_spec.model_dump(),
            "outer_chamfer_mm": raw.get("outer_chamfer_mm", 0.0),
            "hub_chamfer_mm": raw.get("hub_chamfer_mm", 0.0),
            "bore_chamfer_mm": raw.get("bore_chamfer_mm", 0.0),
            "neck_fillet_mm": neck_r,
            "keyway_enabled": bool(raw.get("keyway_enabled", False)),
            "keyway_width_mm": raw.get("keyway_width_mm"),
            "keyway_depth_mm": raw.get("keyway_depth_mm"),
        }
        if "part_name" in raw and raw["part_name"]:
            merged["part_name"] = str(raw["part_name"])
        return cls.model_validate(merged)

    def apply_patch(
        self,
        patch: dict[str, Any],
        *,
        auto_adapt_coupled: bool = False,
    ) -> tuple[FlangeCouplingParams, list[str]]:
        """Apply an incremental NL modification patch while strictly preserving untouched fields.

        When `auto_adapt_coupled=True` (used by L2/L3 conflict resolution when primary changes
        like enlarging bore/OD would collide with old hub_od/PCD), coupled secondary dimensions
        are minimally adjusted and recorded in `adaptation_notes`.
        """
        current = self.model_dump()
        notes: list[str] = []

        # Handle bolt_spec sub-updates cleanly without wiping unchanged bolt fields
        bolt_patch: dict[str, Any] = {}
        if isinstance(patch.get("bolt_spec"), dict):
            bolt_patch.update(patch["bolt_spec"])
        for k in ("fastener_standard", "hole_type", "bolt_hole_diameter_mm"):
            if k in patch and patch[k] is not None:
                bolt_patch[k] = patch[k]

        if bolt_patch:
            cur_bolt = dict(current["bolt_spec"])
            if "fastener_standard" in bolt_patch and bolt_patch["fastener_standard"]:
                cur_bolt["fastener_standard"] = bolt_patch["fastener_standard"]
                cur_bolt["hole_type"] = bolt_patch.get("hole_type", cur_bolt.get("hole_type", "clearance_medium"))
                cur_bolt.pop("bolt_hole_diameter_mm", None)
            elif "bolt_hole_diameter_mm" in bolt_patch:
                cur_bolt = {
                    "fastener_standard": None,
                    "hole_type": "custom_through",
                    "bolt_hole_diameter_mm": bolt_patch["bolt_hole_diameter_mm"],
                }
            elif "hole_type" in bolt_patch:
                cur_bolt["hole_type"] = bolt_patch["hole_type"]
                cur_bolt.pop("bolt_hole_diameter_mm", None)
            current["bolt_spec"] = BoltHoleSpec.model_validate(cur_bolt).model_dump()

        direct_fields = (
            "part_name",
            "material_name",
            "material_density_g_cm3",
            "bore_diameter_mm",
            "flange_outer_diameter_mm",
            "flange_thickness_mm",
            "hub_outer_diameter_mm",
            "hub_length_mm",
            "bolt_hole_count",
            "bolt_circle_diameter_mm",
            "outer_chamfer_mm",
            "hub_chamfer_mm",
            "bore_chamfer_mm",
            "neck_fillet_mm",
            "keyway_enabled",
            "keyway_width_mm",
            "keyway_depth_mm",
        )
        explicitly_touched: set[str] = set()
        for k in direct_fields:
            if k in patch and patch[k] is not None:
                current[k] = patch[k]
                explicitly_touched.add(k)

        # Re-lookup standard keyway if bore changed and keyway was enabled without explicit width/depth
        if current.get("keyway_enabled") and "bore_diameter_mm" in explicitly_touched:
            if "keyway_width_mm" not in explicitly_touched:
                current["keyway_width_mm"] = None
            if "keyway_depth_mm" not in explicitly_touched:
                current["keyway_depth_mm"] = None

        candidate = FlangeCouplingParams.model_validate(current)

        if auto_adapt_coupled:
            min_wall = 5.0
            if (
                "hub_outer_diameter_mm" not in explicitly_touched
                and candidate.hub_wall_thickness_mm < min_wall
            ):
                new_hub_od = round(candidate.bore_diameter_mm + 2.0 * max(min_wall, candidate.bore_diameter_mm * 0.35), 1)
                notes.append(
                    f"因轴径增大导致轮毂壁厚不足，自动协同调整 hub_outer_diameter_mm: "
                    f"{candidate.hub_outer_diameter_mm} -> {new_hub_od} mm"
                )
                current["hub_outer_diameter_mm"] = new_hub_od
                candidate = FlangeCouplingParams.model_validate(current)

            hole_r = candidate.bolt_hole_diameter_mm / 2.0
            min_pcd = candidate.hub_outer_diameter_mm + 2.0 * (candidate.neck_fillet_mm + hole_r + 3.0)
            max_pcd = candidate.flange_outer_diameter_mm - 2.0 * (hole_r + 3.5)
            if "bolt_circle_diameter_mm" not in explicitly_touched:
                if candidate.bolt_circle_diameter_mm < min_pcd or candidate.bolt_circle_diameter_mm > max_pcd:
                    if min_pcd <= max_pcd:
                        new_pcd = round((min_pcd + max_pcd) / 2.0, 1)
                        notes.append(
                            f"因主体直径变更引发孔位干涉风险，自动协同调整 bolt_circle_diameter_mm: "
                            f"{candidate.bolt_circle_diameter_mm} -> {new_pcd} mm"
                        )
                        current["bolt_circle_diameter_mm"] = new_pcd
                        candidate = FlangeCouplingParams.model_validate(current)

        return candidate, notes


class ParameterDiffEntry(BaseModel):
    """Single parameter difference between two design versions."""

    field_path: str
    label_zh: str
    old_value: Any
    new_value: Any
    delta: float | None = None
    unit: str = ""


PARAM_LABELS_ZH: dict[str, tuple[str, str]] = {
    "bore_diameter_mm": ("轴径 d", "mm"),
    "flange_outer_diameter_mm": ("法兰外径 D", "mm"),
    "flange_thickness_mm": ("法兰厚度 Tf", "mm"),
    "hub_outer_diameter_mm": ("轮毂外径 Dh", "mm"),
    "hub_length_mm": ("轮毂伸出长度 Lh", "mm"),
    "bolt_hole_count": ("螺栓孔数量 N", "个"),
    "bolt_circle_diameter_mm": ("螺栓分布圆直径 PCD", "mm"),
    "bolt_spec.fastener_standard": ("螺栓公称规格", ""),
    "bolt_spec.hole_type": ("孔配合类型", ""),
    "bolt_spec.nominal_thread_diameter_mm": ("螺纹公称直径", "mm"),
    "bolt_spec.tap_drill_diameter_mm": ("攻丝底孔直径", "mm"),
    "bolt_spec.clearance_diameter_mm": ("标准间隙孔直径", "mm"),
    "bolt_spec.bolt_hole_diameter_mm": ("实际建模孔径", "mm"),
    "outer_chamfer_mm": ("法兰外缘倒角", "mm"),
    "hub_chamfer_mm": ("轮毂端面倒角", "mm"),
    "bore_chamfer_mm": ("轴孔口倒角", "mm"),
    "neck_fillet_mm": ("根部过渡圆角", "mm"),
    "keyway_enabled": ("平键槽特征", ""),
    "keyway_width_mm": ("键槽宽度 b", "mm"),
    "keyway_depth_mm": ("轮毂键槽深度 t2", "mm"),
}


def compute_parameter_diff(
    old_params: FlangeCouplingParams, new_params: FlangeCouplingParams
) -> list[ParameterDiffEntry]:
    """Compute deterministic field-by-field diff between two `FlangeCouplingParams` snapshots."""
    old_d = old_params.model_dump()
    new_d = new_params.model_dump()
    diffs: list[ParameterDiffEntry] = []

    def _get(d: dict[str, Any], path: str) -> Any:
        cur: Any = d
        for part in path.split("."):
            if not isinstance(cur, dict):
                return None
            cur = cur.get(part)
        return cur

    for path, (label, unit) in PARAM_LABELS_ZH.items():
        v_old = _get(old_d, path)
        v_new = _get(new_d, path)
        if v_old != v_new:
            delta: float | None = None
            if (
                isinstance(v_old, (int, float))
                and isinstance(v_new, (int, float))
                and not isinstance(v_old, bool)
                and not isinstance(v_new, bool)
            ):
                delta = round(float(v_new) - float(v_old), 4)
            diffs.append(
                ParameterDiffEntry(
                    field_path=path,
                    label_zh=label,
                    old_value=v_old,
                    new_value=v_new,
                    delta=delta,
                    unit=unit,
                )
            )
    return diffs
