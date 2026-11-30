"""Content-aware intermediate stage caching (frames, SfM camera workspace, dense fused cloud).

Never mutates or reuses incompatible stale artifacts; tracks explicit cache hits vs fresh steps
so benchmarks and progressive rebuilds stay reproducible.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

CACHE_VERSION = 1
MAX_CACHE_ENTRIES = 6
MIN_CACHE_DISK_GB = 6.0


def input_fingerprint(source: Path) -> str:
    """Fast content-based fingerprint for a video file or photo folder.

    Excludes mtime so re-uploading or re-staging identical video bytes still hits cached stages.
    """
    h = hashlib.sha256()
    if source.is_file():
        st = source.stat()
        h.update(f"file:{st.st_size}".encode())
        # Hash head, middle, and tail slices (up to 6 MB total) so multi-GB videos fingerprint in <15ms
        chunk = 2 << 20
        with source.open("rb") as f:
            h.update(f.read(chunk))
            if st.st_size > chunk * 2:
                f.seek(max(0, st.st_size // 2 - chunk // 2))
                h.update(f.read(chunk))
            if st.st_size > chunk:
                f.seek(max(0, st.st_size - chunk))
                h.update(f.read(chunk))
        return h.hexdigest()[:24]

    if source.is_dir():
        files = sorted(p for p in source.iterdir() if p.is_file())
        for p in files:
            st = p.stat()
            h.update(f"{p.name}:{st.st_size}:{st.st_mtime_ns};".encode())
        return f"dir_{len(files)}_{h.hexdigest()[:20]}"

    raise FileNotFoundError(source)


def stage_key(input_fp: str, stage: str, params: dict) -> str:
    payload = json.dumps({"v": CACHE_VERSION, "in": input_fp, "stage": stage, "params": params}, sort_keys=True)
    return f"{input_fp[:12]}_{stage}_{hashlib.sha256(payload.encode()).hexdigest()[:16]}"


def cache_root(projects_root: Path) -> Path:
    return projects_root / "_cache"


def _touch(entry: Path) -> None:
    meta = entry / "_cache_meta.json"
    try:
        data = json.loads(meta.read_text(encoding="utf-8")) if meta.is_file() else {}
    except (OSError, json.JSONDecodeError):
        data = {}
    data["last_used"] = time.time()
    meta.write_text(json.dumps(data), encoding="utf-8")


def has_valid(root: Path, key: str, required_files: tuple[str, ...]) -> Path | None:
    entry = root / key
    marker = entry / "_complete.ok"
    if not marker.is_file():
        return None
    for rel in required_files:
        p = entry / rel
        if not p.exists() or (p.is_file() and p.stat().st_size == 0):
            return None
    _touch(entry)
    return entry


def copy_tree_fast(src: Path, dst: Path) -> None:
    """Copies files cleanly, using OS hardlinks on the same volume when possible (0 extra SSD writes)."""
    dst.mkdir(parents=True, exist_ok=True)
    same_drive = src.resolve().drive.lower() == dst.resolve().drive.lower()
    for root, dirs, files in os.walk(src):
        rel = Path(root).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for name in files:
            s = Path(root) / name
            d = dst / rel / name
            if d.exists():
                d.unlink()
            if same_drive:
                try:
                    os.link(s, d)
                    continue
                except OSError:
                    pass
            shutil.copy2(s, d)


def save_stage(root: Path, key: str, items: dict[str, Path], meta: dict | None = None) -> Path:
    """Atomically stores named files or directories under cache_root/key."""
    prune_cache(root)
    entry = root / key
    staging = root / f".tmp_{key}_{os.getpid()}"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    try:
        for rel_name, src in items.items():
            dst = staging / rel_name
            if src.is_dir():
                copy_tree_fast(src, dst)
            elif src.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                try:
                    if src.resolve().drive.lower() == dst.resolve().drive.lower():
                        os.link(src, dst)
                    else:
                        shutil.copy2(src, dst)
                except OSError:
                    shutil.copy2(src, dst)
        (staging / "_cache_meta.json").write_text(
            json.dumps({"last_used": time.time(), "meta": meta or {}}, indent=2),
            encoding="utf-8",
        )
        (staging / "_complete.ok").write_text("ok", encoding="utf-8")
        if entry.exists():
            shutil.rmtree(entry, ignore_errors=True)
        os.replace(staging, entry)
        return entry
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def prune_cache(root: Path, max_entries: int = MAX_CACHE_ENTRIES) -> None:
    if not root.is_dir():
        return
    try:
        free_gb = shutil.disk_usage(root).free / (2**30)
    except OSError:
        free_gb = 99.0

    entries = []
    for d in root.iterdir():
        if not d.is_dir() or d.name.startswith("."):
            continue
        meta_f = d / "_cache_meta.json"
        lu = d.stat().st_mtime
        if meta_f.is_file():
            try:
                lu = float(json.loads(meta_f.read_text(encoding="utf-8")).get("last_used", lu))
            except Exception:
                pass
        entries.append((lu, d))
    entries.sort(key=lambda x: x[0], reverse=True)

    keep_limit = 2 if free_gb < MIN_CACHE_DISK_GB else max_entries
    for _, old_dir in entries[keep_limit:]:
        shutil.rmtree(old_dir, ignore_errors=True)
