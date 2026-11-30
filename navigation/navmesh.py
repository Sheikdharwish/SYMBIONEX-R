"""Recast Navigation NavMesh generator, validator, and disk cache orchestrator."""
from __future__ import annotations

import json
import math
import os
import shutil
import struct
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from .coords import ScaleCalibration
from .floor import FloorAnalysis, analyze_floors, build_computational_mesh
from .geometry import MeshData, load_camera_views, load_obj_mesh, source_signature
from .obstacles import extract_obstacles

RECAST_CLI = Path(__file__).resolve().parent / "recast_cli.mjs"


@dataclass(frozen=True)
class NavParams:
    """Human pedestrian navigation parameters in calibrated metric units."""

    agent_radius_m: float = 0.22
    agent_height_m: float = 1.65
    max_climb_m: float = 0.20
    max_slope_deg: float = 35.0
    cell_size_m: float = 0.05
    cell_height_m: float = 0.05
    min_island_area_m2: float = 0.35
    max_floor_elevation_delta_m: float = 0.45

    def validate(self) -> "NavParams":
        if not (0.10 <= self.agent_radius_m <= 0.80):
            raise ValueError("agent_radius_m must be between 0.10 and 0.80 m.")
        if not (1.00 <= self.agent_height_m <= 2.50):
            raise ValueError("agent_height_m must be between 1.00 and 2.50 m.")
        if not (0.05 <= self.max_climb_m <= 0.60):
            raise ValueError("max_climb_m must be between 0.05 and 0.60 m.")
        if not (5.0 <= self.max_slope_deg <= 60.0):
            raise ValueError("max_slope_deg must be between 5 and 60 degrees.")
        if not (0.02 <= self.cell_size_m <= 0.25):
            raise ValueError("cell_size_m must be between 0.02 and 0.25 m.")
        if not (0.02 <= self.cell_height_m <= 0.25):
            raise ValueError("cell_height_m must be between 0.02 and 0.25 m.")
        return self

    def to_recast_config(self, tile_size_vx: int = 0) -> dict:
        """Converts metric parameters into the exact world/voxel units expected by Recast."""
        cs = float(self.cell_size_m)
        ch = float(self.cell_height_m)
        walkable_radius = max(1, int(round(self.agent_radius_m / cs)))
        walkable_height = max(3, int(math.ceil(self.agent_height_m / ch)))
        walkable_climb = max(1, int(math.floor(self.max_climb_m / ch)))
        cfg = {
            "cs": cs,
            "ch": ch,
            "walkableSlopeAngle": float(self.max_slope_deg),
            "walkableHeight": walkable_height,
            "walkableClimb": walkable_climb,
            "walkableRadius": walkable_radius,
            "maxEdgeLen": max(8, int(round(1.2 / cs))),
            "maxSimplificationError": 1.3,
            "minRegionArea": max(4, int(round(0.40 / cs))),
            "mergeRegionArea": max(10, int(round(1.0 / cs))),
            "maxVertsPerPoly": 6,
            "detailSampleDist": 6,
            "detailSampleMaxError": 1,
        }
        if tile_size_vx > 0:
            cfg["tileSize"] = tile_size_vx
        return cfg

    @classmethod
    def from_dict(cls, data: dict | None) -> "NavParams":
        if not data:
            return cls()
        return cls(
            agent_radius_m=float(data.get("agent_radius_m", cls.agent_radius_m)),
            agent_height_m=float(data.get("agent_height_m", cls.agent_height_m)),
            max_climb_m=float(data.get("max_climb_m", cls.max_climb_m)),
            max_slope_deg=float(data.get("max_slope_deg", cls.max_slope_deg)),
            cell_size_m=float(data.get("cell_size_m", cls.cell_size_m)),
            cell_height_m=float(data.get("cell_height_m", cls.cell_height_m)),
            min_island_area_m2=float(data.get("min_island_area_m2", cls.min_island_area_m2)),
            max_floor_elevation_delta_m=float(data.get("max_floor_elevation_delta_m", cls.max_floor_elevation_delta_m)),
        ).validate()


