"""Structure-from-Motion with COLMAP: frames -> camera poses -> undistorted images for dense MVS."""
from __future__ import annotations

import os
import shutil
import sqlite3
import struct
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Callable

from PIL import Image

from . import retrieval
from .tools import COLMAP, WORKER_THREADS, Runner, ToolError, cuda_gpu, gpu_env, runner_threads

# Small sets (phone photo captures) are matched all-pairs: cheap, and nothing can be missed.
# Above this, all-pairs cost 473 s for 300 frames, so retrieval picks the pairs instead.
EXHAUSTIVE_MAX_FRAMES = 120
# Frame budgets cap captures at this many frames. 300 turned a detailed 6.6-minute walkthrough
# into one frame per 1.3 s; retrieval matching keeps 500 affordable.
MAX_FRAMES = 500
GLOBAL_MIN_SHARE = 0.5

# Cached across runs: None = untested, True = COLMAP CUDA works, False = use CPU fallback.
_CUDA_AVAILABLE: bool | None = None


def _is_cuda_failure(exc: ToolError) -> bool:
    msg = str(exc).lower()
    return "num_cuda_devices" in msg or "cuda gpu device" in msg or ("cuda" in msg and "check failed" in msg)


def _probe_colmap_cuda() -> bool:
    """Silently checks whether COLMAP can initialize CUDA so we avoid a noisy crash in the user log."""
    global _CUDA_AVAILABLE
    if _CUDA_AVAILABLE is not None:
        return _CUDA_AVAILABLE
    try:
        with tempfile.TemporaryDirectory(prefix="colmap-probe-") as tmp:
            tmp_path = Path(tmp)
            imgs = tmp_path / "imgs"
            imgs.mkdir()
            Image.new("RGB", (64, 64), (128, 128, 128)).save(imgs / "probe.jpg")
            res = subprocess.run(
                [str(COLMAP), "feature_extractor", "--database_path", str(tmp_path / "db.db"),
                 "--image_path", str(imgs), "--FeatureExtraction.use_gpu", "1",
                 "--FeatureExtraction.gpu_index", "0"],
                env=gpu_env(),
                capture_output=True, text=True, timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            _CUDA_AVAILABLE = res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        _CUDA_AVAILABLE = False
    return _CUDA_AVAILABLE


def cuda_available() -> bool:
    """True when COLMAP CUDA initializes cleanly on the NVIDIA GPU."""
    return _probe_colmap_cuda()


def _run_colmap_gpu(runner: Runner, build_args: Callable[[int], list],
                    on_retry: Callable[[], None] | None = None) -> int:
    """Runs a COLMAP command with GPU enabled, falling back to CPU if CUDA is unavailable."""
    global _CUDA_AVAILABLE
    if _CUDA_AVAILABLE is None:
        if not _probe_colmap_cuda():
            runner.log("COLMAP CUDA unavailable on current GPU driver; using CPU mode.")
    use_gpu = 0 if _CUDA_AVAILABLE is False else 1
    try:
        runner.run(COLMAP, build_args(use_gpu))
        if use_gpu == 1:
            _CUDA_AVAILABLE = True
        return use_gpu
    except ToolError as exc:
        if use_gpu == 1 and _is_cuda_failure(exc):
            _CUDA_AVAILABLE = False
            runner.log("COLMAP CUDA device unavailable on this GPU driver; falling back to CPU mode.")
            if on_retry:
                on_retry()
            runner.run(COLMAP, build_args(0))
            return 0
        raise


def registered_images(model_dir: Path) -> int:
    """images.bin starts with a uint64 count of registered images."""
    path = model_dir / "images.bin"
    if not path.exists():
        return 0
    with path.open("rb") as f:
        return struct.unpack("<Q", f.read(8))[0]


def largest_model(sparse_dir: Path) -> Path | None:
    models = [d for d in sparse_dir.iterdir() if d.is_dir()] if sparse_dir.exists() else []
    models = [m for m in models if registered_images(m) > 0]
    return max(models, key=registered_images, default=None)


def _reset(*paths: Path) -> None:
    for p in paths:
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()


def _needs_focal_calibration(db: Path) -> bool:
    """True when fewer than half of cameras carry a prior focal length (e.g. EXIF-less video frames)."""
    with closing(sqlite3.connect(db)) as con:
        total, with_prior = con.execute(
            "SELECT COUNT(*), COALESCE(SUM(CASE WHEN prior_focal_length != 0 THEN 1 ELSE 0 END), 0) FROM cameras"
        ).fetchone()
    return total > 0 and with_prior * 2 < total


def _calibrate_view_graph(db: Path, runner: Runner) -> Path | None:
    """Estimates focal length priors when missing, returning a pre-calibration DB backup if created."""
    if not _needs_focal_calibration(db):
        return None
    backup = db.with_name(f"{db.stem}.pre_vgc{db.suffix}")
    shutil.copy2(db, backup)
    runner.log("Calibrating camera focal length from image pairs...")
    try:
        runner.run(COLMAP, ["view_graph_calibrator", "--database_path", db])
    except ToolError as exc:
        runner.log(f"View graph calibration failed ({str(exc).splitlines()[0]}); continuing without focal prior.")
        shutil.copy2(backup, db)
    return backup


def _map(frames: Path, db: Path, sparse: Path, total: int, runner: Runner) -> Path | None:
    """Global mapper first (157 s vs 203 s and 269 vs 247 of 300 frames on a room walkthrough);
    the incremental mapper is the fallback when the global solve fails or leaves most frames out."""
    def retry_reset() -> None:
        _reset(sparse)
        sparse.mkdir(parents=True)

    backup = _calibrate_view_graph(db, runner)
    n_threads = runner_threads(runner)
    try:
        try:
            _run_colmap_gpu(
                runner,
                lambda gpu: [
                    "global_mapper", "--database_path", db, "--image_path", frames, "--output_path", sparse,
                    "--GlobalMapper.num_threads", n_threads,
                    "--GlobalMapper.gp_use_gpu", gpu, "--GlobalMapper.gp_gpu_index", 0,
                    "--GlobalMapper.ba_ceres_use_gpu", gpu, "--GlobalMapper.ba_gpu_index", 0,
                ],
                on_retry=retry_reset,
            )
            best = largest_model(sparse)
            if best is not None and registered_images(best) >= GLOBAL_MIN_SHARE * total:
                return best
            runner.log("Global mapper registered too few frames; switching to incremental mapper.")
        except ToolError as exc:
            runner.log(f"Global mapper failed ({str(exc).splitlines()[0]}); switching to incremental mapper.")

        if backup is not None and backup.exists():
            os.replace(backup, db)
        retry_reset()
        _run_colmap_gpu(
            runner,
            lambda gpu: [
                "mapper", "--database_path", db, "--image_path", frames, "--output_path", sparse,
                "--Mapper.num_threads", n_threads,
                "--Mapper.ba_use_gpu", gpu, "--Mapper.ba_gpu_index", 0,
            ],
            on_retry=retry_reset,
        )
        return largest_model(sparse)
    finally:
        if backup is not None:
            backup.unlink(missing_ok=True)


def run(frames: Path, work: Path, max_image_size: int, runner: Runner, progress) -> tuple[Path, int]:
    """Returns (undistorted COLMAP workspace, number of registered frames)."""
    db, sparse = work / "database.db", work / "sparse"
    aligned, dense = work / "sparse_aligned", work / "dense"
    _reset(db, sparse, aligned, dense)
    sparse.mkdir(parents=True)
    aligned.mkdir(parents=True)
    n_threads = runner_threads(runner)

    if (gpu_info := cuda_gpu()) is not None and _probe_colmap_cuda():
        runner.log(f"SfM: running on {gpu_info[1]} (CUDA device {gpu_info[0]}), {n_threads} CPU worker threads.")

    _run_colmap_gpu(
        runner,
        lambda gpu: [
            "feature_extractor", "--database_path", db, "--image_path", frames,
            "--ImageReader.single_camera", 1, "--ImageReader.camera_model", "OPENCV",
            "--FeatureExtraction.use_gpu", gpu, "--FeatureExtraction.gpu_index", 0,
            "--FeatureExtraction.num_threads", n_threads,
            *(["--SiftExtraction.max_num_features", 12288] if gpu else []),
        ],
        on_retry=lambda: db.unlink(missing_ok=True),
    )
    progress(0.2)
    total = len(list(frames.glob("*.jpg")))
    if total <= EXHAUSTIVE_MAX_FRAMES:
        _run_colmap_gpu(
            runner,
            lambda gpu: [
                "exhaustive_matcher", "--database_path", db,
                "--FeatureMatching.use_gpu", gpu, "--FeatureMatching.gpu_index", 0,
                "--FeatureMatching.num_threads", n_threads,
                *(["--FeatureMatching.guided_matching", 1] if gpu else []),
            ],
        )
    else:
        # Neighbours plus look-alike frames: 6.2k instead of 45k pairs, same registration (271 vs 269).
        pairs = work / "pairs.txt"
        runner.log(f"Selected {retrieval.write_pairs(db, pairs):,} image pairs (out of {total * (total - 1) // 2:,}).")
        _run_colmap_gpu(
            runner,
            lambda gpu: [
                "matches_importer", "--database_path", db, "--match_list_path", pairs,
                "--match_type", "pairs",
                "--FeatureMatching.use_gpu", gpu, "--FeatureMatching.gpu_index", 0,
                "--FeatureMatching.num_threads", n_threads,
                *(["--FeatureMatching.guided_matching", 1] if gpu else []),
            ],
        )
    progress(0.4)
    best = _map(frames, db, sparse, total, runner)
    progress(0.8)

    if best is None:
        raise RuntimeError("Could not solve camera poses. The video or photos may be too blurry, fast, or feature-poor. "
                           "Try moving slower with more overlap.")
    count = registered_images(best)
    if count < max(8, total // 4):
        raise RuntimeError(f"Only {count}/{total} frames were registered; cannot reconstruct the scene. "
                           "Try shooting slower with greater overlap between frames.")

    # Put gravity on a fixed axis so exports stand upright (phone footage is shot upright).
    runner.run(COLMAP, ["model_orientation_aligner", "--image_path", frames, "--input_path", best,
                        "--output_path", aligned, "--method", "IMAGE-ORIENTATION"])
    progress(0.9)
    runner.run(COLMAP, ["image_undistorter", "--image_path", frames, "--input_path", aligned,
                        "--output_path", dense, "--output_type", "COLMAP", "--num_threads", n_threads,
                        "--max_image_size", max_image_size])
    progress(1.0)
    return dense, count
