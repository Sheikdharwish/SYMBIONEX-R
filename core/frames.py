"""Video -> sharp still frames. Extracts densely with ffmpeg, then keeps the sharpest frame per window."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from .tools import WORKER_THREADS, Runner, ToolError, cuda_gpu, ffmpeg, runner_threads

EXTRACT_FPS = 6          # candidate density; the best of each window survives
MAX_LONG_SIDE = 1920     # frames larger than this add runtime but little detail
SHARPNESS_PREVIEW = 480  # sharpness is measured on a downscaled copy for speed
MOTION_THUMB = 160       # lightweight grayscale thumbnail size for parallax/duplicate detection
MIN_SHORT_SIDE = 1080    # below this, messenger-compressed footage loses most matchable detail
STATIC_DELTA_THRESH = 0.015
TURN_DELTA_THRESH = 0.075


def _score_and_thumb(img: Image.Image) -> tuple[float, np.ndarray]:
    """Computes Laplacian variance sharpness and a smoothed 160px thumbnail in one grayscale conversion."""
    gray = img.convert("L")
    sharp_copy = gray.copy()
    sharp_copy.thumbnail((SHARPNESS_PREVIEW, SHARPNESS_PREVIEW))
    a = np.asarray(sharp_copy, dtype=np.float32)
    lap = a[1:-1, :-2] + a[1:-1, 2:] + a[:-2, 1:-1] + a[2:, 1:-1] - 4 * a[1:-1, 1:-1]

    thumb = gray
    thumb.thumbnail((MOTION_THUMB, MOTION_THUMB))
    t = np.asarray(thumb, dtype=np.float32) * (1.0 / 255.0)
    # 3x3 box smooth to ignore sensor compression shimmer
    if t.shape[0] >= 4 and t.shape[1] >= 4:
        t = (t[:-2, :-2] + t[:-2, 1:-1] + t[:-2, 2:] +
             t[1:-1, :-2] + t[1:-1, 1:-1] + t[1:-1, 2:] +
             t[2:, :-2] + t[2:, 1:-1] + t[2:, 2:]) * (1.0 / 9.0)
    return float(lap.var()), t


def sharpness(img: Image.Image) -> float:
    """Variance of the Laplacian: higher means crisper edges, low means motion blur."""
    score, _ = _score_and_thumb(img)
    return score


@dataclass(frozen=True)
class FrameBudget:
    """How many stills to keep: proportional to video length, clamped to a range."""
    per_second: float
    minimum: int
    maximum: int


def frames_for_duration(seconds: float, budget: FrameBudget) -> int:
    # A fixed count starved long walkthroughs: 120 frames over 57 s left 0.5 s gaps and
    # COLMAP split the desk scan into three pieces (67/120 registered).
    return int(min(budget.maximum, max(budget.minimum, round(seconds * budget.per_second))))


def pick_sharpest(scores: list[float], target: int) -> list[int]:
    """Split the sequence into `target` equal windows and return the sharpest index of each."""
    n = len(scores)
    if n == 0 or target <= 0:
        return []
    if target >= n:
        return list(range(n))
    window = n / target
    picked = []
    for w in range(target):
        start, end = int(round(w * window)), int(round((w + 1) * window))
        picked.append(max(range(start, max(end, start + 1)), key=lambda i: scores[i]))
    return picked


def video_size(video: Path) -> tuple[int, int] | None:
    """(width, height) of the first video stream, or None if ffprobe cannot read it."""
    probe = ffmpeg().with_name("ffprobe" + ffmpeg().suffix)
    try:
        out = subprocess.run([str(probe), "-v", "error", "-select_streams", "v:0",
                              "-show_entries", "stream=width,height", "-of", "csv=p=0", str(video)],
                             capture_output=True, text=True, timeout=30,
                             creationflags=subprocess.CREATE_NO_WINDOW).stdout
        w, h = (int(x) for x in out.strip().split(",")[:2])
        return w, h
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def low_resolution_warning(size: tuple[int, int] | None) -> str | None:
    if size is None or min(size) >= MIN_SHORT_SIDE:
        return None
    return (f"Video resolution is only {size[0]}×{size[1]} px. Messaging apps compress video "
            "and lose most matchable detail. Transfer the original file via cable or cloud storage instead.")


def _timecode(match: re.Match) -> float:
    return int(match[1]) * 3600 + int(match[2]) * 60 + float(match[3])


def select_intelligent_keyframes(
    scores: list[float],
    thumbs: list[np.ndarray],
    target: int,
    fps: float = EXTRACT_FPS,
    candidates: list[Path] | None = None,
) -> tuple[list[int], dict]:
    """Motion-, parallax-, sharpness-, and transition-aware keyframe selection.

    Drops stationary duplicates and severe motion blur while preserving corners, doorway turns,
    and guaranteed overlap intervals for reliable SfM triangulation.
    """
    n = len(scores)
    if n == 0 or target <= 0:
        return [], {"total_candidates": n, "selected_count": 0, "selected": [], "rejected": []}

    if n <= 3:
        sel = list(range(n))
        return sel, {
            "total_candidates": n,
            "selected_count": len(sel),
            "selected": [candidates[i].name if candidates else str(i) for i in sel],
            "rejected": [],
        }

    adj_delta = [0.0] * n
    for i in range(1, n):
        a, b = thumbs[i - 1], thumbs[i]
        if a.shape == b.shape and a.size > 0:
            adj_delta[i] = float(np.mean(np.abs(a - b)))
        else:
            adj_delta[i] = 0.05

    med_sharp = float(np.median(scores))
    blur_floor = med_sharp * 0.30
    static_thresh = STATIC_DELTA_THRESH
    turn_thresh = TURN_DELTA_THRESH

    init_end = min(n, max(1, int(round(fps * 0.5))))
    first_idx = max(range(init_end), key=lambda k: scores[k])
    selected = [first_idx]
    reasons: dict[int, str] = {}

    last_idx = first_idx
    last_thumb = thumbs[first_idx]
    for i in range(first_idx + 1, n):
        dt = (i - last_idx) / max(1.0, fps)
        a, b = thumbs[i], last_thumb
        step_delta = float(np.mean(np.abs(a - b))) if a.shape == b.shape and a.size > 0 else 0.05

        is_turn = adj_delta[i] >= turn_thresh or step_delta >= 0.095
        is_moving_enough = step_delta >= 0.036 and dt >= 0.30
        is_max_gap = dt >= 0.90 and step_delta >= static_thresh
        is_heartbeat = dt >= 2.20

        if (is_turn and dt >= 0.22) or is_moving_enough or is_max_gap or is_heartbeat:
            w_lo = max(last_idx + 1, i - 1)
            w_hi = min(n, i + 2)
            best_i = max(range(w_lo, w_hi), key=lambda k: scores[k])
            if best_i > last_idx:
                if scores[best_i] < blur_floor and w_hi - w_lo == 1 and step_delta < turn_thresh:
                    reasons[best_i] = "motion_blur"
                else:
                    selected.append(best_i)
                    last_idx = best_i
                    last_thumb = thumbs[best_i]

    if selected[-1] < n - 1:
        tail_delta = float(np.mean(np.abs(thumbs[-1] - thumbs[selected[-1]]))) if thumbs[-1].shape == thumbs[selected[-1]].shape else 0.05
        if tail_delta >= static_thresh and (n - 1 - selected[-1]) >= max(2, int(round(fps * 0.35))):
            tail_lo = max(selected[-1] + 1, n - max(2, int(round(fps * 0.4))))
            selected.append(max(range(tail_lo, n), key=lambda k: scores[k]))

    min_floor = min(n, max(int(round(target * 0.62)), min(n, 16)))
    while len(selected) < min_floor:
        best_score = 0.0
        best_pair = None
        for idx_pos in range(len(selected) - 1):
            a_i, b_i = selected[idx_pos], selected[idx_pos + 1]
            if b_i - a_i <= 1:
                continue
            gap_motion = sum(adj_delta[a_i + 1 : b_i + 1])
            # Only backfill intervals containing real visual motion/parallax, never stationary pauses
            if gap_motion < static_thresh and len(selected) >= min(n, 8):
                continue
            cand_score = (b_i - a_i) * max(gap_motion, 1e-4)
            if cand_score > best_score:
                best_score = cand_score
                best_pair = (a_i, b_i)
        if best_pair is None:
            break
        lo, hi = best_pair[0] + 1, best_pair[1]
        mid_i = max(range(lo, hi), key=lambda k: scores[k])
        selected.append(mid_i)
        selected.sort()

    if len(selected) > int(target * 1.15) and target >= 12:
        protected = {selected[0], selected[-1]}
        for pos in range(1, len(selected) - 1):
            idx = selected[pos]
            if adj_delta[idx] >= turn_thresh:
                protected.add(idx)
        while len(selected) > target:
            drop_pos = None
            lowest_val = float("inf")
            for pos in range(1, len(selected) - 1):
                idx = selected[pos]
                if idx in protected:
                    continue
                prev_i = selected[pos - 1]
                d = float(np.mean(np.abs(thumbs[idx] - thumbs[prev_i]))) if thumbs[idx].shape == thumbs[prev_i].shape else 0.05
                val = d * (1.0 + 0.1 * (idx - prev_i))
                if val < lowest_val:
                    lowest_val = val
                    drop_pos = pos
            if drop_pos is None:
                break
            dropped = selected.pop(drop_pos)
            reasons[dropped] = "above_target_density"

    sel_set = set(selected)
    rejected = []
    for i in range(n):
        if i in sel_set:
            continue
        r = reasons.get(i)
        if r is None:
            if scores[i] < blur_floor:
                r = "motion_blur"
            elif adj_delta[i] < static_thresh:
                r = "stationary_duplicate"
            else:
                r = "low_parallax_redundant"
        rejected.append({
            "index": i,
            "frame": candidates[i].name if candidates else f"c_{i + 1:05d}.jpg",
            "reason": r,
            "sharpness": round(scores[i], 2),
            "motion_delta": round(adj_delta[i], 4),
        })

    report = {
        "total_candidates": n,
        "selected_count": len(selected),
        "rejected_count": len(rejected),
        "median_sharpness": round(med_sharp, 2),
        "selected": [
            {
                "index": i,
                "frame": candidates[i].name if candidates else f"c_{i + 1:05d}.jpg",
                "sharpness": round(scores[i], 2),
                "motion_delta": round(adj_delta[i], 4),
            }
            for i in selected
        ],
        "rejected": rejected,
    }
    return selected, report


def _extract_candidates(video: Path, cand_dir: Path, runner: Runner, progress) -> list[Path]:
    cand_dir.mkdir(parents=True, exist_ok=True)
    for old in cand_dir.glob("*.jpg"):
        old.unlink()

    side = MAX_LONG_SIDE
    scale = f"scale='if(gt(iw,ih),min({side},iw),-2)':'if(gt(iw,ih),-2,min({side},ih))'"
    duration = [0.0]

    def on_line(line: str) -> None:
        if m := re.search(r"Duration: (\d+):(\d+):([\d.]+)", line):
            duration[0] = _timecode(m)
        if (m := re.search(r"time=(\d+):(\d+):([\d.]+)", line)) and duration[0] > 0:
            progress(min(_timecode(m) / duration[0], 1.0) * 0.7)

    n_threads = runner_threads(runner)
    ff_exe = ffmpeg()
    base_args = ["-vf", f"fps={EXTRACT_FPS},{scale}", "-q:v", "2", cand_dir / "c_%05d.jpg"]
    if cuda_gpu() is not None:
        try:
            runner.run(ff_exe, ["-hide_banner", "-y", "-hwaccel", "cuda", "-threads", n_threads, "-i", video, *base_args],
                       on_line=on_line)
        except ToolError:
            for old in cand_dir.glob("*.jpg"):
                old.unlink()
            runner.log("NVDEC hardware decode failed for this stream; falling back to software decode.")
            runner.run(ff_exe, ["-hide_banner", "-y", "-threads", n_threads, "-i", video, *base_args],
                       on_line=on_line)
    else:
        runner.run(ff_exe, ["-hide_banner", "-y", "-threads", n_threads, "-i", video, *base_args],
                   on_line=on_line)

    candidates = sorted(cand_dir.glob("c_*.jpg"))
    if len(candidates) < 3:
        raise ValueError("Not enough frames could be extracted from the video. It may be too short or corrupted.")
    return candidates


def extract_with_report(
    video: Path,
    out_dir: Path,
    budget: FrameBudget,
    runner: Runner,
    progress,
    intelligent: bool = True,
    keep_pool: bool = True,
) -> dict:
    """Extracts candidate frames, runs uniform or motion-aware keyframe selection, and records report."""
    cand_dir = out_dir.parent / "candidates_pool"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink()

    candidates = _extract_candidates(video, cand_dir, runner, progress)
    scores: list[float] = []
    thumbs: list[np.ndarray] = []
    for i, path in enumerate(candidates):
        runner.check()
        with Image.open(path) as im:
            sc, th = _score_and_thumb(im)
            scores.append(sc)
            thumbs.append(th)
        progress(0.7 + 0.25 * (i + 1) / len(candidates))

    target = frames_for_duration(len(candidates) / EXTRACT_FPS, budget)
    if intelligent:
        keep, report = select_intelligent_keyframes(scores, thumbs, target, fps=EXTRACT_FPS, candidates=candidates)
        report["mode"] = "intelligent_keyframes"
    else:
        keep = pick_sharpest(scores, target)
        report = {
            "mode": "uniform_window",
            "total_candidates": len(candidates),
            "selected_count": len(keep),
            "rejected_count": max(0, len(candidates) - len(keep)),
            "selected": [{"index": i, "frame": candidates[i].name, "sharpness": round(scores[i], 2)} for i in keep],
            "rejected": [],
        }

    for n, idx in enumerate(keep, start=1):
        shutil.copy2(candidates[idx], out_dir / f"frame_{n:05d}.jpg")

    (out_dir.parent / "keyframe_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if not keep_pool:
        shutil.rmtree(cand_dir, ignore_errors=True)
    progress(1.0)
    return {
        "kept": len(keep),
        "total_candidates": len(candidates),
        "selected_indices": keep,
        "target_uniform": target,
        "report": report,
        "pool_dir": cand_dir if keep_pool else None,
        "scores": scores,
    }


def recover_frames(pool_dir: Path, out_dir: Path, budget: FrameBudget, scores: list[float]) -> int:
    """Fallback recovery: restores uniform sharp window frames from pool_dir when sparse SfM is fragmented."""
    candidates = sorted(pool_dir.glob("c_*.jpg"))
    if not candidates or len(scores) != len(candidates):
        return len(list(out_dir.glob("*.jpg")))
    for old in out_dir.glob("*.jpg"):
        old.unlink()
    keep = pick_sharpest(scores, frames_for_duration(len(candidates) / EXTRACT_FPS, budget))
    for n, idx in enumerate(keep, start=1):
        shutil.copy2(candidates[idx], out_dir / f"frame_{n:05d}.jpg")
    return len(keep)


def extract(video: Path, out_dir: Path, budget: FrameBudget, runner: Runner, progress) -> int:
    """Writes the chosen frames to out_dir as frame_00001.jpg...; returns how many were kept."""
    res = extract_with_report(video, out_dir, budget, runner, progress, intelligent=False, keep_pool=False)
    return int(res["kept"])
