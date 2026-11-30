"""Locates the bundled COLMAP/OpenMVS/ffmpeg binaries and runs them with live log streaming."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as _wt
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Callable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
COLMAP = TOOLS / "colmap" / "bin" / "colmap.exe"
OPENMVS_DIR = TOOLS / "openmvs" / "vc17" / "x64" / "Release"
BRUSH = TOOLS / "brush" / "brush_app.exe"

# Responsive default leaves half the logical cores idle; dedicated mode uses up to N-2 cores.
WORKER_THREADS = max(2, (os.cpu_count() or 4) // 2)
_TOOL_PRIORITY = subprocess.BELOW_NORMAL_PRIORITY_CLASS
_UNSET = object()
_CUDA_GPU_CACHE: tuple[int, str] | None | object = _UNSET
_CPU_TIMES_PREV: tuple[int, int, int] | None = None

LogFn = Callable[[str], None]


def recommended_threads(resource_mode: str = "dedicated") -> int:
    """Chooses CPU thread allocation empirically validated on multi-core Windows laptops."""
    logical = os.cpu_count() or 4
    if str(resource_mode).lower() == "responsive":
        return max(2, logical // 2)
    # Leave 2 threads free for Windows UI, NVMe I/O & GPU feeder work (14/16 peaked cleanly in benchmarks).
    return max(2, min(14, logical - 2)) if logical > 6 else logical


def priority_class(resource_mode: str = "dedicated") -> int:
    if str(resource_mode).lower() == "responsive":
        return subprocess.BELOW_NORMAL_PRIORITY_CLASS
    return getattr(subprocess, "NORMAL_PRIORITY_CLASS", 0x20)


def sample_cpu_percent() -> float | None:
    """Fast non-blocking Windows system CPU utilization sample via GetSystemTimes."""
    global _CPU_TIMES_PREV
    try:
        idle, kernel, user = _wt.FILETIME(), _wt.FILETIME(), _wt.FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        to_i = lambda ft: (ft.dwHighDateTime << 32) | ft.dwLowDateTime
        cur = (to_i(idle), to_i(kernel), to_i(user))
        prev = _CPU_TIMES_PREV
        _CPU_TIMES_PREV = cur
        if prev is None:
            return None
        d_idle = max(0, cur[0] - prev[0])
        d_tot = max(1, (cur[1] - prev[1]) + (cur[2] - prev[2]))
        return round(max(0.0, min(100.0, (1.0 - d_idle / d_tot) * 100.0)), 1)
    except Exception:
        return None


def sample_gpu_metrics() -> dict:
    """Fast single-shot NVIDIA GPU telemetry (utilization, VRAM, power, temp)."""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return {"detected": False}
    try:
        out = subprocess.run(
            [smi, "--query-gpu=name,utilization.gpu,utilization.memory,memory.used,memory.total,power.draw,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if out.returncode == 0 and out.stdout.strip():
            parts = [p.strip() for p in out.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 7:
                f = lambda s: float(s) if s not in ("[N/A]", "N/A", "") else None
                return {
                    "detected": True,
                    "name": parts[0],
                    "gpu_util_pct": f(parts[1]),
                    "mem_util_pct": f(parts[2]),
                    "vram_used_mb": f(parts[3]),
                    "vram_total_mb": f(parts[4]),
                    "power_w": f(parts[5]),
                    "temp_c": f(parts[6]),
                }
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {"detected": False}


def cuda_gpu() -> tuple[int, str] | None:
    """Returns (device_index, device_name) for the preferred NVIDIA CUDA GPU via nvidia-smi, or None."""
    global _CUDA_GPU_CACHE
    if _CUDA_GPU_CACHE is not _UNSET:
        return _CUDA_GPU_CACHE  # type: ignore[return-value]
    found: tuple[int, str] | None = None
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            out = subprocess.run(
                [smi, "--query-gpu=index,name", "--format=csv,noheader"],
                capture_output=True, text=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if out.returncode == 0:
                gpus = []
                for line in out.stdout.splitlines():
                    idx_s, sep, name = line.partition(",")
                    if sep and idx_s.strip().isdigit():
                        gpus.append((int(idx_s.strip()), name.strip()))
                if gpus:
                    found = next((g for g in gpus if "rtx" in g[1].lower() or "nvidia" in g[1].lower()), gpus[0])
        except (OSError, subprocess.SubprocessError):
            pass
    _CUDA_GPU_CACHE = found
    return found


def gpu_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Environment dict pinning CUDA and WebGPU/Vulkan tools to the NVIDIA RTX GPU."""
    env = dict(os.environ if base is None else base)
    gpu = cuda_gpu()
    if gpu is not None:
        idx, name = gpu
        env["CUDA_VISIBLE_DEVICES"] = str(idx)
        env["WGPU_ADAPTER_NAME"] = "NVIDIA" if "nvidia" in name.lower() else name
        env["WGPU_POWER_PREF"] = "high"
        env["WGPU_BACKEND"] = "vulkan"
    return env


class Cancelled(Exception):
    """Raised when the user stops the pipeline."""


class ToolError(RuntimeError):
    """Raised when an external tool exits with a non-zero code."""


def openmvs(name: str) -> Path:
    return OPENMVS_DIR / f"{name}.exe"


