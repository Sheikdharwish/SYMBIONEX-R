"""End-to-end run: video or photos -> frames -> camera poses -> Gaussian splat and/or textured mesh."""
from __future__ import annotations

import gc
import json
import shutil
import time
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import numpy as np

from . import cache, controller, frames, meshio, mvs, orient, photos, quality_gate, sfm, splat, system, tiles
from .tools import ROOT, Runner, ToolError

PROJECTS = ROOT / "projects"
RUN_LOCK = PROJECTS / ".running"
# Page file is pre-grown to this much free commit before splat training (disk and page-file cap permitting).
SPLAT_COMMIT_TARGET_GB = 12.0
# COLMAP/OpenMVS builds may open files through narrow-char APIs, so project paths stay ASCII.
_TR_ASCII = str.maketrans("ıİşŞğĞüÜöÖçÇ", "iIsSgGuUoOcC")


@dataclass(frozen=True)
class Quality:
    label: str
    frames: frames.FrameBudget
    image_size: int
    mvs: mvs.MvsSettings
    splat_steps: int
    splat_px: int


QUALITIES = {
    # dense_px / refine_px are targets: small (e.g. messenger-compressed) videos run at full size.
    # "ultra" is the quality-constrained fast mode validated against original high quality.
    "ultra": Quality("Ultra-Fast (Quality Preserving)", frames.FrameBudget(2.2, 60, 220), 1920,
                     mvs.MvsSettings(1280, False, 960, 0, 8192, pm_src_views=8, pm_iterations=4, pm_samples=12, refine_reduce_memory=False),
                     15000, 1600),
    "fast": Quality("Fast Preview", frames.FrameBudget(1.5, 40, 100), 1280, mvs.MvsSettings(960, False, 640, 1, 4096), 7000, 1280),
    "normal": Quality("Balanced", frames.FrameBudget(2.0, 80, 300), 1600, mvs.MvsSettings(1280, False, 640, 0, 8192), 15000, 1600),
    "high": Quality("Original Max Quality", frames.FrameBudget(4.0, 120, sfm.MAX_FRAMES), 2400,
                    mvs.MvsSettings(1600, True, 1200, 0, 8192, pm_src_views=8, pm_iterations=5, pm_samples=15, refine_reduce_memory=False),
                    30000, 1920),
}

# Share of the progress bar each stage owns.
STAGES = [("frames", "Selecting frames", 0.05), ("sfm", "Solving camera poses", 0.15),
          ("mvs", "Building dense mesh and texture", 0.60), ("orient", "Aligning model", 0.03),
          ("splat", "Training Gaussian splat", 0.30)]


@dataclass(frozen=True)
class Options:
    video: Path
    quality: str = "ultra"
    camera_height_m: float = 1.5
    mesh: bool = True       # OpenMVS textured mesh (OBJ); costs most of the runtime and CPU
    splat: bool = True
    keep_work: bool = False
    resource_mode: str = "dedicated"
    progressive: bool = True
    use_cache: bool = True
    intelligent_keyframes: bool | None = None


@dataclass(frozen=True)
class Result:
    folder: Path
    model: Path | None
    splat: Path | None
    info: dict


class Progress:
    """Maps per-stage 0..1 progress onto one overall bar and reports the active stage name."""

    def __init__(self, report: Callable[[float, str], None], skip: frozenset[str] = frozenset()):
        self._stages = [s for s in STAGES if s[0] not in skip]
        self._total = sum(w for _, _, w in self._stages)
        self._report = report

    def stage(self, key: str) -> Callable[[float], None]:
        start = 0.0
        for k, label, weight in self._stages:
            if k == key:
                self._report(start / self._total, label)
                return lambda p, s=start, w=weight, lb=label: self._report((s + w * p) / self._total, lb)
            start += weight
        raise KeyError(key)


def new_project(video: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    ascii_stem = unicodedata.normalize("NFKD", video.stem.translate(_TR_ASCII)).encode("ascii", "ignore").decode()
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in ascii_stem)[:40].strip("_") or "scan"
    folder = PROJECTS / f"{safe}_{stamp}"
    folder.mkdir(parents=True)
    return folder


