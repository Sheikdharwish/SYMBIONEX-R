"""Pedestrian-band obstacle extraction and footprint summary from reconstructed geometry."""
from __future__ import annotations

from typing import Iterable

import numpy as np
from scipy import ndimage

from .floor import FloorAnalysis
from .geometry import MeshData


def extract_obstacles(
    mesh: MeshData,
    floor_info: FloorAnalysis,
    agent_height_m: float = 1.65,
    foot_clearance_m: float = 0.14,
    cell_size_m: float = 0.10,
) -> dict:
    """Identifies physical obstacle geometry and 2D footprints within the pedestrian height band.

    Ignores the floor itself (< foot_clearance_m) and ignores the ceiling (> agent_height_m + 0.15).
    """
    y_lo = floor_info.floor_y + foot_clearance_m
    # Also respect ceiling height if lower than standard clearance
    y_hi = floor_info.floor_y + agent_height_m + 0.10
    if floor_info.ceiling_y is not None:
        y_hi = min(y_hi, floor_info.ceiling_y - 0.12)

    if y_hi <= y_lo:
        return {"height_band": [y_lo, y_hi], "obstacle_count": 0, "obstacles": []}

    tri = mesh.vertices[mesh.faces]
    tri_min_y = tri[:, :, 1].min(axis=1)
    tri_max_y = tri[:, :, 1].max(axis=1)
    cy = mesh.centroids[:, 1]
    ny = mesh.normals[:, 1]

    # Triangle overlaps the pedestrian vertical collision band AND is either steep/wall-like
    # or elevated furniture surface inside the band.
    in_band = (tri_max_y >= y_lo) & (tri_min_y <= y_hi)
    not_floor = (cy >= y_lo) | (np.abs(ny) < 0.75)
    obs_mask = in_band & not_floor

    if not obs_mask.any():
        return {"height_band": [round(y_lo, 3), round(y_hi, 3)], "obstacle_count": 0, "obstacles": []}

    pts = mesh.centroids[obs_mask]
    areas = mesh.areas[obs_mask]
    vert_flags = np.abs(mesh.normals[obs_mask, 1]) < 0.45

    xz = pts[:, [0, 2]]
    mn = xz.min(axis=0)
    mx = xz.max(axis=0)
    w = max(1, int(np.ceil((mx[0] - mn[0]) / cell_size_m)) + 1)
    h = max(1, int(np.ceil((mx[1] - mn[1]) / cell_size_m)) + 1)
    # Guard against gigantic memory allocation on outlier triangles
    if w * h > 4_000_000:
        mn = np.quantile(xz, 0.005, axis=0)
        mx = np.quantile(xz, 0.995, axis=0)
        w = max(1, int(np.ceil((mx[0] - mn[0]) / cell_size_m)) + 1)
        h = max(1, int(np.ceil((mx[1] - mn[1]) / cell_size_m)) + 1)

    ix = np.clip(np.floor((xz[:, 0] - mn[0]) / cell_size_m).astype(int), 0, w - 1)
    iz = np.clip(np.floor((xz[:, 1] - mn[1]) / cell_size_m).astype(int), 0, h - 1)

    grid_area = np.zeros((h, w), dtype=np.float32)
    grid_wall_area = np.zeros((h, w), dtype=np.float32)
    grid_max_y = np.full((h, w), -np.inf, dtype=np.float32)
    np.add.at(grid_area, (iz, ix), areas)
    np.add.at(grid_wall_area, (iz, ix), np.where(vert_flags, areas, 0.0))
    np.maximum.at(grid_max_y, (iz, ix), pts[:, 1])

    occupied = grid_area > (cell_size_m * cell_size_m * 0.25)
    labels, count = ndimage.label(occupied, structure=np.ones((3, 3), dtype=int))

    obstacles: list[dict] = []
    if count > 0:
        slices = ndimage.find_objects(labels)
        for comp_id, sl in enumerate(slices, start=1):
            if sl is None:
                continue
            sub_mask = labels[sl] == comp_id
            cells = int(sub_mask.sum())
            footprint_m2 = cells * cell_size_m * cell_size_m
            if footprint_m2 < 0.04:
                continue
            r0, r1 = sl[0].start, sl[0].stop
            c0, c1 = sl[1].start, sl[1].stop
            total_a = float(grid_area[sl][sub_mask].sum())
            wall_a = float(grid_wall_area[sl][sub_mask].sum())
            top_y = float(np.max(grid_max_y[sl][sub_mask]))
            height_above_floor = max(0.0, top_y - floor_info.floor_y)
            wall_ratio = wall_a / max(total_a, 1e-6)
            kind = "wall_or_partition" if (wall_ratio > 0.55 and height_above_floor >= 1.35) else (
                "low_furniture_or_object" if height_above_floor < 1.15 else "tall_obstacle_or_column"
            )
            bx0 = float(mn[0] + c0 * cell_size_m)
            bx1 = float(mn[0] + c1 * cell_size_m)
            bz0 = float(mn[1] + r0 * cell_size_m)
            bz1 = float(mn[1] + r1 * cell_size_m)
            obstacles.append({
                "id": f"obs_{len(obstacles) + 1}",
                "kind": kind,
                "footprint_m2": round(footprint_m2, 3),
                "height_m": round(height_above_floor, 2),
                "center": [round(0.5 * (bx0 + bx1), 3), round(floor_info.floor_y + 0.5 * height_above_floor, 3), round(0.5 * (bz0 + bz1), 3)],
                "bounds_xz": [[round(bx0, 3), round(bz0, 3)], [round(bx1, 3), round(bz1, 3)]],
            })

    obstacles.sort(key=lambda o: o["footprint_m2"], reverse=True)
    return {
        "height_band": [round(y_lo, 3), round(y_hi, 3)],
        "obstacle_count": len(obstacles),
        "obstacles": obstacles[:100],
    }
