"""OpenCASCADE B-Rep and Trimesh STL geometric inspector (L0, zero tokens)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import cadquery as cq
import trimesh
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_Cylinder


@dataclass(slots=True)
class DetectedHoleFeature:
    """Cylindrical hole axis and radius extracted directly from OpenCASCADE B-Rep faces."""

    center_x_mm: float
    center_y_mm: float
    radius_mm: float
    radial_distance_mm: float


@dataclass(slots=True)
class GeometryInspectionSummary:
    """Measured physical and topological properties of exported STEP and STL CAD files."""

    step_reload_ok: bool
    brep_is_valid: bool
    solid_count: int
    face_count: int
    edge_count: int
    bbox_x_mm: float
    bbox_y_mm: float
    bbox_z_mm: float
    bbox_xmin_mm: float
    bbox_ymin_mm: float
    bbox_zmin_mm: float
    volume_mm3: float
    surface_area_mm2: float
    estimated_mass_g: float
    stl_reload_ok: bool
    stl_is_watertight: bool
    stl_volume_mm3: float
    stl_triangle_count: int
    step_file_bytes: int
    stl_file_bytes: int
    detected_bolt_holes: list[DetectedHoleFeature] = field(default_factory=list)
    detected_bore_radius_mm: float | None = None


def inspect_exported_geometry(
    *,
    step_path: Path,
    stl_path: Path,
    expected_bolt_radius_mm: float,
    expected_bore_radius_mm: float,
    density_g_cm3: float = 7.85,
    radius_tol_mm: float = 0.08,
) -> GeometryInspectionSummary:
    """Reload STEP and STL from disk and measure exact B-Rep + mesh properties."""
    step_bytes = step_path.stat().st_size if step_path.exists() else 0
    stl_bytes = stl_path.stat().st_size if stl_path.exists() else 0

    wp = cq.importers.importStep(str(step_path))
    shape = wp.val()
    solids = shape.Solids()
    faces = shape.Faces()
    edges = shape.Edges()
    bb = shape.BoundingBox()

    vol_mm3 = float(shape.Volume())
    area_mm2 = float(shape.Area())
    # 1 cm^3 = 1000 mm^3
    mass_g = (vol_mm3 / 1000.0) * density_g_cm3

    # Extract cylindrical faces from OpenCASCADE B-Rep to verify real drilled holes!
    hole_clusters: list[DetectedHoleFeature] = []
    detected_bore_r: float | None = None

    for face in faces:
        surf = BRepAdaptor_Surface(face.wrapped, True)
        if surf.GetType() != GeomAbs_Cylinder:
            continue
        cyl = surf.Cylinder()
        r_val = float(cyl.Radius())
        loc = cyl.Axis().Location()
        direction = cyl.Axis().Direction()
        # Check axis parallel to Z-axis
        if abs(abs(direction.Z()) - 1.0) > 1e-3:
            continue
        cx, cy = float(loc.X()), float(loc.Y())
        r_dist = math.hypot(cx, cy)

        if r_dist <= 0.1 and abs(r_val - expected_bore_radius_mm) <= radius_tol_mm:
            detected_bore_r = round(r_val, 4)
            continue

        if r_dist > 0.5 and abs(r_val - expected_bolt_radius_mm) <= radius_tol_mm:
            # Deduplicate split cylindrical half-faces belonging to the same hole axis
            if not any(
                math.hypot(existing.center_x_mm - cx, existing.center_y_mm - cy) <= 0.1
                for existing in hole_clusters
            ):
                hole_clusters.append(
                    DetectedHoleFeature(
                        center_x_mm=round(cx, 4),
                        center_y_mm=round(cy, 4),
                        radius_mm=round(r_val, 4),
                        radial_distance_mm=round(r_dist, 4),
                    )
                )

    hole_clusters.sort(key=lambda h: math.atan2(h.center_y_mm, h.center_x_mm))

    mesh = trimesh.load(str(stl_path), force="mesh")
    stl_watertight = bool(mesh.is_watertight)
    stl_vol = float(abs(mesh.volume)) if len(mesh.faces) > 0 else 0.0
    stl_tris = int(len(mesh.faces))

    return GeometryInspectionSummary(
        step_reload_ok=True,
        brep_is_valid=bool(shape.isValid()),
        solid_count=len(solids),
        face_count=len(faces),
        edge_count=len(edges),
        bbox_x_mm=round(float(bb.xlen), 4),
        bbox_y_mm=round(float(bb.ylen), 4),
        bbox_z_mm=round(float(bb.zlen), 4),
        bbox_xmin_mm=round(float(bb.xmin), 4),
        bbox_ymin_mm=round(float(bb.ymin), 4),
        bbox_zmin_mm=round(float(bb.zmin), 4),
        volume_mm3=round(vol_mm3, 3),
        surface_area_mm2=round(area_mm2, 3),
        estimated_mass_g=round(mass_g, 3),
        stl_reload_ok=True,
        stl_is_watertight=stl_watertight,
        stl_volume_mm3=round(stl_vol, 3),
        stl_triangle_count=stl_tris,
        step_file_bytes=step_bytes,
        stl_file_bytes=stl_bytes,
        detected_bolt_holes=hole_clusters,
        detected_bore_radius_mm=detected_bore_r,
    )
