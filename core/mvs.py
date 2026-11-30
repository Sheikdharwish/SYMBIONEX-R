"""Dense reconstruction with OpenMVS: undistorted COLMAP workspace -> textured OBJ mesh."""
from __future__ import annotations

import math
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

from . import mesh_clean, sfm
from .tools import COLMAP, WORKER_THREADS, Runner, ToolError, cuda_gpu, openmvs, runner_threads

# Faces no camera saw get this colour. OpenMVS defaults to bright orange (0xFF7F27), which drew the
# eye to every hole in the first phone scan; a neutral grey reads as "unscanned" instead.
EMPTY_RGB = (110, 110, 110)
EMPTY_COLOR_ARG = (EMPTY_RGB[0] << 16) | (EMPTY_RGB[1] << 8) | EMPTY_RGB[2]
# Seam leveling can crush whole patches to black; above this share we re-texture without it.
MAX_BLACK_SHARE = 0.05
# DensifyPointCloud logs one estimate per view for each patch-match pass (photometric + geometric refinements).
DEPTH_PASSES = 3


# Measured on a failed 1910x1072 run: 401 .dmap files took 16 GB, ~19 bytes per pixel per file,
# and each view writes a depth map plus its geometric-refined copy.
DMAP_BYTES_PER_PIXEL = 2 * 19
DISK_RESERVE_GB = 4.0     # the mesh, textures and Windows' growing page file share the same disk

# RefineMesh auto-decimates by default (83k -> 15k faces on a desk scan); cap only to protect memory.
REFINE_MAX_FACES = 1_500_000


@dataclass(frozen=True)
class MvsSettings:
    dense_px: int           # target long side for depth maps; downscaling only kicks in above it
    refine: bool            # RefineMesh is slow on CPU; fast when --reduce-memory 0 and high threads
    refine_px: int
    texture_level: int
    max_texture: int        # atlas page size in pixels
    pm_src_views: int = 8
    pm_iterations: int | None = None
    pm_samples: int | None = None
    pm_cache_gb: int = 8
    pm_geom_consistency: bool = True
    refine_reduce_memory: bool = False


def resolution_level(long_side: int, target_px: int) -> int:
    """OpenMVS halves images per level; pick the first level at or below the target.

    Rounding to the nearest level kept 1910 px frames at full size for a 1600 px target, and 269
    such depth maps filled 16 GB of disk in 55 minutes before the run died.
    """
    if long_side <= target_px:
        return 0
    return max(0, math.ceil(float(np.log2(long_side / target_px))))


def depth_disk_gb(views: int, width: int, height: int, level: int) -> float:
    """Disk the depth maps will take (depth + geometric-refined copy per view)."""
    pixels = (width >> level) * (height >> level)
    return views * pixels * DMAP_BYTES_PER_PIXEL / 2**30


def _image_size(images: Path) -> tuple[int, int]:
    first = next(iter(sorted(images.glob("*"))), None)
    if first is None:
        return 0, 0
    with Image.open(first) as im:
        return im.size


def _long_side(images: Path) -> int:
    first = next(iter(sorted(images.glob("*"))), None)
    if first is None:
        return 0
    with Image.open(first) as im:
        return max(im.size)


def _face_count(ply: Path) -> int:
    with ply.open("rb") as f:
        for raw in f:
            line = raw.decode("ascii", "replace").strip()
            if line.startswith("element face"):
                return int(line.split()[2])
            if line == "end_header":
                break
    return 0


@dataclass(frozen=True)
class MvsResult:
    textured_obj: Path
    mesh_ply: Path          # untextured final mesh, used to level and scale the scan
    scene_mvs: Path
    seam_leveling: bool
    sub_timings: dict[str, float] = field(default_factory=dict)


def black_share(texture: Path) -> float:
    """Share of near-black pixels among texels that belong to real patches."""
    with Image.open(texture) as im:
        im.thumbnail((1024, 1024))
        a = np.asarray(im.convert("RGB"), dtype=np.int16)
    empty = (np.abs(a - np.array(EMPTY_RGB)) < 12).all(axis=2)
    used = ~empty
    if not used.any():
        return 0.0
    return float((a.sum(axis=2) < 25)[used].mean())


def _textures(obj: Path) -> list[Path]:
    mtl = obj.with_suffix(".mtl")
    if not mtl.exists():
        return []
    return [obj.parent / ln.split(maxsplit=1)[1]
            for ln in mtl.read_text(encoding="utf-8").splitlines() if ln.startswith("map_Kd ")]


