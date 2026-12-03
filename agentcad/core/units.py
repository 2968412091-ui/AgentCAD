"""Deterministic engineering unit parsing and dimensional validation (L0, zero tokens)."""

from __future__ import annotations

import re
from typing import Any

try:
    import pint

    _UREG: Any = pint.UnitRegistry()
except Exception:  # pragma: no cover - fallback when Pint is still installing
    _UREG = None


class UnitDimensionError(ValueError):
    """Raised when a quantity has incompatible physical dimensions or invalid unit syntax."""


_FALLBACK_TO_MM: dict[str, float] = {
    "mm": 1.0,
    "millimeter": 1.0,
    "millimeters": 1.0,
    "毫米": 1.0,
    "cm": 10.0,
    "centimeter": 10.0,
    "centimeters": 10.0,
    "厘米": 10.0,
    "dm": 100.0,
    "m": 1000.0,
    "meter": 1000.0,
    "meters": 1000.0,
    "米": 1000.0,
    "um": 0.001,
    "micron": 0.001,
    "in": 25.4,
    "inch": 25.4,
    "inches": 25.4,
    "英寸": 25.4,
}

_CN_UNIT_ALIASES: tuple[tuple[str, str], ...] = (
    ("毫米", "mm"),
    ("厘米", "cm"),
    ("微米", "um"),
    ("英寸", "inch"),
    ("公分", "cm"),
    ("米", "m"),
)

_NUM_UNIT_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*([a-zA-Z\u4e00-\u9fa5]*)\s*$")


def to_mm(value: float | int | str, *, field_name: str = "dimension") -> float:
    """Convert numeric or string length input into canonical millimeters (`mm`).

    Bare numbers default to `mm`. Non-length units (e.g. `kg`, `deg`, `s`) raise
    `UnitDimensionError`.
    """
    if isinstance(value, bool):
        raise UnitDimensionError(f"{field_name}: boolean is not a valid length quantity")
    if isinstance(value, (int, float)):
        return round(float(value), 6)

    raw = str(value).strip()
    if not raw:
        raise UnitDimensionError(f"{field_name}: empty length value")

    normalized = raw
    for cn, en in _CN_UNIT_ALIASES:
        if normalized.endswith(cn):
            normalized = normalized[: -len(cn)].strip() + f" {en}"
            break

    m = _NUM_UNIT_RE.match(normalized)
    if m:
        num_str, unit_str = m.group(1), m.group(2).strip().lower()
        num_val = float(num_str)
        if not unit_str:
            return round(num_val, 6)
        if unit_str in _FALLBACK_TO_MM:
            return round(num_val * _FALLBACK_TO_MM[unit_str], 6)

    if _UREG is not None:
        try:
            qty = _UREG.Quantity(normalized)
            if qty.dimensionless:
                return round(float(qty.magnitude), 6)
            if not qty.check("[length]"):
                raise UnitDimensionError(
                    f"{field_name}: expected [length] dimension, got '{qty.dimensionality}' from '{value}'"
                )
            return round(float(qty.to("mm").magnitude), 6)
        except UnitDimensionError:
            raise
        except Exception as exc:
            raise UnitDimensionError(f"{field_name}: invalid unit expression '{value}' ({exc})") from exc

    raise UnitDimensionError(f"{field_name}: unsupported length unit in '{value}'")
