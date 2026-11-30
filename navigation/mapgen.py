"""Automatic 2D indoor map and occupancy grid generation from real 3D geometry & Recast NavMesh.

Represents:
  0 = Unknown / unscanned space
  1 = Free / walkable floor space (derived from Recast walkable NavMesh polygons)
  2 = Occupied / wall / physical obstacle (derived from pedestrian-band 3D triangles)
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from .coords import MapProjection
from .floor import FloorAnalysis
from .geometry import MeshData


def _rasterize_triangles_xz(
    verts: np.ndarray,
    faces: np.ndarray,
    proj: MapProjection,
) -> np.ndarray:
    """Rasterizes 2D XZ triangles into a boolean grid (H, W) matching MapProjection exactly."""
    mask = np.zeros((proj.height, proj.width), dtype=bool)
    if len(faces) == 0:
        return mask

    tri = verts[faces]
    xs = (tri[:, :, 0] - proj.origin_x) / proj.resolution_m
    zs = (tri[:, :, 2] - proj.origin_z) / proj.resolution_m

    c_min = np.clip(np.floor(xs.min(axis=1)).astype(int), 0, proj.width - 1)
    c_max = np.clip(np.ceil(xs.max(axis=1)).astype(int), 0, proj.width - 1)
    r_min = np.clip(np.floor(zs.min(axis=1)).astype(int), 0, proj.height - 1)
    r_max = np.clip(np.ceil(zs.max(axis=1)).astype(int), 0, proj.height - 1)

    for i in range(len(faces)):
        x0, z0 = float(xs[i, 0]), float(zs[i, 0])
        x1, z1 = float(xs[i, 1]), float(zs[i, 1])
        x2, z2 = float(xs[i, 2]), float(zs[i, 2])
        denom = (z1 - z2) * (x0 - x2) + (x2 - x1) * (z0 - z2)
        if abs(denom) < 1e-8:
            continue
        inv_d = 1.0 / denom
        cols = np.arange(c_min[i], c_max[i] + 1, dtype=np.float64) + 0.5
        rows = np.arange(r_min[i], r_max[i] + 1, dtype=np.float64) + 0.5
        cc, rr = np.meshgrid(cols, rows)
        w0 = ((z1 - z2) * (cc - x2) + (x2 - x1) * (rr - z2)) * inv_d
        w1 = ((z2 - z0) * (cc - x2) + (x0 - x2) * (rr - z2)) * inv_d
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
        mask[r_min[i] : r_max[i] + 1, c_min[i] : c_max[i] + 1] |= inside
    return mask


def generate_indoor_map(
    mesh: MeshData,
    floor_info: FloorAnalysis,
    walk_verts: np.ndarray,
    walk_faces: np.ndarray,
    nav_dir: Path,
    agent_height_m: float = 1.65,
    resolution_m: float | None = None,
    camera_views: np.ndarray | None = None,
) -> dict:
    """Builds occupancy_grid.json and floor_map.png aligned identically to 3D world XZ."""
    # Compute robust bounds from walkable NavMesh + floor-band geometry
    flr_mask = (np.abs(mesh.centroids[:, 1] - floor_info.floor_y) <= 0.45)
    pts_for_bounds = walk_verts if len(walk_verts) > 0 else (
        mesh.centroids[flr_mask] if flr_mask.any() else mesh.vertices
    )
    mn_xz = pts_for_bounds[:, [0, 2]].min(axis=0)
    mx_xz = pts_for_bounds[:, [0, 2]].max(axis=0)

    # Expand slightly to include bounding walls around walkable area
    pad_m = 1.2
    x0 = float(mn_xz[0]) - pad_m
    z0 = float(mn_xz[1]) - pad_m
    x1 = float(mx_xz[0]) + pad_m
    z1 = float(mx_xz[1]) + pad_m

    span = max(x1 - x0, z1 - z0, 1.0)
    if resolution_m is None:
        # 5 cm for rooms/corridors <= 25m, up to 8 cm for huge 60m corridors so grid stays crisp & fast
        resolution_m = 0.05 if span <= 28.0 else (0.07 if span <= 50.0 else 0.09)

    width = max(16, int(math.ceil((x1 - x0) / resolution_m)))
    height = max(16, int(math.ceil((z1 - z0) / resolution_m)))
    # Safety cap 1600x1600
    if max(width, height) > 1600:
        resolution_m = round(span / 1400.0, 4)
        width = max(16, int(math.ceil((x1 - x0) / resolution_m)))
        height = max(16, int(math.ceil((z1 - z0) / resolution_m)))

    proj = MapProjection(
        origin_x=x0,
        origin_z=z0,
        resolution_m=resolution_m,
        width=width,
        height=height,
    )

    # 1. Free / walkable cells from exact Recast walkable polygons
    walkable_mask = _rasterize_triangles_xz(walk_verts, walk_faces, proj)

    # Also detect scanned floor area (even near wall margins eroded by agentRadius)
    scanned_floor = np.zeros((height, width), dtype=bool)
    if flr_mask.any():
        flr_pts = mesh.centroids[flr_mask]
        in_box = (
            (flr_pts[:, 0] >= x0) & (flr_pts[:, 0] < x0 + width * resolution_m)
            & (flr_pts[:, 2] >= z0) & (flr_pts[:, 2] < z0 + height * resolution_m)
        )
        if in_box.any():
            fx = np.clip(((flr_pts[in_box, 0] - x0) / resolution_m).astype(int), 0, width - 1)
            fz = np.clip(((flr_pts[in_box, 2] - z0) / resolution_m).astype(int), 0, height - 1)
            scanned_floor[fz, fx] = True
            scanned_floor = ndimage.binary_closing(scanned_floor, iterations=1)

    # 2. Occupied cells from pedestrian-height band ONLY (ignore floor & ceiling!)
    y_lo = floor_info.floor_y + 0.14
    y_hi = floor_info.floor_y + agent_height_m + 0.05
    if floor_info.ceiling_y is not None:
        y_hi = min(y_hi, floor_info.ceiling_y - 0.15)

    tri = mesh.vertices[mesh.faces]
    tri_min_y = tri[:, :, 1].min(axis=1)
    tri_max_y = tri[:, :, 1].max(axis=1)
    cy = mesh.centroids[:, 1]
    ny = mesh.normals[:, 1]
    obs_mask = (tri_max_y >= y_lo) & (tri_min_y <= y_hi) & ((cy >= y_lo) | (np.abs(ny) < 0.72))

    # Sample triangle vertices + centroids inside the pedestrian band into the occupancy grid
    occupied = np.zeros((height, width), dtype=bool)
    if obs_mask.any():
        obs_tris = tri[obs_mask]
        # Only take vertices/midpoints that actually sit in the pedestrian height slice so tall wall-to-ceiling
        # triangles don't project far away unless they pass through the slice.
        samples = np.concatenate([
            mesh.centroids[obs_mask],
            obs_tris[:, 0], obs_tris[:, 1], obs_tris[:, 2],
            0.5 * (obs_tris[:, 0] + obs_tris[:, 1]),
            0.5 * (obs_tris[:, 1] + obs_tris[:, 2]),
            0.5 * (obs_tris[:, 2] + obs_tris[:, 0]),
        ], axis=0)
        in_slice = (samples[:, 1] >= y_lo) & (samples[:, 1] <= y_hi)
        samples = samples[in_slice]
        in_box = (
            (samples[:, 0] >= x0) & (samples[:, 0] < x0 + width * resolution_m)
            & (samples[:, 2] >= z0) & (samples[:, 2] < z0 + height * resolution_m)
        )
        samples = samples[in_box]
        if len(samples):
            ox = np.clip(((samples[:, 0] - x0) / resolution_m).astype(int), 0, width - 1)
            oz = np.clip(((samples[:, 2] - z0) / resolution_m).astype(int), 0, height - 1)
            hits = np.zeros((height, width), dtype=np.int32)
            np.add.at(hits, (oz, ox), 1)
            occupied = hits >= 2

    # Build grid: 0=unknown, 1=walkable_free, 2=occupied, 3=scanned_floor_margin (unwalkable margin near wall)
    grid = np.zeros((height, width), dtype=np.uint8)
    grid[scanned_floor] = 3
    grid[occupied & ~walkable_mask] = 2
    grid[walkable_mask] = 1

    # Compute crisp architectural map image (upscaled for sharp UI display)
    px_per_cell = 4 if max(width, height) <= 350 else (3 if max(width, height) <= 600 else 2)
    img_w, img_h = width * px_per_cell, height * px_per_cell
    rgb = np.zeros((height, width, 3), dtype=np.uint8)
    rgb[:, :] = (11, 12, 16)              # 0: unknown dark obsidian
    rgb[grid == 3] = (23, 26, 33)         # 3: floor margin near walls
    rgb[grid == 1] = (38, 46, 61)         # 1: walkable floor
    rgb[grid == 2] = (224, 214, 194)      # 2: walls & physical obstacles

    # Highlight walkable border edges subtly in warm gold-slate
    walk_edge = walkable_mask & ~ndimage.binary_erosion(walkable_mask)
    rgb[walk_edge & (grid == 1)] = (98, 86, 54)

    im = Image.fromarray(rgb).resize((img_w, img_h), Image.Resampling.NEAREST)
    draw = ImageDraw.Draw(im)

    # Subtle 1m metric grid lines over unknown/floor backdrop
    step_px = max(8, int(round(1.0 / resolution_m * px_per_cell)))
    first_x_m = math.ceil(x0)
    first_z_m = math.ceil(z0)
    gx = first_x_m
    while gx < x0 + width * resolution_m:
        px = int(round((gx - x0) / resolution_m * px_per_cell))
        if 0 <= px < img_w:
            draw.line([(px, 0), (px, img_h)], fill=(22, 24, 30), width=1)
        gx += 1
    gz = first_z_m
    while gz < z0 + height * resolution_m:
        py = int(round((gz - z0) / resolution_m * px_per_cell))
        if 0 <= py < img_h:
            draw.line([(0, py), (img_w, py)], fill=(22, 24, 30), width=1)
        gz += 1

    # Re-draw crisp obstacle pixels on top of grid lines so walls are sharp
    obs_y, obs_x = np.where(grid == 2)
    for r, c in zip(obs_y.tolist(), obs_x.tolist()):
        x_px, y_px = c * px_per_cell, r * px_per_cell
        draw.rectangle([x_px, y_px, x_px + px_per_cell - 1, y_px + px_per_cell - 1], fill=(228, 220, 204))

    map_png_path = nav_dir / "floor_map.png"
    tmp_png = map_png_path.with_name(f"{map_png_path.name}.{os.getpid()}.tmp")
    im.save(tmp_png, format="PNG")
    os.replace(tmp_png, map_png_path)

    # Compact RLE encoding + raw grid values for instant JS canvas rendering & occupancy lookups
    flat = grid.ravel().tolist()
    rle: list[int] = []
    if flat:
        cur = flat[0]
        cnt = 1
        for val in flat[1:]:
            if val == cur:
                cnt += 1
            else:
                rle.extend([cur, cnt])
                cur = val
                cnt = 1
        rle.extend([cur, cnt])

    occ_payload = {
        "schema_version": 1,
        "projection": proj.to_dict(),
        "px_per_cell": px_per_cell,
        "image_size": [img_w, img_h],
        "legend": {
            "0": "unknown",
            "1": "walkable_free",
            "2": "occupied_obstacle",
            "3": "scanned_floor_margin",
        },
        "counts": {
            "unknown": int((grid == 0).sum()),
            "walkable_free": int((grid == 1).sum()),
            "occupied": int((grid == 2).sum()),
            "margin": int((grid == 3).sum()),
        },
        "rle": rle,
    }
    occ_path = nav_dir / "occupancy_grid.json"
    tmp_occ = occ_path.with_name(f"{occ_path.name}.{os.getpid()}.tmp")
    tmp_occ.write_text(json.dumps(occ_payload, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp_occ, occ_path)

    return {
        "floor_map_png": "floor_map.png",
        "occupancy_grid_json": "occupancy_grid.json",
        "projection": proj.to_dict(),
        "px_per_cell": px_per_cell,
        "image_size": [img_w, img_h],
        "counts": occ_payload["counts"],
    }
