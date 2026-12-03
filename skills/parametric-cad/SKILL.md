---
name: parametric-cad
description: Parametric mechanical part modeling and geometric verification rules with CadQuery 2.x (OpenCASCADE). Covers GB/T & ISO bolt hole specifications (nominal thread vs tap drill vs clearance hole), flange coupling constraints, edge selector conventions, and B-Rep validation.
---

# Parametric Mechanical CAD Skill (CadQuery 2.x)

## 1. Unified Parameter-Driven Rule
- Never hardcode dimensions inside CadQuery feature chains.
- Load all geometric parameters from a validated `FlangeCouplingParams` dictionary (`params.json`) at the top of the generated script and compute derived radii/positions explicitly.

## 2. Fastener Hole Specification Standard (GB/T 5277 / ISO 273 & GB/T 196)
Never confuse fastener nominal thread size with the machined hole diameter:

| Metric Spec | Coarse Pitch $P$ (mm) | Tap Drill $d_1$ (mm) | Fine Clearance (H12, mm) | Medium Clearance (H13, mm) |
|---|---:|---:|---:|---:|
| M4  | 0.70 | 3.3 | 4.3  | 4.5  |
| M5  | 0.80 | 4.2 | 5.3  | 5.5  |
| M6  | 1.00 | 5.0 | 6.4  | 6.6  |
| M8  | 1.25 | 6.8 | 8.4  | 9.0  |
| M10 | 1.50 | 8.5 | 10.5 | 11.0 |
| M12 | 1.75 | 10.2| 13.0 | 13.5 |
| M16 | 2.00 | 14.0| 17.0 | 17.5 |
| M20 | 2.50 | 17.5| 21.0 | 22.0 |

- Flange coupling bolt holes are **through-bolted joints** by default (`hole_type = "clearance_medium"`). Only use `tap_drill_diameter_mm` when the design explicitly requests threaded/tapped holes (`hole_type = "tapped_pilot"`).

## 3. Flange Coupling Modeling Sequence (Robust B-Rep Topology)
Build along the `+Z` axis starting from `Z = 0`:
1. **Flange Base Disk**: `cq.Workplane("XY").circle(R_flange).extrude(flange_thickness)` (`Z in [0, T_f]`).
2. **Hub Cylinder**: When `hub_length_mm > 0`, extrude from top of flange `Z = T_f` by `hub_length_mm` (`Z in [T_f, T_f + L_h]`), automatically uniting into a single solid.
3. **Neck Transition Fillet**: Select the circular edge at `Z = T_f` with radius `R_hub` BEFORE cutting nearby bolt holes or keyways, and apply `.fillet(neck_fillet_mm)` when `neck_fillet_mm > 0`.
4. **Outer & Hub End Chamfers**:
   - Flange outer rim chamfer (`outer_chamfer_mm`): select circular outer edges of radius `R_flange` at `Z = 0` and `Z = T_f`.
   - Hub top outer chamfer (`hub_chamfer_mm`): select circular edge of radius `R_hub` at `Z = T_f + L_h`.
5. **Center Bore & Optional Keyway**:
   - Cut center bore of diameter `bore_diameter_mm` through total height `T_f + L_h` (or sketch profile with GB/T 1095 rectangular keyway slot when `keyway_enabled` is true).
   - Apply `bore_chamfer_mm` on circular bore entry/exit edges when `bore_chamfer_mm > 0` and keyway is disabled (or on front/back circular arcs safely).
6. **Polar Bolt Circle Holes**:
   - `Workplane("XY").polarArray(bolt_circle_diameter_mm / 2.0, 0, 360, bolt_hole_count).circle(effective_hole_diameter_mm / 2.0).cutThruAll()` (cuts cleanly through the flange disk; validated beforehand so `PCD/2 - r_hole > R_hub + neck_fillet`).

## 4. Mandatory L0 Verification Gates
1. `solid.isValid()` via OpenCASCADE `BRepCheck_Analyzer`.
2. Exactly `1` connected solid (`len(shape.Solids()) == 1`).
3. Non-zero positive volume matching analytical cylinder-subtraction bounds within tolerance.
4. Bounding box matches `[D_flange, D_flange, T_flange + L_hub]` within `0.05 mm`.
5. Cylindrical face inspection confirms `bolt_hole_count` holes at radius `PCD / 2` with diameter `effective_hole_diameter_mm`.
6. Both `.step` and `.stl` files exist, are non-empty, and reload cleanly.