def _check_memory() -> None:
    if problem := system.memory_problem():
        raise RuntimeError(problem)


def run(opts: Options, runner: Runner, report: Callable[[float, str], None],
        on_stage: Callable[[str, dict], None] | None = None) -> Result:
    if opts.quality not in QUALITIES:
        raise ValueError(f"Unknown quality: {opts.quality}")
    if not (opts.video.is_file() or opts.video.is_dir()):
        raise FileNotFoundError(f"Video or photo folder not found: {opts.video}")
    if not (opts.mesh or opts.splat):
        raise ValueError("Select at least one output: Mesh or Gaussian Splat.")
    _check_memory()
    with system.RunLock(RUN_LOCK):
        return _run(opts, runner, report, on_stage=on_stage)


def _train_splat(dense: Path, out: Path, frame: orient.Frame, splat_steps: int, target_px: int,
                 runner: Runner, progress, fatal: bool,
                 max_preferred_tiles: int | None = 2) -> tuple[Path | None, str | None]:
    """Returns (splat.ply, error). When a mesh already exists the splat is optional, so a
    failure is reported instead of throwing away the finished mesh."""
    try:
        committable = system.grow_commit(SPLAT_COMMIT_TARGET_GB)
        free = min(committable, system.free_memory_gb()[0])
        budget = free * splat.MEMORY_SAFETY
        plan = tiles.plan_budget(budget, *mvs._image_size(dense / "images"), target_px)
        if plan is None:
            raise RuntimeError(
                f"Not enough memory for Gaussian splat: currently {free:.1f} GB available. "
                f"Top memory users: {system.describe_top_users()}.")
        splat_px, max_splats = plan
        if splat_px < target_px or max_splats < tiles.TILE_SPLATS:
            runner.log(f"Splat: {free:.1f} GB available memory; scaling to {splat_px}px ({max_splats:,} splats/tile).")
        else:
            runner.log(f"Splat: {free:.1f} GB available memory; scene will be tiled if needed and "
                       f"trained at full resolution ({splat_px}px).")
        ply = tiles.train(
            dense, out, frame, splat_steps, splat_px, budget, runner, progress,
            max_splats=max_splats, max_preferred_tiles=max_preferred_tiles,
        )
        splat.write_frame(frame, ply, dense / "sparse" / "images.bin", out / "splat_frame.json")
        return ply, None
    except (RuntimeError, OSError) as exc:
        if fatal:
            raise
        runner.log(f"WARNING: Gaussian splat failed, keeping mesh results.\n{exc}")
        return None, str(exc).splitlines()[0]