def _node_exe() -> str:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js runtime was not found on PATH; required for headless Recast NavMesh generation.")
    return node


def _write_mesh_bin(path: Path, verts_f32: np.ndarray, faces_u32: np.ndarray) -> None:
    with path.open("wb") as fh:
        fh.write(struct.pack("<II", len(verts_f32), len(faces_u32)))
        fh.write(np.ascontiguousarray(verts_f32, dtype="<f4").tobytes())
        fh.write(np.ascontiguousarray(faces_u32, dtype="<u4").tobytes())


def read_walk_mesh_bin(path: Path) -> tuple[np.ndarray, np.ndarray]:
    data = path.read_bytes()
    nv, nf = struct.unpack_from("<II", data, 0)
    pos_end = 8 + nv * 12
    verts = np.frombuffer(data, dtype="<f4", count=nv * 3, offset=8).reshape(nv, 3).copy()
    faces = np.frombuffer(data, dtype="<u4", count=nf * 3, offset=pos_end).reshape(nf, 3).copy()
    return verts, faces


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def build_navigation_assets(
    output_dir: Path,
    nav_dir: Path,
    params: NavParams | None = None,
    calibration: ScaleCalibration | None = None,
    force: bool = False,
) -> dict:
    """Builds and caches Recast NavMesh, floor regions, obstacles, occupancy map, and metadata."""
    from .mapgen import generate_indoor_map

    params = (params or NavParams()).validate()
    calibration = calibration or ScaleCalibration()

    obj_path = output_dir / "model.obj"
    splat_frame_path = output_dir / "splat_frame.json"
    info_path = output_dir / "info.json"

    if not obj_path.is_file():
        splat_exists = (output_dir / "splat.ply").is_file()
        raise FileNotFoundError(
            "Accurate structural navigation requires a geometry mesh (model.obj). "
            + ("This scene currently has only a Gaussian splat (splat.ply); use Convert to Mesh first." if splat_exists else "No reconstructed model.obj found.")
        )

    sig = source_signature(obj_path, splat_frame_path if splat_frame_path.exists() else None)
    params_dict = asdict(params)
    cal_dict = calibration.to_dict()
    meta_path = nav_dir / "navigation_metadata.json"
    nav_bin_path = nav_dir / "navmesh.bin"
    occ_path = nav_dir / "occupancy_grid.json"
    map_png_path = nav_dir / "floor_map.png"

    if not force and meta_path.is_file() and nav_bin_path.is_file() and occ_path.is_file() and map_png_path.is_file():
        try:
            existing = json.loads(meta_path.read_text(encoding="utf-8"))
            if (
                existing.get("schema_version") == 1
                and existing.get("source_signature") == sig
                and existing.get("params") == params_dict
                and existing.get("scale_calibration") == cal_dict
                and existing.get("status") == "ready"
            ):
                return {**existing, "cache_hit": True}
        except (OSError, json.JSONDecodeError):
            pass

    t_total0 = time.perf_counter()
    info = {}
    if info_path.is_file():
        try:
            info = json.loads(info_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            info = {}

    camera_height_m = float(info.get("options", {}).get("camera_height_m", 1.5))
    mesh: MeshData = load_obj_mesh(obj_path, scale_factor=calibration.factor)
    cam_views = load_camera_views(splat_frame_path, scale_factor=calibration.factor)

    floor_info: FloorAnalysis = analyze_floors(
        mesh,
        max_slope_deg=params.max_slope_deg,
        agent_height_m=params.agent_height_m,
        camera_views=cam_views,
        camera_height_m=camera_height_m,
    )
    comp_verts, comp_faces, comp_stats = build_computational_mesh(mesh, floor_info, agent_height_m=params.agent_height_m)
    obstacles_data = extract_obstacles(mesh, floor_info, agent_height_m=params.agent_height_m)

    bmin = comp_verts.min(axis=0)
    bmax = comp_verts.max(axis=0)
    span_x = float(bmax[0] - bmin[0])
    span_z = float(bmax[2] - bmin[2])
    grid_cells_x = math.ceil(span_x / params.cell_size_m)
    grid_cells_z = math.ceil(span_z / params.cell_size_m)
    use_tiled = max(grid_cells_x, grid_cells_z) > 1200

    # Adaptive minimum cell size safeguard only if huge scan > 4000 cells along one axis
    effective_params = params
    warnings: list[str] = []
    if max(grid_cells_x, grid_cells_z) > 4000:
        safe_cs = round(max(span_x, span_z) / 3600.0, 3)
        warnings.append(f"Large scene span ({span_x:.1f}m x {span_z:.1f}m); voxel cell size raised from {params.cell_size_m}m to {safe_cs}m.")
        effective_params = NavParams(
            agent_radius_m=params.agent_radius_m,
            agent_height_m=params.agent_height_m,
            max_climb_m=params.max_climb_m,
            max_slope_deg=params.max_slope_deg,
            cell_size_m=safe_cs,
            cell_height_m=params.cell_height_m,
            min_island_area_m2=params.min_island_area_m2,
            max_floor_elevation_delta_m=params.max_floor_elevation_delta_m,
        )

    recast_cfg = effective_params.to_recast_config(tile_size_vx=48 if use_tiled else 0)

    nav_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="symbionex-recast-") as tmp:
        tmp_dir = Path(tmp)
        mesh_bin = tmp_dir / "comp_mesh.bin"
        walk_bin = tmp_dir / "walk_mesh.bin"
        nav_out = tmp_dir / "navmesh.bin"
        rep_out = tmp_dir / "report.json"
        cfg_json = tmp_dir / "config.json"

        _write_mesh_bin(mesh_bin, comp_verts, comp_faces)
        cfg_json.write_text(json.dumps({
            "meshBinPath": str(mesh_bin),
            "navMeshOutPath": str(nav_out),
            "walkMeshOutPath": str(walk_bin),
            "reportOutPath": str(rep_out),
            "useTiled": use_tiled,
            "recastConfig": recast_cfg,
            "filterOptions": {
                "floorY": floor_info.floor_y,
                "ceilingY": floor_info.ceiling_y,
                "minIslandAreaM2": effective_params.min_island_area_m2,
                "maxFloorElevationDelta": effective_params.max_floor_elevation_delta_m,
            },
        }), encoding="utf-8")

        proc = subprocess.run(
            [_node_exe(), str(RECAST_CLI), "build", str(cfg_json)],
            capture_output=True, text=True, timeout=180,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
        )
        if proc.returncode != 0 or not rep_out.exists() or not nav_out.exists():
            err_msg = proc.stderr.strip() or proc.stdout.strip()
            if rep_out.exists():
                try:
                    err_msg = json.loads(rep_out.read_text(encoding="utf-8")).get("error", err_msg)
                except Exception:
                    pass
            raise RuntimeError(f"Recast NavMesh generation failed: {err_msg}")

        recast_report = json.loads(rep_out.read_text(encoding="utf-8"))
        walk_verts, walk_faces = read_walk_mesh_bin(walk_bin)
        _atomic_write_bytes(nav_bin_path, nav_out.read_bytes())

    if recast_report.get("walkable_polys", 0) == 0:
        warnings.append("No walkable floor polygons survived agent radius/height clearance filters. Try lowering agent radius or inspecting mesh scale.")
    elif recast_report.get("walkable_regions_count", 0) > 1:
        warnings.append(f"Walkable NavMesh consists of {recast_report['walkable_regions_count']} disconnected regions (gaps, narrow doorways, or reconstruction holes).")

    # Generate 2D indoor map + occupancy grid in the exact same calibrated metric coordinate frame
    t_map0 = time.perf_counter()
    map_info = generate_indoor_map(
        mesh=mesh,
        floor_info=floor_info,
        walk_verts=walk_verts,
        walk_faces=walk_faces,
        nav_dir=nav_dir,
        agent_height_m=effective_params.agent_height_m,
        camera_views=cam_views,
    )
    map_ms = (time.perf_counter() - t_map0) * 1000.0

    # Save supporting scene navigation assets
    _atomic_write_json(nav_dir / "obstacles.json", obstacles_data)
    _atomic_write_json(nav_dir / "floor_regions.json", {
        "primary_floor": floor_info.to_dict(),
        "regions": recast_report.get("floor_regions", []),
    })
    _atomic_write_json(nav_dir / "scale_calibration.json", cal_dict)

    pois_path = nav_dir / "pois.json"
    if not pois_path.exists():
        _atomic_write_json(pois_path, {"version": 1, "pois": []})

    total_ms = (time.perf_counter() - t_total0) * 1000.0
    metadata = {
        "schema_version": 1,
        "status": "ready" if recast_report.get("walkable_polys", 0) > 0 else "incomplete",
        "source_signature": sig,
        "source_mesh": "output/model.obj",
        "has_splat": (output_dir / "splat.ply").is_file(),
        "params": params_dict,
        "effective_recast_config": recast_cfg,
        "scale_calibration": cal_dict,
        "bounds_metric": {
            "min": [round(float(x), 4) for x in bmin],
            "max": [round(float(x), 4) for x in bmax],
        },
        "floor": floor_info.to_dict(),
        "mesh_stats": comp_stats,
        "navmesh": {
            "file": "navmesh.bin",
            "generator": recast_report.get("generator"),
            "bytes": recast_report.get("navmesh_bytes"),
            "walkable_polys": recast_report.get("walkable_polys"),
            "walkable_area_m2": recast_report.get("walkable_area_m2"),
            "walkable_regions_count": recast_report.get("walkable_regions_count"),
            "total_components": recast_report.get("total_components"),
            "generation_ms": recast_report.get("generation_ms"),
        },
        "map": map_info,
        "obstacles_count": obstacles_data["obstacle_count"],
        "warnings": warnings,
        "timings_ms": {
            "recast_navmesh_ms": recast_report.get("generation_ms"),
            "indoor_map_ms": round(map_ms, 1),
            "total_pipeline_ms": round(total_ms, 1),
        },
        "cache_hit": False,
    }
    _atomic_write_json(meta_path, metadata)
    return metadata


def query_route_cli(nav_bin_path: Path, start: tuple[float, float, float], end: tuple[float, float, float]) -> dict:
    """Runs Detour NavMeshQuery pathfinding headlessly against a saved navmesh.bin."""
    if not nav_bin_path.is_file():
        raise FileNotFoundError(f"NavMesh binary not found: {nav_bin_path}")
    with tempfile.TemporaryDirectory(prefix="symbionex-query-") as tmp:
        tmp_dir = Path(tmp)
        req_f = tmp_dir / "req.json"
        res_f = tmp_dir / "res.json"
        req_f.write_text(json.dumps({
            "navMeshPath": str(nav_bin_path),
            "start": {"x": float(start[0]), "y": float(start[1]), "z": float(start[2])},
            "end": {"x": float(end[0]), "y": float(end[1]), "z": float(end[2])},
        }), encoding="utf-8")
        proc = subprocess.run(
            [_node_exe(), str(RECAST_CLI), "query", str(req_f), str(res_f)],
            capture_output=True, text=True, timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
        )
        if proc.returncode != 0 or not res_f.exists():
            raise RuntimeError(f"Route query failed: {proc.stderr or proc.stdout}")
        return json.loads(res_f.read_text(encoding="utf-8"))