def ffmpeg() -> Path:
    local = TOOLS / "ffmpeg" / "ffmpeg.exe"
    if local.exists():
        return local
    found = shutil.which("ffmpeg")
    if not found:
        raise ToolError("ffmpeg was not found. Install ffmpeg or place it at tools/ffmpeg/ffmpeg.exe.")
    return Path(found)


def missing_tools() -> list[str]:
    required = [COLMAP] + [openmvs(n) for n in
                           ("InterfaceCOLMAP", "DensifyPointCloud", "ReconstructMesh", "RefineMesh", "TextureMesh")]
    required.append(BRUSH)
    missing = [str(p.relative_to(ROOT)) for p in required if not p.exists()]
    try:
        ffmpeg()
    except ToolError:
        missing.append("ffmpeg")
    return missing


def runner_threads(runner: object, fallback: int = WORKER_THREADS) -> int:
    t = getattr(runner, "threads", None)
    return int(t) if isinstance(t, int) and t > 0 else fallback


class Runner:
    """Runs one external process at a time; cancel() kills the active one."""

    def __init__(self, log: LogFn, resource_mode: str = "dedicated", threads: int | None = None):
        self._log = log
        self.resource_mode = resource_mode if str(resource_mode).lower() in ("dedicated", "responsive") else "dedicated"
        self.threads = int(threads) if threads and threads > 0 else recommended_threads(self.resource_mode)
        self._proc: subprocess.Popen | None = None
        self._cancelled = threading.Event()
        self.active_tool: str | None = None
        self.active_pid: int | None = None

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def cancel(self) -> None:
        self._cancelled.set()
        proc = self._proc
        if proc and proc.poll() is None:
            proc.kill()

    def check(self) -> None:
        if self.cancelled:
            raise Cancelled()

    def log(self, message: str) -> None:
        self._log(message)

    def run(self, exe: Path, args: Sequence[str], cwd: Path | None = None,
            on_line: LogFn | None = None) -> None:
        self.check()
        self._log(f"$ {exe.name} {' '.join(map(str, args))}")
        tail: list[str] = []
        emit_lock = threading.Lock()

        def emit(line: str) -> None:
            with emit_lock:   # stdout reader and log tailer both call this
                tail.append(line)
                del tail[:-30]
                self._log(line)
                if on_line:
                    on_line(line)

        # OpenMVS writes its progress to <Tool>-<stamp>.log in the working folder, not to stdout.
        log_dir = cwd if exe.parent == OPENMVS_DIR and cwd else None
        before = set(log_dir.glob(f"{exe.stem}-*.log")) if log_dir else set()
        done = threading.Event()
        tailer = threading.Thread(target=_tail_new_log, args=(log_dir, exe.stem, before, done, emit),
                                  daemon=True) if log_dir else None

        self.active_tool = exe.stem
        self._proc = subprocess.Popen(
            [str(exe), *map(str, args)], cwd=cwd, env=gpu_env(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW | priority_class(self.resource_mode),
        )
        self.active_pid = self._proc.pid
        if self.cancelled:   # cancel() may have run before _proc was set
            self._proc.kill()
        if tailer:
            tailer.start()
        assert self._proc.stdout is not None
        for raw in self._proc.stdout:
            if raw.strip():
                emit(raw.rstrip())
        code = self._proc.wait()
        self._proc = None
        self.active_pid = None
        self.active_tool = None
        done.set()
        if tailer:
            tailer.join(timeout=5)
        self.check()
        if code != 0:
            raise ToolError(_describe_failure(exe.name, code, tail) + "\n\n" + "\n".join(tail[-8:]))


# Windows NTSTATUS codes seen as process exit codes when a tool crashes rather than failing cleanly.
_CRASH_CODES = {0xC0000005: "memory access violation", 0xC00000FD: "stack overflow", 0xC0000409: "process abort / stack buffer overrun"}


def _describe_failure(name: str, code: int, tail: Sequence[str] = ()) -> str:
    unsigned = code & 0xFFFFFFFF
    tail_text = "\n".join(tail).lower()
    if "num_cuda_devices" in tail_text or ("cuda" in tail_text and "check failed" in tail_text):
        return f"{name} could not initialize a CUDA GPU device (code 0x{unsigned:08X})."
    if unsigned in _CRASH_CODES:
        return (f"{name} crashed ({_CRASH_CODES[unsigned]}, 0x{unsigned:08X}). "
                "If this happened during matching or mapping, try slower capture with more overlap or High quality.")
    return f"{name} exited with error (code {code})."


def _tail_new_log(folder: Path, stem: str, before: set[Path], done: threading.Event, emit: LogFn) -> None:
    """Streams lines from the log file the tool creates, then deletes it once the tool exits."""
    path = None
    while path is None and not done.is_set():
        fresh = set(folder.glob(f"{stem}-*.log")) - before
        path = max(fresh, key=lambda p: p.stat().st_mtime) if fresh else None
        if path is None:
            done.wait(0.3)
    if path is None:
        return
    with path.open("r", encoding="utf-8", errors="replace") as f:
        while True:
            line = f.readline()
            if line:
                if line.strip():
                    emit(line.rstrip())
                continue
            if done.is_set():
                break
            done.wait(0.3)
    path.unlink(missing_ok=True)
