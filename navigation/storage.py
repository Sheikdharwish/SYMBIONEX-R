"""Scene resolution, strict path safety, calibration persistence, and portable bundle export."""
from __future__ import annotations

import io
import json
import os
import re
import zipfile
from pathlib import Path

from .coords import ScaleCalibration
from .navmesh import NavParams, build_navigation_assets

EXAMPLE_SCENE_ID = "example:creatine-jar"
SCENE_ID_RE = re.compile(r"^(?:example:[a-zA-Z0-9_-]{1,64}|[a-zA-Z0-9._-]{1,120})$")


def validate_scene_id(scene_id: str) -> str:
    sid = str(scene_id or "").strip()
    if not sid or ".." in sid or "/" in sid or "\\" in sid or not SCENE_ID_RE.match(sid):
        raise ValueError("Invalid scene identifier.")
    return sid


def resolve_scene_dirs(scene_id: str, projects_root: Path, root: Path) -> tuple[str, Path, Path]:
    """Returns (canonical_scene_id, output_dir, nav_dir) while guarding against path traversal."""
    sid = validate_scene_id(scene_id)
    if sid in (EXAMPLE_SCENE_ID, "example: creatine-jar"):
        base = (root / "examples" / "creatine-jar").resolve()
        out_dir = base / "output"
        nav_dir = base / "navigation"
        if not out_dir.is_dir():
            raise KeyError("Example scene output directory not found.")
        return EXAMPLE_SCENE_ID, out_dir, nav_dir

    proj_base = projects_root.resolve()
    scene_root = (proj_base / sid).resolve()
    try:
        scene_root.relative_to(proj_base)
    except ValueError as exc:
        raise ValueError("Scene path outside projects directory.") from exc

    out_dir = scene_root / "output"
    if not scene_root.is_dir() or not out_dir.is_dir():
        raise KeyError(f"Scene '{sid}' not found.")
    return sid, out_dir, scene_root / "navigation"


def load_calibration(nav_dir: Path) -> ScaleCalibration:
    cal_file = nav_dir / "scale_calibration.json"
    if not cal_file.is_file():
        return ScaleCalibration()
    try:
        return ScaleCalibration.from_dict(json.loads(cal_file.read_text(encoding="utf-8")))
    except (OSError, ValueError, json.JSONDecodeError):
        return ScaleCalibration()


def save_calibration(nav_dir: Path, payload: dict) -> ScaleCalibration:
    cal = ScaleCalibration.from_dict(payload)
    nav_dir.mkdir(parents=True, exist_ok=True)
    cal_file = nav_dir / "scale_calibration.json"
    tmp = cal_file.with_name(f"{cal_file.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(cal.to_dict(), indent=2), encoding="utf-8")
    os.replace(tmp, cal_file)
    return cal


def load_navigation_bundle(
    scene_id: str,
    projects_root: Path,
    root: Path,
    root_url_prefix: str = "",
) -> dict:
    """Loads existing cached navigation metadata & asset URLs without rebuilding unless requested."""
    sid, out_dir, nav_dir = resolve_scene_dirs(scene_id, projects_root, root)
    meta_path = nav_dir / "navigation_metadata.json"
    pois_path = nav_dir / "pois.json"

    def rel_url(p: Path) -> str | None:
        if not p.is_file():
            return None
        try:
            return root_url_prefix + "/" + p.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return None

    pois = []
    if pois_path.is_file():
        try:
            pois = json.loads(pois_path.read_text(encoding="utf-8")).get("pois", [])
        except (OSError, json.JSONDecodeError):
            pois = []

    metadata = None
    if meta_path.is_file():
        try:
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            metadata = None

    obstacles = None
    obs_path = nav_dir / "obstacles.json"
    if obs_path.is_file():
        try:
            obstacles = json.loads(obs_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            obstacles = None

    floor_regions = None
    fr_path = nav_dir / "floor_regions.json"
    if fr_path.is_file():
        try:
            floor_regions = json.loads(fr_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            floor_regions = None

    return {
        "scene_id": sid,
        "has_model_obj": (out_dir / "model.obj").is_file(),
        "has_splat": (out_dir / "splat.ply").is_file(),
        "navigation_ready": bool(metadata and metadata.get("status") == "ready" and (nav_dir / "navmesh.bin").is_file()),
        "metadata": metadata,
        "pois": pois,
        "obstacles": obstacles,
        "floor_regions": floor_regions,
        "calibration": load_calibration(nav_dir).to_dict(),
        "urls": {
            "model_url": rel_url(out_dir / "model.obj"),
            "splat_url": rel_url(out_dir / "splat.ply"),
            "splat_frame_url": rel_url(out_dir / "splat_frame.json"),
            "navmesh_url": rel_url(nav_dir / "navmesh.bin"),
            "floor_map_url": rel_url(nav_dir / "floor_map.png"),
            "occupancy_grid_url": rel_url(nav_dir / "occupancy_grid.json"),
            "pois_url": rel_url(nav_dir / "pois.json"),
            "metadata_url": rel_url(nav_dir / "navigation_metadata.json"),
        },
    }


def generate_scene_navigation(
    scene_id: str,
    projects_root: Path,
    root: Path,
    params_dict: dict | None = None,
    calibration_dict: dict | None = None,
    force: bool = False,
) -> dict:
    sid, out_dir, nav_dir = resolve_scene_dirs(scene_id, projects_root, root)
    params = NavParams.from_dict(params_dict)
    cal = save_calibration(nav_dir, calibration_dict) if calibration_dict is not None else load_calibration(nav_dir)
    build_navigation_assets(out_dir, nav_dir, params=params, calibration=cal, force=force)
    return load_navigation_bundle(sid, projects_root, root)


def export_navigation_zip(scene_id: str, projects_root: Path, root: Path) -> bytes:
    """Exports scene navigation assets (and metadata) as a self-contained zip archive."""
    sid, _out_dir, nav_dir = resolve_scene_dirs(scene_id, projects_root, root)
    if not nav_dir.is_dir():
        raise FileNotFoundError(f"No navigation assets generated yet for '{sid}'.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(nav_dir.rglob("*")):
            if file.is_file():
                zf.write(file, file.relative_to(nav_dir).as_posix())
    return buf.getvalue()