def _run(opts: Options, runner: Runner, report: Callable[[float, str], None],
         on_stage: Callable[[str, dict], None] | None = None) -> Result:
    q = QUALITIES[opts.quality]
    src_size = None if opts.video.is_dir() else frames.video_size(opts.video)
    plan = controller.build_execution_plan(opts.quality, resource_mode=opts.resource_mode, source_size=src_size)
    use_intel = plan.intelligent_keyframes if opts.intelligent_keyframes is None else bool(opts.intelligent_keyframes)

    if hasattr(runner, "threads") and getattr(runner, "resource_mode", None) == opts.resource_mode:
        runner.threads = plan.threads

    wanted = {"mvs": opts.mesh, "orient": opts.mesh, "splat": opts.splat}
    skip = frozenset(k for k, on in wanted.items() if not on)
    prog = Progress(report, skip)
    folder = new_project(opts.video)
    work, out = folder / "work", folder / "output"
    started = time.time()
    runner.log(
        f"Project folder: {folder} | Mode: {q.label} | Resources: {opts.resource_mode} ({plan.threads} threads)"
    )
    for note in plan.notes:
        runner.log(f"Controller: {note}")

    t0 = time.perf_counter()
    timings_s: dict[str, float] = {}
    cache_hits: list[str] = []
    c_root = cache.cache_root(PROJECTS)
    in_fp = cache.input_fingerprint(opts.video) if opts.use_cache else ""

    frames_dir = work / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    kf_info = None

    # --- Stage 1: Frame / Keyframe selection with content cache ---
    frames_key = cache.stage_key(
        in_fp, "frames",
        {"quality": opts.quality, "intel": use_intel, "is_dir": opts.video.is_dir(),
         "budget": (q.frames.per_second, q.frames.minimum, q.frames.maximum)},
    ) if opts.use_cache else ""
    cached_frames_dir = cache.has_valid(c_root, frames_key, ("frames",)) if frames_key else None

    if cached_frames_dir is not None:
        cache.copy_tree_fast(cached_frames_dir / "frames", frames_dir)
        kept = len(list(frames_dir.glob("*.jpg")))
        if (cached_frames_dir / "keyframe_report.json").is_file():
            shutil.copy2(cached_frames_dir / "keyframe_report.json", work / "keyframe_report.json")
        cache_hits.append("frames")
        runner.log(f"Cache hit (frames): reused {kept} selected frames.")
        prog.stage("frames")(1.0)
    elif opts.video.is_dir():
        kept, dropped = photos.import_photos(opts.video, frames_dir, runner, prog.stage("frames"))
        runner.log(f"Imported {kept} photos" + (f", dropped {dropped} blurry photo(s)." if dropped else "."))
        if opts.use_cache and frames_key:
            cache.save_stage(c_root, frames_key, {"frames": frames_dir})
    else:
        if warning := frames.low_resolution_warning(src_size):
            runner.log(f"WARNING: {warning}")
        kf_info = frames.extract_with_report(
            opts.video, frames_dir, q.frames, runner, prog.stage("frames"),
            intelligent=use_intel, keep_pool=True,
        )
        kept = int(kf_info["kept"])
        runner.log(
            f"Selected {kept} keyframes from {kf_info['total_candidates']} candidates "
            f"({'motion-aware' if use_intel else 'uniform'})."
        )
        if on_stage:
            on_stage("frames_ready", {"frames": kept, "total_candidates": kf_info["total_candidates"]})
    timings_s["frames"] = round(time.perf_counter() - t0, 2)

    # --- Stage 2: SfM Camera Pose Reconstruction with Cache & Coverage Fallback ---
    t_sfm = time.perf_counter()
    sfm_key = cache.stage_key(
        in_fp, "sfm",
        {"frames_key": frames_key, "image_size": q.image_size, "kept": kept},
    ) if opts.use_cache else ""
    cached_sfm_dir = cache.has_valid(
        c_root, sfm_key, ("dense/sparse/images.bin", "dense/sparse/cameras.bin", "dense/images")
    ) if sfm_key else None

    sparse_components = 1
    if cached_sfm_dir is not None:
        dense = work / "dense"
        cache.copy_tree_fast(cached_sfm_dir / "dense", dense)
        registered = sfm.registered_images(dense / "sparse")
        cache_hits.append("sfm")
        runner.log(f"Cache hit (SfM): reused {registered}/{kept} solved cameras.")
        prog.stage("sfm")(1.0)
    else:
        dense, registered = sfm.run(frames_dir, work, q.image_size, runner, prog.stage("sfm"))
        sfm_ok, sfm_eval = quality_gate.evaluate_sfm(work / "sparse", kept)
        sparse_components = int(sfm_eval["sparse_components"])
        # Coverage safeguard: if intelligent keyframing fragmented SfM, recover uniform pool and retry SfM
        if not sfm_ok and use_intel and kf_info and kf_info.get("pool_dir") and Path(kf_info["pool_dir"]).is_dir():
            runner.log(
                f"Keyframe coverage safeguard triggered ({sfm_eval}); recovering uniform frame pool and re-solving cameras."
            )
            kept = frames.recover_frames(Path(kf_info["pool_dir"]), frames_dir, q.frames, kf_info["scores"])
            dense, registered = sfm.run(frames_dir, work, q.image_size, runner, prog.stage("sfm"))
            _, sfm_eval2 = quality_gate.evaluate_sfm(work / "sparse", kept)
            sparse_components = int(sfm_eval2["sparse_components"])
            if opts.use_cache and frames_key:
                # Store the recovered frame set so subsequent cache hits use the reliable set
                cache.save_stage(c_root, frames_key, {"frames": frames_dir})
        elif opts.use_cache and frames_key and (work / "frames").is_dir():
            save_items = {"frames": frames_dir}
            if (work / "keyframe_report.json").is_file():
                save_items["keyframe_report.json"] = work / "keyframe_report.json"
            cache.save_stage(c_root, frames_key, save_items)

        if opts.use_cache and sfm_key:
            cache.save_stage(c_root, sfm_key, {"dense": dense}, meta={"registered": registered, "kept": kept})

    if kf_info and kf_info.get("pool_dir"):
        shutil.rmtree(Path(kf_info["pool_dir"]), ignore_errors=True)

    timings_s["sfm"] = round(time.perf_counter() - t_sfm, 2)
    runner.log(f"Found camera poses for {registered}/{kept} frames.")
    if on_stage:
        on_stage("sfm_ready", {"frames": kept, "registered": registered, "sfm_s": timings_s["sfm"]})

    return _reconstruct(
        opts, folder, dense, kept, registered, started, runner, report, prog,
        timings_s=timings_s, plan=plan, cache_hits=cache_hits,
        sfm_key=sfm_key, sparse_components=sparse_components, on_stage=on_stage,
    )