def _gpu_densify(mvs: Path, s: MvsSettings, views: int, runner: Runner, progress,
                 sub_timings: dict[str, float] | None = None,
                 cached_fused_ply: Path | None = None) -> bool:
    """Runs dense stereo depth-map estimation on the CUDA GPU via COLMAP PatchMatch + fusion,
    feeding the fused dense point cloud into OpenMVS (replacing CPU-only DensifyPointCloud)."""
    gpu = cuda_gpu()
    if gpu is None or not sfm.cuda_available():
        return False

    n_threads = runner_threads(runner)
    fused = mvs / "fused.ply"
    timings = sub_timings if sub_timings is not None else {}

    if cached_fused_ply is not None and cached_fused_ply.is_file() and cached_fused_ply.stat().st_size > 512:
        shutil.copy2(cached_fused_ply, fused)
        vis_src = Path(f"{cached_fused_ply}.vis")
        if vis_src.is_file():
            shutil.copy2(vis_src, mvs / "fused.ply.vis")
        runner.log("Dense stereo: reusing cached fused point cloud for matching dense parameters.")
        progress(0.50)
    else:
        cfg = mvs / "stereo" / "patch-match.cfg"
        src_views = max(4, min(12, int(s.pm_src_views)))
        if cfg.exists():
            # COLMAP's default __auto__, 20 checks 20 source views per reference image (30+ min on laptops);
            # 6-8 nearest views keep full overlap while running ~2.5-3x faster on GPU.
            cfg.write_text(cfg.read_text(encoding="utf-8").replace("__auto__, 20", f"__auto__, {src_views}"), encoding="utf-8")

        iters = s.pm_iterations if s.pm_iterations is not None else (5 if s.refine else 4)
        samples = s.pm_samples if s.pm_samples is not None else (15 if s.refine else 12)
        geom = 1 if s.pm_geom_consistency else 0
        fusion_input = "geometric" if geom else "photometric"
        passes = 2 if geom else 1

        runner.log(
            f"Dense stereo: running on {gpu[1]} CUDA ({s.dense_px}px, {iters} iters, "
            f"{samples} samples, {src_views} src views, cache {s.pm_cache_gb}GB, {n_threads} threads)."
        )
        pm_views = [0]

        def on_pm_line(line: str) -> None:
            if "Processing view " in line:
                pm_views[0] += 1
                progress(0.05 + 0.45 * min(1.0, pm_views[0] / max(1, views * passes)))

        fused.unlink(missing_ok=True)
        fused.with_suffix(".ply.vis").unlink(missing_ok=True)
        try:
            t_pm = time.perf_counter()
            runner.run(
                COLMAP,
                [
                    "patch_match_stereo", "--workspace_path", mvs, "--workspace_format", "COLMAP",
                    "--PatchMatchStereo.gpu_index", 0, "--PatchMatchStereo.max_image_size", s.dense_px,
                    "--PatchMatchStereo.geom_consistency", geom,
                    "--PatchMatchStereo.window_radius", 4, "--PatchMatchStereo.window_step", 2,
                    "--PatchMatchStereo.num_iterations", iters, "--PatchMatchStereo.num_samples", samples,
                    "--PatchMatchStereo.filter_min_num_consistent", 2,
                    "--PatchMatchStereo.cache_size", s.pm_cache_gb,
                    "--PatchMatchStereo.num_threads", n_threads,
                ],
                on_line=on_pm_line,
            )
            timings["patch_match_s"] = round(time.perf_counter() - t_pm, 2)
            progress(0.50)
            t_fuse = time.perf_counter()
            runner.run(
                COLMAP,
                [
                    "stereo_fusion", "--workspace_path", mvs, "--workspace_format", "COLMAP",
                    "--input_type", fusion_input, "--output_path", fused,
                    "--StereoFusion.min_num_pixels", 3, "--StereoFusion.max_depth_error", 0.02,
                    "--StereoFusion.cache_size", s.pm_cache_gb,
                    "--StereoFusion.num_threads", n_threads,
                ],
            )
            timings["fusion_s"] = round(time.perf_counter() - t_fuse, 2)
        except ToolError as exc:
            runner.log(f"GPU dense stereo failed ({str(exc).splitlines()[0]}); falling back to OpenMVS densification.")
            return False

    try:
        if not fused.exists() or fused.stat().st_size <= 512:
            runner.log("GPU stereo fusion produced too few points; falling back to OpenMVS densification.")
            return False
        t_if = time.perf_counter()
        runner.run(
            openmvs("InterfaceCOLMAP"),
            ["-i", mvs, "-p", fused, "-o", "scene_dense.mvs", "--image-folder", mvs / "images",
             "-w", mvs, "--max-threads", n_threads],
            cwd=mvs,
        )
        timings["interface_s"] = round(time.perf_counter() - t_if, 2)
        progress(0.55)
        return (mvs / "scene_dense.mvs").exists()
    except ToolError as exc:
        runner.log(f"InterfaceCOLMAP with GPU dense cloud failed ({str(exc).splitlines()[0]}); falling back to OpenMVS densification.")
        return False


