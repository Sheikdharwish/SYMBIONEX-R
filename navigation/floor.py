"""Floor elevation, ceiling clearance, and computational navigation mesh preparation."""
from __future__ import annotations

from dataclasses import dataclass
from math import cos, radians

import numpy as np

from .geometry import MeshData, compact_submesh


@dataclass(frozen=True)
class FloorAnalysis:
    floor_y: float
    ceiling_y: float | None
    floor_band: tuple[float, float]
    floor_area_m2: float
    ceiling_area_m2: float
    elevated_candidates: list[dict]
    has_ceiling: bool
    confidence: str
    notes: list[str]

    def to_dict(self) -> dict:
        return {
            "floor_y": round(self.floor_y, 4),
            "ceiling_y": round(self.ceiling_y, 4) if self.ceiling_y is not None else None,
            "floor_band": [round(self.floor_band[0], 4), round(self.floor_band[1], 4)],
            "floor_area_m2": round(self.floor_area_m2, 2),
            "ceiling_area_m2": round(self.ceiling_area_m2, 2),
            "has_ceiling": self.has_ceiling,
            "confidence": self.confidence,
            "elevated_candidates": self.elevated_candidates,
            "notes": self.notes,
        }


def analyze_floors(
    mesh: MeshData,
    max_slope_deg: float = 35.0,
    agent_height_m: float = 1.65,
    camera_views: np.ndarray | None = None,
    camera_height_m: float = 1.5,
) -> FloorAnalysis:
    """Identifies the primary walking floor elevation, ceiling plane, and elevated surfaces."""
    cos_slope = cos(radians(max_slope_deg))
    cy = mesh.centroids[:, 1]
    ny = mesh.normals[:, 1]
    area = mesh.areas

    up_mask = ny >= cos_slope
    down_mask = ny <= -0.70

    notes: list[str] = []
    cam_floor_prior: float | None = None
    cam_max_y: float | None = None
    if camera_views is not None and len(camera_views) > 0:
        cam_floor_prior = float(np.median(camera_views[:, 1]) - camera_height_m * mesh.scale_factor)
        cam_max_y = float(np.max(camera_views[:, 1]))
        notes.append(f"Camera trajectory prior floor_y≈{cam_floor_prior:.2f}m (n={len(camera_views)} views).")

    y_min, y_max = float(cy.min()), float(cy.max())
    bin_step = 0.08
    edges = np.arange(y_min - bin_step, y_max + 2 * bin_step, bin_step)

    if not up_mask.any():
        floor_y = cam_floor_prior if cam_floor_prior is not None else float(np.quantile(cy, 0.05))
        notes.append("No upward-facing horizontal triangles found; falling back to lowest quantile.")
        return FloorAnalysis(
            floor_y=floor_y,
            ceiling_y=None,
            floor_band=(floor_y - 0.3, floor_y + 0.3),
            floor_area_m2=0.0,
            ceiling_area_m2=0.0,
            elevated_candidates=[],
            has_ceiling=False,
            confidence="low",
            notes=notes,
        )

    up_hist, _ = np.histogram(cy[up_mask], bins=edges, weights=area[up_mask])
    centers = 0.5 * (edges[:-1] + edges[1:])

    # Smooth slightly with 3-bin window (24cm) to absorb slight monocular slope drift over long corridors.
    kernel = np.array([0.5, 1.0, 0.5])
    up_smooth = np.convolve(up_hist, kernel, mode="same")

    # Exclude triangles far above camera height (roofs) when scoring floor candidates.
    candidate_mask = np.ones(len(centers), dtype=bool)
    if cam_max_y is not None:
        candidate_mask &= centers <= (cam_max_y - 0.4 * mesh.scale_factor)
    else:
        # Without camera views, prefer the lower 60% of the vertical span so ceiling roofs don't win.
        candidate_mask &= centers <= (y_min + 0.60 * max(1.0, y_max - y_min))

    if not candidate_mask.any():
        candidate_mask[:] = True

    scored = up_smooth.copy()
    if cam_floor_prior is not None:
        # Prefer peaks consistent with camera height prior while still trusting real geometry.
        dist_weight = np.exp(-0.5 * ((centers - cam_floor_prior) / 0.6) ** 2)
        scored = scored * (0.35 + 0.65 * dist_weight)

    scored[~candidate_mask] = -1.0
    best_idx = int(np.argmax(scored))
    floor_y = float(centers[best_idx])

    # Refine floor_y as area-weighted median within +-0.25m of peak.
    near_floor = up_mask & (np.abs(cy - floor_y) <= 0.25)
    if near_floor.any():
        order = np.argsort(cy[near_floor])
        sorted_y = cy[near_floor][order]
        cum_area = np.cumsum(area[near_floor][order])
        floor_y = float(sorted_y[np.searchsorted(cum_area, 0.5 * cum_area[-1])])
    floor_area = float(area[up_mask & (np.abs(cy - floor_y) <= 0.35)].sum())

    # Detect ceiling: downward-facing horizontal surface at least agent_height above floor_y.
    ceiling_y: float | None = None
    ceiling_area = 0.0
    ceil_cand = down_mask & (cy >= floor_y + max(1.5, agent_height_m * 0.9))
    if ceil_cand.any():
        down_hist, _ = np.histogram(cy[ceil_cand], bins=edges, weights=area[ceil_cand])
        down_smooth = np.convolve(down_hist, kernel, mode="same")
        c_idx = int(np.argmax(down_smooth))
        c_area = float(down_hist[max(0, c_idx - 2) : c_idx + 3].sum())
        if c_area >= max(1.2, 0.15 * floor_area):
            ceiling_y = float(centers[c_idx])
            ceiling_area = c_area
            notes.append(f"Detected ceiling at y≈{ceiling_y:.2f}m ({ceiling_area:.1f} m²).")

    # Identify elevated non-floor horizontal surfaces (tables, counters, shelves, roofs).
    elevated: list[dict] = []
    min_elev_y = floor_y + 0.35
    max_elev_y = (ceiling_y - 0.25) if ceiling_y is not None else y_max
    for i, c_y in enumerate(centers):
        if min_elev_y <= c_y <= max_elev_y and up_hist[i] >= 0.25:
            elevated.append({"y": round(float(c_y), 3), "area_m2": round(float(up_hist[i]), 2)})

    confidence = "high" if floor_area >= 3.0 else ("medium" if floor_area >= 0.8 else "low")
    return FloorAnalysis(
        floor_y=floor_y,
        ceiling_y=ceiling_y,
        floor_band=(floor_y - 0.35, floor_y + 0.35),
        floor_area_m2=floor_area,
        ceiling_area_m2=ceiling_area,
        elevated_candidates=elevated[:12],
        has_ceiling=ceiling_y is not None,
        confidence=confidence,
        notes=notes,
    )