def resume_from_cameras(folder: Path, opts: Options, runner: Runner,
                        report: Callable[[float, str], None],
                        on_stage: Callable[[str, dict], None] | None = None) -> Result:
    """Reruns everything after camera solving for a scan whose later stage failed (disk, memory),
    reusing work/dense so the frame and SfM stages are not repeated."""
    dense = folder / "work" / "dense"
    if not (dense / "sparse" / "images.bin").exists():
        raise FileNotFoundError(f"{folder.name}: camera data missing, this scan must be run from scratch.")
    if not (opts.mesh or opts.splat):
        raise ValueError("Select at least one output: Mesh or Gaussian Splat.")
    _check_memory()
    for stale in dense.glob("*.dmap*"):
        stale.unlink()
    registered = sfm.registered_images(dense / "sparse")
    kept = max(len(list((folder / "work" / "frames").glob("*.jpg"))), registered)
    plan = controller.build_execution_plan(opts.quality, resource_mode=opts.resource_mode)
    wanted = {"frames": False, "sfm": False, "mvs": opts.mesh, "orient": opts.mesh, "splat": opts.splat}
    prog = Progress(report, frozenset(k for k, on in wanted.items() if not on))
    with system.RunLock(RUN_LOCK):
        return _reconstruct(opts, folder, dense, kept, registered, time.time(), runner, report, prog,
                            plan=plan, on_stage=on_stage)


