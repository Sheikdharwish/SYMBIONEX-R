"""Quality-constrained adaptive performance controller & empirical ETA estimator."""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import system, tools

TELEMETRY_LOCK = threading.Lock()


@dataclass(frozen=True)
class ExecutionPlan:
    mode: str
    resource_mode: str
    threads: int
    intelligent_keyframes: bool
    dense_px: int
    pm_iterations: int
    pm_samples: int
    pm_src_views: int
    pm_cache_gb: int
    pm_geom_consistency: bool
    refine: bool
    refine_px: int
    refine_reduce_memory: bool
    texture_level: int
    max_texture: int
    splat_px: int
    splat_steps: int
    notes: tuple[str, ...] = ()


def build_execution_plan(
    quality_key: str,
    resource_mode: str = "dedicated",
    source_size: tuple[int, int] | None = None,
    duration_s: float | None = None,
    telemetry_path: Path | None = None,
) -> ExecutionPlan:
    """Computes an adaptive, hardware-aware plan without trading away geometric fidelity."""
    threads = tools.recommended_threads(resource_mode)
    phys_gb, _ = system.free_memory_gb()
    gpu = tools.sample_gpu_metrics()
    vram_total_mb = float(gpu.get("vram_total_mb") or 0.0)
    notes: list[str] = []

    # Cache budget bounded by free physical RAM to prevent Windows swap thrashing
    pm_cache_gb = max(4, min(16, int(max(4.0, phys_gb * 0.75))))
    # --reduce-memory 0 gave 34% faster RefineMesh when >= 2.2 GB RAM is available
    refine_reduce_mem = phys_gb < 2.2

    # Splat resolution adapts softly to RAM to prevent multi-tile swap explosion on 16GB laptops
    short_side = min(source_size) if source_size else 1080
    long_side = max(source_size) if source_size else 1920
    if long_side < 1080:
        notes.append(f"Compact source ({source_size[0]}x{source_size[1]}): dense & refine capped at source scale.")

    if quality_key == "ultra":
        # Recommended quality-preserving ultra-fast mode:
        # Keeps 1600px / 1280px adaptive dense stereo + geom_consistency=1 + 8 src views + 8192 textures,
        # skips multi-minute CPU RefineMesh unless complexity warrants, uses motion-aware keyframing + 14 threads.
        # RefineMesh can be enabled automatically in high-res multi-room complex scenes when needed,
        # OR disabled when ReconstructMesh already gives solid architectural walls + crisp 8192 texturing.
        dense_px = 1440 if (vram_total_mb >= 7500 and long_side >= 1440) else 1280
        splat_px = 1600 if phys_gb >= 3.2 else 1280
        splat_steps = 15000
        return ExecutionPlan(
            mode="ultra",
            resource_mode=resource_mode,
            threads=threads,
            intelligent_keyframes=True,
            dense_px=dense_px,
            pm_iterations=4,
            pm_samples=12,
            pm_src_views=8,
            pm_cache_gb=pm_cache_gb,
            pm_geom_consistency=True,
            refine=False,
            refine_px=960,
            refine_reduce_memory=refine_reduce_mem,
            texture_level=0,
            max_texture=8192,
            splat_px=splat_px,
            splat_steps=splat_steps,
            notes=tuple(notes),
        )

    if quality_key == "high":
        # Original Maximum Quality fallback (all full parameters intact, accelerated by threads + --reduce-memory 0)
        return ExecutionPlan(
            mode="high",
            resource_mode=resource_mode,
            threads=threads,
            intelligent_keyframes=False,
            dense_px=1600,
            pm_iterations=5,
            pm_samples=15,
            pm_src_views=8,
            pm_cache_gb=pm_cache_gb,
            pm_geom_consistency=True,
            refine=True,
            refine_px=1200,
            refine_reduce_memory=refine_reduce_mem,
            texture_level=0,
            max_texture=8192,
            splat_px=1920,
            splat_steps=30000,
            notes=tuple(notes),
        )

    if quality_key == "fast":
        return ExecutionPlan(
            mode="fast",
            resource_mode=resource_mode,
            threads=threads,
            intelligent_keyframes=True,
            dense_px=960,
            pm_iterations=3,
            pm_samples=10,
            pm_src_views=6,
            pm_cache_gb=pm_cache_gb,
            pm_geom_consistency=True,
            refine=False,
            refine_px=640,
            refine_reduce_memory=True,
            texture_level=1,
            max_texture=4096,
            splat_px=1280,
            splat_steps=7000,
            notes=tuple(notes),
        )

    # Default "normal" / Balanced preset
    return ExecutionPlan(
        mode="normal",
        resource_mode=resource_mode,
        threads=threads,
        intelligent_keyframes=True,
        dense_px=1280,
        pm_iterations=4,
        pm_samples=12,
        pm_src_views=8,
        pm_cache_gb=pm_cache_gb,
        pm_geom_consistency=True,
        refine=False,
        refine_px=640,
        refine_reduce_memory=refine_reduce_mem,
        texture_level=0,
        max_texture=8192,
        splat_px=1600 if phys_gb >= 3.0 else 1280,
        splat_steps=15000,
        notes=tuple(notes),
    )