def build_computational_mesh(
    mesh: MeshData,
    floor_info: FloorAnalysis,
    agent_height_m: float = 1.65,
) -> tuple[np.ndarray, np.ndarray, dict]:
    """Produces a read-only computational triangle mesh for Recast voxelization.

    Preserves floor, walls, doorways, and all furniture/obstacles. Only removes:
    - Upward-facing cap triangles on top of a detected ceiling (prevents fake walkable roofs)
      while keeping downward/vertical ceiling triangles so overhead clearance checks stay intact.
    - Extreme under-floor stray reconstruction artifacts (> 2.5m below floor_y) when isolated.
    """
    cy = mesh.centroids[:, 1]
    ny = mesh.normals[:, 1]
    keep = np.ones(len(mesh.faces), dtype=bool)
    removed_roof = 0
    removed_under = 0

    if floor_info.ceiling_y is not None:
        # Remove upward-facing triangles above (ceiling_y - 0.25) so Recast never marks the roof walkable.
        # Keep downward/vertical ceiling triangles up to ceiling_y + 0.40 for overhead heightfield blocking.
        roof_up = (cy >= floor_info.ceiling_y - 0.25) & (ny > 0.35)
        above_ceil = cy > (floor_info.ceiling_y + 0.45)
        drop_top = roof_up | above_ceil
        removed_roof = int(drop_top.sum())
        keep &= ~drop_top

    # Drop deep stray fragments > 3.0m below the main floor only if they contain < 3% of triangles.
    deep_under = cy < (floor_info.floor_y - 3.0)
    if 0 < deep_under.sum() < 0.03 * len(mesh.faces):
        removed_under = int(deep_under.sum())
        keep &= ~deep_under

    verts_f32, faces_u32 = compact_submesh(mesh.vertices, mesh.faces, keep)
    stats = {
        "source_triangles": int(len(mesh.faces)),
        "computational_triangles": int(len(faces_u32)),
        "computational_vertices": int(len(verts_f32)),
        "removed_roof_triangles": removed_roof,
        "removed_underfloor_triangles": removed_under,
    }
    return verts_f32, faces_u32, stats