def _reconstruct(opts: Options, folder: Path, dense: Path, kept: int, registered: int, started: float,
                 runner: Runner, report: Callable[[float, str], None], prog: Progress,
                 timings_s: dict[str, float] | None = None,
                 plan: controller.ExecutionPlan | None = None,
                 cache_hits: list[str] | None = None,
                 sfm_key: str = "",
                 sparse_components: int = 1,
                 on_stage: Callable[[str, dict], None] | None = None) -> Result:
    q = QUALITIES[opts.quality]
    plan = plan or controller.build_execution_plan(opts.quality, resource_mode=opts.resource_mode)
    work, out = folder / "work", folder / "output"
    timings_s = dict(timings_s or {})
    cache_hits = list(cache_hits or [])
    cams = orient.camera_centers(dense / "sparse" / "images.bin")

    # Apply adaptive controller MVS settings while preserving q defaults when unset
    eff_mvs = mvs.MvsSettings(
        dense_px=min(q.mvs.dense_px, plan.dense_px) if opts.quality != "high" else q.mvs.dense_px,
        refine=plan.refine if opts.quality != "high" else q.mvs.refine,
        refine_px=plan.refine_px if opts.quality != "high" else q.mvs.refine_px,
        texture_level=q.mvs.texture_level,
        max_texture=q.mvs.max_texture,
        pm_src_views=plan.pm_src_views,
        pm_iterations=plan.pm_iterations,
        pm_samples=plan.pm_samples,
        pm_cache_gb=plan.pm_cache_gb,
        pm_geom_consistency=plan.pm_geom_consistency,
        refine_reduce_memory=plan.refine_reduce_memory,
    )

    c_root = cache.cache_root(PROJECTS)
    fused_key = ""
    cached_fused = None
    if opts.use_cache and sfm_key and opts.mesh:
        fused_key = cache.stage_key(
            sfm_key, "fused",
            {"dense_px": eff_mvs.dense_px, "iters": eff_mvs.pm_iterations, "samples": eff_mvs.pm_samples,
             "src": eff_mvs.pm_src_views, "geom": eff_mvs.pm_geom_consistency},
        )
        cf_dir = cache.has_valid(c_root, fused_key, ("fused.ply",))
        if cf_dir is not None:
            cached_fused = cf_dir / "fused.ply"
            cache_hits.append("fused")

    result = faces = None
    nav_meta = None
    progressive_mesh_s = None
    if opts.mesh:
        t_mvs = time.perf_counter()
        result = mvs.run(dense, out, eff_mvs, runner, prog.stage("mvs"), cached_fused_ply=cached_fused)
        timings_s["mvs"] = round(time.perf_counter() - t_mvs, 2)
        if result.sub_timings:
            timings_s["mvs_detail"] = result.sub_timings

        if opts.use_cache and fused_key and cached_fused is None and (dense / "fused.ply").is_file():
            fused_items = {"fused.ply": dense / "fused.ply"}
            if (dense / "fused.ply.vis").is_file():
                fused_items["fused.ply.vis"] = dense / "fused.ply.vis"
            cache.save_stage(c_root, fused_key, fused_items)

        t_orient = time.perf_counter()
        step = prog.stage("orient")
        verts, faces = meshio.read_ply(result.mesh_ply)
        frame = orient.estimate(verts, cams, opts.camera_height_m, faces)
        meshio.transform_obj(result.textured_obj, frame.apply)
        step(1.0)
        timings_s["orient"] = round(time.perf_counter() - t_orient, 2)
    else:
        t_orient = time.perf_counter()
        verts = orient.sparse_points(dense / "sparse" / "points3D.bin")
        frame = orient.estimate(verts, cams, opts.camera_height_m)
        timings_s["orient"] = round(time.perf_counter() - t_orient, 2)

    placed = frame.apply(verts)
    size = np.percentile(placed, 99, axis=0) - np.percentile(placed, 1, axis=0)
    size_list = [round(float(s), 2) for s in sorted(size, reverse=True)]
    tri_count = int(len(faces)) if faces is not None else 0

    # Release mesh/point arrays and raw depth maps before NavMesh or Brush launches
    del verts, faces, placed
    if not opts.keep_work:
        shutil.rmtree(dense / "stereo", ignore_errors=True)
        for p in (dense / "fused.ply", dense / "fused.ply.vis", *dense.glob("*.dmap*")):
            p.unlink(missing_ok=True)
    gc.collect()

    # Build NavMesh & notify progressive UI immediately when OBJ is ready (even before Splat runs)
    if opts.mesh and result is not None:
        progressive_mesh_s = round(time.time() - started, 2)
        timings_s["progressive_mesh_s"] = progressive_mesh_s
        try:
            from navigation.storage import generate_scene_navigation
            t_nav = time.perf_counter()
            nav_bundle = generate_scene_navigation(folder.name, PROJECTS, ROOT, force=False)
            nav_meta = nav_bundle.get("metadata")
            timings_s["nav_s"] = round(time.perf_counter() - t_nav, 2)
        except Exception as nav_exc:
            runner.log(f"Progressive NavMesh note: {nav_exc}")

        if on_stage and opts.progressive:
            on_stage("mesh_ready", {
                "folder": folder,
                "model": result.textured_obj,
                "triangles": tri_count,
                "size_m": size_list,
                "scale": frame.scale,
                "registered": registered,
                "frames": kept,
                "navigation_ready": bool(nav_meta and nav_meta.get("status") == "ready"),
                "progressive_mesh_s": progressive_mesh_s,
                "timings_s": dict(timings_s),
            })

    splat_ply = splat_error = None
    if opts.splat:
        t_splat = time.perf_counter()
        target_spx = q.splat_px if opts.quality == "high" else plan.splat_px
        target_steps = q.splat_steps if opts.quality == "high" else plan.splat_steps
        splat_ply, splat_error = _train_splat(
            dense, out, frame, target_steps, target_spx, runner, prog.stage("splat"),
            fatal=result is None,
            max_preferred_tiles=None if opts.quality == "high" else 2,
        )
        timings_s["splat"] = round(time.perf_counter() - t_splat, 2)
    elif (out / "splat.ply").exists():
        splat_ply = out / "splat.ply"
        splat.write_frame(frame, splat_ply, dense / "sparse" / "images.bin", out / "splat_frame.json")

    timings_s["total"] = round(time.time() - started, 2)
    qg = quality_gate.evaluate_reconstruction(registered, kept, sparse_components, tri_count, nav_meta).to_dict()
    info = {
        "video": str(opts.video), "options": {**asdict(opts), "video": str(opts.video)},
        "frames": kept, "registered": registered, "triangles": tri_count,
        "scale": frame.scale, "size_m": size_list,
        "seam_leveling": result.seam_leveling if result else None,
        "splat_error": splat_error,
        "timings_s": timings_s,
        "progressive_mesh_s": progressive_mesh_s,
        "cache_hits": cache_hits,
        "quality_gate": qg,
        "minutes": round((time.time() - started) / 60, 1),
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "info.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")

    # Record measured empirical telemetry when not skewed by full stage cache hits
    if not cache_hits:
        controller.record_telemetry(PROJECTS / "_telemetry_history.json", {
            "scene": folder.name,
            "quality": opts.quality,
            "frames": kept,
            "registered": registered,
            "triangles": tri_count,
            "timings_s": {k: v for k, v in timings_s.items() if isinstance(v, (int, float))},
        })

    if not opts.keep_work and splat_error is None:
        if result is None:
            _keep_cameras_only(work)
        else:
            shutil.rmtree(work, ignore_errors=True)
    report(1.0, "Done")
    return Result(folder, result.textured_obj if result else None, splat_ply, info)