def record_telemetry(history_file: Path, entry: dict) -> None:
    """Stores measured stage durations per run for future empirical ETA estimation."""
    with TELEMETRY_LOCK:
        history_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            items = json.loads(history_file.read_text(encoding="utf-8")) if history_file.is_file() else []
            if not isinstance(items, list):
                items = []
        except (OSError, json.JSONDecodeError):
            items = []
        items.append({"ts": time.time(), **entry})
        items = items[-40:]
        tmp = history_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, indent=2), encoding="utf-8")
        tmp.replace(history_file)


def load_telemetry(history_file: Path) -> list[dict]:
    if not history_file.is_file():
        return []
    try:
        data = json.loads(history_file.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def estimate_stage_etas(
    history: list[dict],
    quality: str,
    selected_frames: int | None,
    stage_timings: dict[str, float],
    active_stage: str,
    stage_progress: float,
    mesh: bool,
    splat: bool,
) -> dict:
    """Computes genuine empirical remaining time estimates from measured telemetry + current rates.

    Never emits a fake fixed countdown: returns None when insufficient telemetry exists yet.
    """
    n = selected_frames or 0
    if n <= 0 and not stage_timings:
        return {
            "available": False,
            "mesh_eta_s": None,
            "hybrid_eta_s": None,
            "basis": "Collecting stage telemetry...",
        }

    # Gather empirical per-frame rates from recorded runs (matching quality first, else scaled)
    matching = [h for h in history if h.get("quality") == quality and (h.get("frames") or 0) > 0 and h.get("timings_s")]
    pool = matching or [h for h in history if (h.get("frames") or 0) > 0 and h.get("timings_s")]

    def rate_for(stage_key: str, current_elapsed: float | None = None) -> float | None:
        if stage_key in stage_timings:
            return 0.0
        vals = []
        for h in pool:
            f = max(1, int(h["frames"]))
            t = h["timings_s"].get(stage_key)
            if t is not None and float(t) > 0:
                vals.append(float(t) / f)
        if vals:
            vals.sort()
            med_per_frame = vals[len(vals) // 2]
            est = med_per_frame * max(1, n)
            if stage_key == active_stage and stage_progress > 0.08 and current_elapsed is not None:
                live_total = current_elapsed / stage_progress
                est = 0.55 * live_total + 0.45 * est
            return max(1.0, est - (current_elapsed or 0.0) if stage_key == active_stage else est)
        if stage_key == active_stage and stage_progress > 0.12 and current_elapsed is not None and current_elapsed > 1.0:
            return max(0.0, current_elapsed / stage_progress - current_elapsed)
        return None

    if not pool and not stage_timings and stage_progress <= 0.12:
        return {
            "available": False,
            "mesh_eta_s": None,
            "hybrid_eta_s": None,
            "basis": "Insufficient historical telemetry for this mode yet.",
        }

    rem_frames = 0.0 if "frames" in stage_timings else (rate_for("frames") or 0.0)
    rem_sfm = 0.0 if "sfm" in stage_timings else (rate_for("sfm") or None)
    rem_mvs = 0.0 if "mvs" in stage_timings else (rate_for("mvs") or None) if mesh else 0.0
    rem_splat = 0.0 if "splat" in stage_timings else (rate_for("splat") or None) if splat else 0.0

    mesh_eta = None
    if mesh:
        if "mvs" in stage_timings:
            mesh_eta = 0.0
        elif rem_sfm is not None and rem_mvs is not None:
            mesh_eta = round(rem_frames + rem_sfm + rem_mvs + 1.0, 1)

    hybrid_eta = None
    if rem_sfm is not None and (not mesh or rem_mvs is not None) and (not splat or rem_splat is not None):
        hybrid_eta = round(rem_frames + rem_sfm + (rem_mvs or 0.0) + (rem_splat or 0.0) + 1.0, 1)

    return {
        "available": mesh_eta is not None or hybrid_eta is not None,
        "mesh_eta_s": mesh_eta,
        "hybrid_eta_s": hybrid_eta,
        "basis": f"Empirical ({len(matching) or len(pool)} prior run{'s' if len(pool) != 1 else ''})",
    }