def run(dense: Path, out: Path, s: MvsSettings, runner: Runner, progress,
        cached_fused_ply: Path | None = None) -> MvsResult:
    mvs = dense.resolve()
    n_threads = runner_threads(runner)
    cfg = ["-w", mvs, "--max-threads", n_threads]
    sub_timings: dict[str, float] = {}

    def step(key: str, tool: str, args: list, done: float, on_line=None) -> None:
        t0 = time.perf_counter()
        runner.run(openmvs(tool), [*args, *cfg], cwd=mvs, on_line=on_line)
        sub_timings[key] = round(time.perf_counter() - t0, 2)
        progress(done)

    views = max(1, len(list((mvs / "images").glob("*"))))
    depth_maps = [0]

    def densify_line(line: str) -> None:
        if "Depth-map for image" in line and "estimated" in line:
            depth_maps[0] += 1
            progress(0.05 + 0.45 * min(1.0, depth_maps[0] / (views * DEPTH_PASSES)))

    long_side = _long_side(mvs / "images")
    dense_level = resolution_level(long_side, s.dense_px)
    need = depth_disk_gb(views, *_image_size(mvs / "images"), dense_level) + DISK_RESERVE_GB
    free = shutil.disk_usage(mvs).free / 2**30
    if free < need:
        raise RuntimeError(f"Insufficient disk space: depth maps need ~{need:.0f} GB, "
                           f"only {free:.0f} GB free on {mvs.anchor}. Delete old scans in projects/ "
                           "or choose a lower quality setting.")

    if not _gpu_densify(mvs, s, views, runner, progress, sub_timings=sub_timings, cached_fused_ply=cached_fused_ply):
        step("interface_s", "InterfaceCOLMAP", ["-i", mvs, "-o", "scene.mvs", "--image-folder", mvs / "images"], 0.05)
        runner.log(f"Images are {long_side}px; computing CPU depth maps at {long_side >> dense_level}px ({n_threads} threads).")
        step("densify_cpu_s", "DensifyPointCloud", ["-i", "scene.mvs", "-o", "scene_dense.mvs",
                                   "--resolution-level", dense_level,
                                   "--tower-mode", 0,
                                   "--estimate-roi", 0, "--crop-to-roi", 0], 0.55, densify_line)
    step("reconstruct_s", "ReconstructMesh", ["-i", "scene_dense.mvs", "-o", "scene_mesh.ply", "--crop-to-roi", 0], 0.7)
    mesh = "scene_mesh.ply"
    if s.refine:
        faces = _face_count(mvs / mesh)
        keep = min(1.0, REFINE_MAX_FACES / faces) if faces else 1.0
        reduce_flag = 1 if s.refine_reduce_memory else 0
        step("refine_s", "RefineMesh", ["-i", "scene_dense.mvs", "-m", mesh, "-o", "scene_refined.ply",
                            "--resolution-level", resolution_level(long_side, s.refine_px),
                            "--reduce-memory", reduce_flag,
                            "--decimate", f"{keep:.4f}"], 0.85)
        mesh = "scene_refined.ply"

    t_cl = time.perf_counter()
    report = mesh_clean.clean(mvs / mesh, mvs / "scene_clean.ply")
    sub_timings["clean_s"] = round(time.perf_counter() - t_cl, 2)
    runner.log(f"Mesh cleaned: kept {report.pieces_kept} main component(s) out of {report.pieces_before}, "
               f"removed {report.faces_before - report.faces_after:,} floating triangles.")
    mesh = "scene_clean.ply"

    out.mkdir(parents=True, exist_ok=True)
    textured = out.resolve() / "model.obj"

    def texture(leveling: bool, done: float) -> None:
        for old in _textures(textured):
            old.unlink(missing_ok=True)
        step("texture_s", "TextureMesh", ["-i", "scene_dense.mvs", "-m", mesh, "-o", textured,
                             "--export-type", "obj", "--resolution-level", s.texture_level,
                             "--max-texture-size", s.max_texture, "--empty-color", EMPTY_COLOR_ARG,
                             "--global-seam-leveling", int(leveling), "--local-seam-leveling", int(leveling)],
             done)

    # Seam leveling blackened 23-46% of the texture on every real scan so far (5 of 5), and the
    # retry cost a full extra texturing pass (5.5 min on a room), so it is not attempted.
    texture(False, 1.0)
    leveling = False
    progress(1.0)
    if not textured.exists():
        raise RuntimeError("TextureMesh did not produce an output file; check the log.")
    return MvsResult(textured, mvs / mesh, mvs / "scene_dense.mvs", leveling, sub_timings=sub_timings)