def _keep_cameras_only(work: Path) -> None:
    """Splat previews keep work/dense (undistorted images + cameras, a few hundred MB) so that
    'Convert to Mesh' can build the mesh later without redoing frames and camera solving."""
    for child in work.iterdir():
        if child.name != "dense":
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)


def can_convert_to_mesh(folder: Path) -> bool:
    return (folder / "work" / "dense" / "sparse" / "images.bin").exists()


def resume_splat(folder: Path, quality: str, runner: Runner, report: Callable[[float, str], None]) -> Result:
    """Retrains only the splat for a scan whose mesh finished but whose splat failed."""
    dense, out = folder / "work" / "dense", folder / "output"
    if not (dense / "sparse" / "images.bin").exists():
        raise FileNotFoundError(f"{folder.name}: camera data missing, this scan must be run from scratch.")
    info_path = out / "info.json"
    info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else {}
    height = info.get("options", {}).get("camera_height_m", Options.camera_height_m)
    cams = orient.camera_centers(dense / "sparse" / "images.bin")
    mesh_ply = next((dense / n for n in ("scene_refined.ply", "scene_mesh.ply") if (dense / n).exists()), None)
    if mesh_ply:   # same inputs as the original run, so the splat lines up with the saved mesh
        verts, faces = meshio.read_ply(mesh_ply)
        frame = orient.estimate(verts, cams, height, faces)
    else:
        frame = orient.estimate(orient.sparse_points(dense / "sparse" / "points3D.bin"), cams, height)
    _check_memory()
    q_s = QUALITIES[quality]
    with system.RunLock(RUN_LOCK):
        ply, _ = _train_splat(dense, out, frame, q_s.splat_steps, q_s.splat_px, runner,
                              Progress(report, frozenset({"frames", "sfm", "mvs", "orient"})).stage("splat"),
                              fatal=True)
    info = {**info, "splat_error": None}
    info_path.write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    model = out / "model.obj"
    report(1.0, "Done")
    return Result(folder, model if model.exists() else None, ply, info)
