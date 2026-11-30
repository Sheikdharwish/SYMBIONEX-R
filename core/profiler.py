"""Read-only system hardware, GPU/CUDA compatibility, and reconstruction stage profiling."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from . import sfm, system, tools


def collect_system_profile(projects_root: Path | None = None) -> dict:
    """Returns GPU, driver, CUDA compatibility, memory, disk, and tool status without modifying system state."""
    gpu = tools.cuda_gpu()
    vram_total_mb = None
    vram_free_mb = None
    driver_version = None
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            out = subprocess.run(
                [smi, "--query-gpu=driver_version,memory.total,memory.free", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
            )
            if out.returncode == 0 and out.stdout.strip():
                parts = [p.strip() for p in out.stdout.strip().splitlines()[0].split(",")]
                if len(parts) == 3:
                    driver_version = parts[0]
                    vram_total_mb = int(float(parts[1]))
                    vram_free_mb = int(float(parts[2]))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    phys_gb, commit_gb = system.free_memory_gb()
    disk_free_gb = round(shutil.disk_usage(tools.ROOT).free / (2**30), 2)

    recent_runs = []
    p_root = projects_root or (tools.ROOT / "projects")
    if p_root.is_dir():
        for d in sorted(p_root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[:10]:
            info_f = d / "output" / "info.json"
            if info_f.is_file():
                try:
                    info = json.loads(info_f.read_text(encoding="utf-8"))
                    recent_runs.append({
                        "scene_id": d.name,
                        "quality": info.get("options", {}).get("quality"),
                        "frames": info.get("frames"),
                        "registered": info.get("registered"),
                        "triangles": info.get("triangles"),
                        "minutes": info.get("minutes"),
                        "timings_s": info.get("timings_s"),
                    })
                except (OSError, json.JSONDecodeError):
                    pass

    return {
        "cpu_cores": os.cpu_count() or 1,
        "worker_threads": tools.WORKER_THREADS,
        "gpu": {
            "detected": gpu is not None,
            "index": gpu[0] if gpu else None,
            "name": gpu[1] if gpu else None,
            "driver_version": driver_version,
            "vram_total_mb": vram_total_mb,
            "vram_free_mb": vram_free_mb,
            "colmap_cuda_available": sfm.cuda_available(),
            "cpu_fallback_ready": True,
        },
        "memory": {
            "free_ram_gb": round(phys_gb, 2),
            "free_commit_gb": round(commit_gb, 2),
            "page_file_growth_gb": round(system.page_file_growth_gb(), 2),
        },
        "disk_free_gb": disk_free_gb,
        "missing_tools": tools.missing_tools(),
        "recent_reconstructions": recent_runs,
    }
