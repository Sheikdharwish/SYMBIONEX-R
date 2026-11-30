"""SYMBIONEX-R Spatial Intelligence Studio local web app: upload a video or photos, run the 3D pipeline, and explore reconstructions."""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import functools
import http.server
import inspect
import io
import json
import mimetypes
import re
import secrets
import shutil
import tempfile
import threading
import time
import traceback
import unicodedata
import urllib.parse
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from core import controller, frames, photos, pipeline, primitives, profiler, system
from core.tools import ROOT, Cancelled, Runner, missing_tools, sample_cpu_percent, sample_gpu_metrics
from navigation import pois as nav_pois, routes as nav_routes, storage as nav_storage

mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/wasm", ".wasm")

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm"}
PHOTO_EXT = photos.PHOTO_EXT
WEB_DIR = ROOT / "web"
UPLOADS_DIR = ROOT / "captures" / "web_uploads"
DEFAULT_PORT = 8765
CHUNK = 1 << 20
JOB_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{4,48}$")
_TR_ASCII = str.maketrans("ıİşŞğĞüÜöÖçÇ", "iIsSgGuUoOcC")


def _safe_filename(name: str) -> str:
    """Normalizes an uploaded filename to a flat ASCII-safe basename."""
    base = Path(name).name
    ascii_base = unicodedata.normalize("NFKD", base.translate(_TR_ASCII)).encode("ascii", "ignore").decode()
    stem = Path(ascii_base).stem
    ext = Path(ascii_base).suffix.lower()
    clean_stem = "".join(c if c.isalnum() or c in "-_." else "_" for c in stem).strip("._") or "file"
    return f"{clean_stem[:80]}{ext}"


def _rel_url(path: Path | None, root: Path = ROOT) -> str | None:
    if path is None or not path.exists():
        return None
    try:
        return "/" + path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


@dataclass
class Job:
    id: str
    upload_dir: Path
    status: str = "uploading"  # uploading | running | cancelling | done | failed | cancelled
    kind: str | None = None    # "video" | "photos"
    files: list[str] = field(default_factory=list)
    progress: float = 0.0
    label: str = "Waiting for files"
    started_at: float = 0.0
    finished_at: float = 0.0
    logs: list[str] = field(default_factory=list)
    error: str | None = None
    project_folder: Path | None = None
    model_path: Path | None = None
    splat_path: Path | None = None
    geometry_path: Path | None = None
    info: dict | None = None
    runner: Runner | None = None
    quality: str = "ultra"
    resource_mode: str = "dedicated"
    mesh_requested: bool = True
    splat_requested: bool = True
    mesh_ready: bool = False
    navigation_ready: bool = False
    splat_stage: str = "pending"
    completed_stages: list[str] = field(default_factory=list)
    stage_timings: dict[str, float] = field(default_factory=dict)
    frames_selected: int | None = None
    frames_registered: int | None = None
    partial_viewer_url: str | None = None
    stage_started_at: float = 0.0
    last_gpu_sample: dict = field(default_factory=dict)
    last_gpu_sample_at: float = 0.0


class JobManager:
    """Tracks web upload/reconstruction jobs and enforces one active pipeline run at a time."""

    def __init__(self, uploads_root: Path = UPLOADS_DIR, projects_root: Path = pipeline.PROJECTS,
                 root: Path = ROOT, run_fn=pipeline.run, resume_fn=pipeline.resume_from_cameras):
        self.uploads_root = uploads_root
        self.projects_root = projects_root
        self.root = root
        self._run_fn = run_fn
        self._resume_fn = resume_fn
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._active_job_id: str | None = None

    def create_job(self) -> Job:
        with self._lock:
            stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            job_id = f"{stamp}-{secrets.token_hex(3)}"
            upload_dir = self.uploads_root / job_id
            upload_dir.mkdir(parents=True, exist_ok=True)
            job = Job(id=job_id, upload_dir=upload_dir)
            self._jobs[job_id] = job
            return job

    def get_job(self, job_id: str) -> Job:
        if not JOB_ID_RE.match(job_id) or job_id not in self._jobs:
            raise KeyError("Job not found.")
        return self._jobs[job_id]

    def add_file(self, job_id: str, raw_name: str, stream, content_length: int) -> dict:
        job = self.get_job(job_id)
        if job.status != "uploading":
            raise ValueError("Cannot upload files after the job has started.")
        safe = _safe_filename(raw_name)
        ext = Path(safe).suffix.lower()
        if ext in VIDEO_EXT:
            file_kind = "video"
        elif ext in PHOTO_EXT:
            file_kind = "photos"
        else:
            supported = ", ".join(sorted(VIDEO_EXT | PHOTO_EXT))
            raise ValueError(f"Unsupported file type '{ext}'. Supported: {supported}")

        with self._lock:
            if job.kind is not None and job.kind != file_kind:
                raise ValueError("Do not mix video and image files in the same job.")
            if file_kind == "video" and job.files:
                raise ValueError("Only one video file can be uploaded per job.")
            job.kind = file_kind
            dest = job.upload_dir / safe
            if dest.exists():
                stem, suffix = dest.stem, dest.suffix
                dest = job.upload_dir / f"{stem}_{len(job.files) + 1}{suffix}"
                safe = dest.name

        remaining = content_length
        try:
            with dest.open("wb") as out:
                while remaining > 0:
                    chunk = stream.read(min(CHUNK, remaining))
                    if not chunk:
                        raise ValueError("Upload ended unexpectedly before all bytes were received.")
                    out.write(chunk)
                    remaining -= len(chunk)
        except Exception:
            dest.unlink(missing_ok=True)
            raise

        if dest.stat().st_size == 0:
            dest.unlink(missing_ok=True)
            raise ValueError(f"Uploaded file '{safe}' is empty.")

        with self._lock:
            job.files.append(safe)
            count = len(job.files)
        return {"file": safe, "size": dest.stat().st_size, "kind": file_kind, "count": count}

    def clear_files(self, job_id: str) -> None:
        job = self.get_job(job_id)
        if job.status != "uploading":
            raise ValueError("Cannot clear files while a job is running.")
        with self._lock:
            for p in job.upload_dir.iterdir():
                if p.is_file():
                    p.unlink()
            job.files.clear()
            job.kind = None

    def start_job(self, job_id: str, params: dict) -> None:
        job = self.get_job(job_id)
        with self._lock:
            if job.status not in ("uploading", "failed", "cancelled"):
                raise ValueError("Job is already running or finished.")
            if self._active_job_id is not None:
                raise RuntimeError("Another 3D reconstruction job is already running.")
            if not job.files or job.kind is None:
                raise ValueError("Upload a video or at least 8 images first.")
            if job.kind == "photos" and len(job.files) < photos.MIN_PHOTOS:
                raise ValueError(f"Upload at least {photos.MIN_PHOTOS} images (currently {len(job.files)}).")

            quality = str(params.get("quality", "ultra"))
            if quality not in pipeline.QUALITIES:
                raise ValueError(f"Unknown quality '{quality}'.")
            try:
                camera_height_m = float(params.get("camera_height_m", 1.5))
            except (TypeError, ValueError):
                raise ValueError("Invalid camera height.")
            if not (0.1 <= camera_height_m <= 500.0):
                raise ValueError("Camera height must be between 0.1 and 500 metres.")

            mesh = bool(params.get("mesh", True))
            splat = bool(params.get("splat", True))
            keep_work = bool(params.get("keep_work", False))
            resource_mode = str(params.get("resource_mode", "dedicated")).lower()
            if resource_mode not in ("dedicated", "responsive"):
                resource_mode = "dedicated"
            progressive = bool(params.get("progressive", True))
            use_cache = bool(params.get("use_cache", True))
            if not (mesh or splat):
                raise ValueError("Select at least one output: Textured Mesh (.obj) or Gaussian Splat (.ply).")

            missing = missing_tools()
            if missing:
                raise RuntimeError("Missing required tools: " + ", ".join(missing) + ". Run setup_tools.py first.")

            source = (job.upload_dir / job.files[0]) if job.kind == "video" else job.upload_dir
            opts = pipeline.Options(
                video=source,
                quality=quality,
                camera_height_m=camera_height_m,
                mesh=mesh,
                splat=splat,
                keep_work=keep_work,
                resource_mode=resource_mode,
                progressive=progressive,
                use_cache=use_cache,
            )

            job.status = "running"
            job.progress = 0.0
            job.label = "Starting pipeline..."
            job.error = None
            job.logs.clear()
            job.started_at = time.time()
            job.stage_started_at = job.started_at
            job.finished_at = 0.0
            job.quality = quality
            job.resource_mode = resource_mode
            job.mesh_requested = mesh
            job.splat_requested = splat
            job.mesh_ready = False
            job.navigation_ready = False
            job.splat_stage = "pending" if splat else "skipped"
            job.completed_stages = []
            job.stage_timings = {}
            job.frames_selected = None
            job.frames_registered = None
            job.partial_viewer_url = None
            job.runner = Runner(lambda line: self._append_log(job, line), resource_mode=resource_mode)
            self._active_job_id = job.id

        threading.Thread(target=self._run_worker, args=(job, opts), daemon=True).start()

    def convert_to_mesh(self, job_id: str) -> None:
        job = self.get_job(job_id)
        with self._lock:
            if job.status != "done" or job.project_folder is None:
                raise ValueError("Job must complete before converting to mesh.")
            if self._active_job_id is not None:
                raise RuntimeError("Another 3D reconstruction job is already running.")
            if not pipeline.can_convert_to_mesh(job.project_folder):
                raise ValueError("Camera data is no longer available for mesh conversion.")
            info = job.info or {}
            opts = pipeline.Options(
                video=Path(info.get("video", job.upload_dir)),
                quality="high",
                camera_height_m=float(info.get("options", {}).get("camera_height_m", 1.5)),
                mesh=True,
                splat=False,
            )
            job.status = "running"
            job.progress = 0.0
            job.label = "Converting to high-quality OBJ mesh..."
            job.error = None
            job.started_at = time.time()
            job.finished_at = 0.0
            job.runner = Runner(lambda line: self._append_log(job, line))
            self._active_job_id = job.id

        threading.Thread(
            target=self._run_resume_worker, args=(job, job.project_folder, opts), daemon=True
        ).start()

    def convert_to_geometry(self, job_id: str) -> dict:
        job = self.get_job(job_id)
        if job.status != "done" or job.splat_path is None or not job.splat_path.exists():
            raise ValueError("A Gaussian splat (.ply) is required to extract clean geometry.")
        out_dir = job.splat_path.parent
        geom_dir = out_dir / "geometry"
        shapes = primitives.export(job.splat_path, out_dir / "splat_frame.json", geom_dir)
        job.geometry_path = geom_dir / "primitives.obj"
        return {
            "shapes": len(shapes),
            "geometry_url": _rel_url(job.geometry_path, self.root),
            "viewer_url": self._viewer_url(job.geometry_path),
        }

    def cancel_job(self, job_id: str) -> None:
        job = self.get_job(job_id)
        if job.runner and job.status == "running":
            job.status = "cancelling"
            job.label = "Stopping..."
            job.runner.cancel()

    def _append_log(self, job: Job, line: str) -> None:
        with self._lock:
            job.logs.append(line)
            if len(job.logs) > 5000:
                del job.logs[: len(job.logs) - 5000]

    def _on_stage(self, job: Job, event: str, data: dict) -> None:
        now = time.time()
        with self._lock:
            job.stage_started_at = now
            if event == "frames_ready":
                job.frames_selected = data.get("frames")
                if "frames" not in job.completed_stages:
                    job.completed_stages.append("frames")
            elif event == "sfm_ready":
                job.frames_selected = data.get("frames", job.frames_selected)
                job.frames_registered = data.get("registered")
                if "sfm_s" in data:
                    job.stage_timings["sfm"] = data["sfm_s"]
                if "sfm" not in job.completed_stages:
                    job.completed_stages.append("sfm")
            elif event == "mesh_ready":
                job.project_folder = data.get("folder") or job.project_folder
                job.model_path = data.get("model") or job.model_path
                job.mesh_ready = True
                job.navigation_ready = bool(data.get("navigation_ready"))
                job.partial_viewer_url = self._viewer_url(job.model_path)
                job.stage_timings.update({k: v for k, v in (data.get("timings_s") or {}).items() if isinstance(v, (int, float))})
                if "mvs" not in job.completed_stages:
                    job.completed_stages.append("mvs")
                if job.splat_requested:
                    job.splat_stage = "running"

    def _run_worker(self, job: Job, opts: pipeline.Options) -> None:
        sig = inspect.signature(self._run_fn)
        if "on_stage" in sig.parameters:
            fn = lambda: self._run_fn(
                opts, job.runner,
                lambda p, lbl: self._set_progress(job, p, lbl),
                on_stage=lambda ev, d: self._on_stage(job, ev, d),
            )
        else:
            fn = lambda: self._run_fn(opts, job.runner, lambda p, lbl: self._set_progress(job, p, lbl))
        self._execute(job, fn)

    def _run_resume_worker(self, job: Job, folder: Path, opts: pipeline.Options) -> None:
        self._execute(
            job, lambda: self._resume_fn(folder, opts, job.runner, lambda p, lbl: self._set_progress(job, p, lbl))
        )

    def _set_progress(self, job: Job, p: float, label: str) -> None:
        if job.label != label:
            job.stage_started_at = time.time()
        job.progress = max(0.0, min(1.0, float(p)))
        job.label = label

    def _execute(self, job: Job, fn) -> None:
        try:
            result = fn()
            job.project_folder = result.folder
            job.model_path = result.model
            job.splat_path = result.splat
            geom = result.folder / "output" / "geometry" / "primitives.obj"
            if geom.exists():
                job.geometry_path = geom
            job.info = result.info
            job.mesh_ready = bool(result.model and result.model.exists())
            if isinstance(result.info, dict):
                job.frames_selected = result.info.get("frames", job.frames_selected)
                job.frames_registered = result.info.get("registered", job.frames_registered)
                if result.info.get("splat_error"):
                    job.splat_stage = "failed"
                elif result.splat and result.splat.exists():
                    job.splat_stage = "done"
                elif not job.splat_requested:
                    job.splat_stage = "skipped"
                qg = result.info.get("quality_gate") or {}
                if qg.get("walkable_area_m2"):
                    job.navigation_ready = True
            job.progress = 1.0
            job.label = "Completed"
            job.status = "done"
        except Cancelled:
            job.status = "cancelled"
            job.label = "Cancelled"
            job.error = "Stopped by user."
        except Exception as exc:
            self._append_log(job, traceback.format_exc())
            job.status = "failed"
            job.label = "Failed"
            job.error = str(exc)
        finally:
            job.finished_at = time.time()
            with self._lock:
                if self._active_job_id == job.id:
                    self._active_job_id = None
                job.runner = None

    def _infer_scene_id(self, target: Path | None) -> str | None:
        if target is None:
            return None
        try:
            rel = target.resolve().relative_to(self.root.resolve()).parts
        except ValueError:
            return None
        if len(rel) >= 2 and rel[0] == "projects":
            return rel[1]
        if len(rel) >= 2 and rel[0] == "examples" and rel[1] == "creatine-jar":
            return nav_storage.EXAMPLE_SCENE_ID
        return None

    def _viewer_url(self, target: Path | None, scene_id: str | None = None) -> str | None:
        rel = _rel_url(target, self.root)
        if not rel:
            return None
        params = {"model": rel}
        sid = scene_id or self._infer_scene_id(target)
        if sid:
            params["scene"] = sid
        return "/viewer/index.html?" + urllib.parse.urlencode(params)

    def serialize_job(self, job: Job, since: int = 0) -> dict:
        with self._lock:
            logs_slice = job.logs[max(0, since):]
            next_log = len(job.logs)
        now = time.time()
        elapsed = (job.finished_at or now) - job.started_at if job.started_at else 0.0
        if job.status == "running" and now - job.last_gpu_sample_at >= 1.5:
            job.last_gpu_sample = sample_gpu_metrics()
            job.last_gpu_sample_at = now
        gpu = job.last_gpu_sample or {}
        cpu_pct = sample_cpu_percent() if job.status == "running" else None
        try:
            free_ram_gb, _free_commit = system.free_memory_gb()
        except OSError:
            free_ram_gb = 0.0

        active_key = "splat" if job.splat_stage == "running" else (
            "mvs" if "sfm" in job.completed_stages else ("sfm" if "frames" in job.completed_stages else "frames")
        )
        history = controller.load_telemetry(self.projects_root / "_telemetry_history.json")
        etas = controller.estimate_stage_etas(
            history=history,
            quality=job.quality,
            selected_frames=job.frames_selected,
            stage_timings=job.stage_timings,
            active_stage=active_key,
            stage_progress=max(0.0, min(1.0, (job.progress or 0.0))),
            mesh=job.mesh_requested,
            splat=job.splat_requested,
        ) if job.status == "running" else {"available": False, "mesh_eta_s": None, "hybrid_eta_s": None, "basis": ""}

        out_files = []
        if job.status == "done" and job.project_folder and (job.project_folder / "output").is_dir():
            out_dir = job.project_folder / "output"
            for p in sorted(out_dir.rglob("*")):
                try:
                    rel = p.relative_to(out_dir)
                    if any(part.startswith("_") for part in rel.parts) or not p.is_file():
                        continue
                    size = p.stat().st_size
                except OSError:
                    continue
                out_files.append({
                    "name": rel.as_posix(),
                    "size": size,
                    "url": _rel_url(p, self.root),
                })

        return {
            "id": job.id,
            "status": job.status,
            "kind": job.kind,
            "files": list(job.files),
            "progress": round(job.progress, 4),
            "label": job.label,
            "elapsed_s": round(elapsed, 1),
            "logs": logs_slice,
            "next_log": next_log,
            "error": job.error,
            "progressive": {
                "mesh_ready": job.mesh_ready,
                "navigation_ready": job.navigation_ready,
                "splat_stage": job.splat_stage,
                "partial_viewer_url": job.partial_viewer_url,
                "completed_stages": list(job.completed_stages),
                "frames_selected": job.frames_selected,
                "frames_registered": job.frames_registered,
            },
            "telemetry": {
                "active_stage": active_key,
                "resource_mode": job.resource_mode,
                "threads": getattr(job.runner, "threads", None) if job.runner else None,
                "cpu_pct": cpu_pct,
                "gpu_util_pct": gpu.get("gpu_util_pct"),
                "vram_used_mb": gpu.get("vram_used_mb"),
                "vram_total_mb": gpu.get("vram_total_mb"),
                "free_ram_gb": round(free_ram_gb, 2),
                "etas": etas,
            },
            "can_convert_to_mesh": bool(
                job.project_folder and job.model_path is None and pipeline.can_convert_to_mesh(job.project_folder)
            ),
            "result": {
                "folder": job.project_folder.name,
                "model_url": _rel_url(job.model_path, self.root),
                "model_viewer_url": self._viewer_url(job.model_path),
                "splat_url": _rel_url(job.splat_path, self.root),
                "splat_viewer_url": self._viewer_url(job.splat_path),
                "geometry_url": _rel_url(job.geometry_path, self.root),
                "geometry_viewer_url": self._viewer_url(job.geometry_path),
                "zip_url": f"/api/jobs/{job.id}/download.zip",
                "info": job.info,
                "output_files": out_files,
            } if (job.status == "done" and job.project_folder) else None,
        }

    def list_projects(self) -> list[dict]:
        items: list[dict] = []
        candidates: list[tuple[str, str, Path, Path]] = []
        if self.projects_root.is_dir():
            for d in sorted(self.projects_root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
                if d.is_dir() and (d / "output").is_dir():
                    candidates.append((d.name, d.name, d / "output", d / "navigation"))
        example_out = self.root / "examples" / "creatine-jar" / "output"
        if example_out.is_dir():
            candidates.append(("example: creatine-jar", nav_storage.EXAMPLE_SCENE_ID, example_out, example_out.parent / "navigation"))

        for name, scene_id, out_dir, nav_dir in candidates:
            model = out_dir / "model.obj"
            splat = out_dir / "splat.ply"
            geom = out_dir / "geometry" / "primitives.obj"
            info_file = out_dir / "info.json"
            if not (model.exists() or splat.exists() or geom.exists()):
                continue
            info = None
            if info_file.exists():
                try:
                    info = json.loads(info_file.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    info = None
            nav_ready = (nav_dir / "navmesh.bin").is_file() and (nav_dir / "navigation_metadata.json").is_file()
            poi_count = 0
            if (nav_dir / "pois.json").is_file():
                try:
                    poi_count = len(json.loads((nav_dir / "pois.json").read_text(encoding="utf-8")).get("pois", []))
                except (OSError, json.JSONDecodeError):
                    poi_count = 0
            primary = splat if splat.exists() and model.exists() else (model if model.exists() else (splat if splat.exists() else geom))
            items.append({
                "name": name,
                "scene_id": scene_id,
                "navigation_ready": nav_ready,
                "poi_count": poi_count,
                "studio_viewer_url": self._viewer_url(primary, scene_id),
                "model_viewer_url": self._viewer_url(model, scene_id) if model.exists() else None,
                "model_url": _rel_url(model, self.root),
                "splat_viewer_url": self._viewer_url(splat, scene_id) if splat.exists() else None,
                "splat_url": _rel_url(splat, self.root),
                "geometry_viewer_url": self._viewer_url(geom, scene_id) if geom.exists() else None,
                "geometry_url": _rel_url(geom, self.root),
                "info": info,
            })
        return items


class WebHandler(http.server.SimpleHTTPRequestHandler):
    manager: JobManager
    web_dir: Path = WEB_DIR
    root_dir: Path = ROOT
    ALLOWED_STATIC = ("/viewer/", "/projects/", "/examples/", "/web/")
    MAX_JSON_BYTES = 2 << 20
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "application/javascript; charset=utf-8",
        ".mjs": "application/javascript; charset=utf-8",
        ".wasm": "application/wasm",
        ".json": "application/json; charset=utf-8",
        ".bin": "application/octet-stream",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(self.root_dir), **kwargs)

    def log_message(self, *args) -> None:
        pass

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        if length > self.MAX_JSON_BYTES:
            raise ValueError("Request body exceeds 2 MB limit.")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON request body must be an object.")
        return data

    def _handle_scene_api(self, method: str, path: str, query: dict) -> bool:
        if not path.startswith("/api/scenes/"):
            return False

        projects_root = self.manager.projects_root
        root_dir = self.manager.root

        try:
            if method == "GET" and (m := re.fullmatch(r"/api/scenes/([^/]+)/navigation", path)):
                sid = urllib.parse.unquote(m.group(1))
                bundle = nav_storage.load_navigation_bundle(sid, projects_root, root_dir)
                if not bundle["navigation_ready"] and query.get("auto", ["0"])[0] == "1" and bundle["has_model_obj"]:
                    bundle = nav_storage.generate_scene_navigation(sid, projects_root, root_dir, force=False)
                self._send_json(200, bundle)
                return True

            if method == "POST" and (m := re.fullmatch(r"/api/scenes/([^/]+)/navigation/generate", path)):
                sid = urllib.parse.unquote(m.group(1))
                body = self._read_json()
                bundle = nav_storage.generate_scene_navigation(
                    sid,
                    projects_root,
                    root_dir,
                    params_dict=body.get("params"),
                    calibration_dict=body.get("calibration"),
                    force=bool(body.get("force", True)),
                )
                self._send_json(200, bundle)
                return True

            if method == "GET" and (m := re.fullmatch(r"/api/scenes/([^/]+)/navigation/export\.zip", path)):
                sid = urllib.parse.unquote(m.group(1))
                zbytes = nav_storage.export_navigation_zip(sid, projects_root, root_dir)
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", f'attachment; filename="{sid}_navigation.zip"')
                self.send_header("Content-Length", str(len(zbytes)))
                self.end_headers()
                self.wfile.write(zbytes)
                return True

            if method == "POST" and (m := re.fullmatch(r"/api/scenes/([^/]+)/calibration", path)):
                sid = urllib.parse.unquote(m.group(1))
                body = self._read_json()
                bundle = nav_storage.generate_scene_navigation(
                    sid, projects_root, root_dir, calibration_dict=body, force=True
                )
                self._send_json(200, bundle)
                return True

            if m := re.fullmatch(r"/api/scenes/([^/]+)/pois", path):
                sid = urllib.parse.unquote(m.group(1))
                _sid, _out_dir, nav_dir = nav_storage.resolve_scene_dirs(sid, projects_root, root_dir)
                if method == "GET":
                    self._send_json(200, {"scene_id": _sid, "pois": nav_pois.list_pois(nav_dir)})
                    return True
                if method == "POST":
                    created = nav_pois.create_poi(nav_dir, self._read_json())
                    self._send_json(201, {"poi": created, "pois": nav_pois.list_pois(nav_dir)})
                    return True

            if method == "GET" and (m := re.fullmatch(r"/api/scenes/([^/]+)/pois/export", path)):
                sid = urllib.parse.unquote(m.group(1))
                _sid, _out_dir, nav_dir = nav_storage.resolve_scene_dirs(sid, projects_root, root_dir)
                self._send_json(200, {"version": 1, "scene_id": _sid, "pois": nav_pois.list_pois(nav_dir)})
                return True

            if method == "POST" and (m := re.fullmatch(r"/api/scenes/([^/]+)/pois/import", path)):
                sid = urllib.parse.unquote(m.group(1))
                _sid, _out_dir, nav_dir = nav_storage.resolve_scene_dirs(sid, projects_root, root_dir)
                body = self._read_json()
                res = nav_pois.import_pois(nav_dir, body, replace=bool(body.get("replace", False)))
                self._send_json(200, res)
                return True

            if m := re.fullmatch(r"/api/scenes/([^/]+)/pois/([^/]+)", path):
                sid = urllib.parse.unquote(m.group(1))
                pid = urllib.parse.unquote(m.group(2))
                _sid, _out_dir, nav_dir = nav_storage.resolve_scene_dirs(sid, projects_root, root_dir)
                if method in ("PUT", "PATCH", "POST"):
                    updated = nav_pois.update_poi(nav_dir, pid, self._read_json())
                    self._send_json(200, {"poi": updated, "pois": nav_pois.list_pois(nav_dir)})
                    return True
                if method == "DELETE":
                    res = nav_pois.delete_poi(nav_dir, pid)
                    self._send_json(200, {**res, "pois": nav_pois.list_pois(nav_dir)})
                    return True

            if method == "POST" and (m := re.fullmatch(r"/api/scenes/([^/]+)/route", path)):
                sid = urllib.parse.unquote(m.group(1))
                _sid, _out_dir, nav_dir = nav_storage.resolve_scene_dirs(sid, projects_root, root_dir)
                body = self._read_json()
                start = body.get("start")
                end = body.get("end")
                if not (isinstance(start, list) and len(start) == 3 and isinstance(end, list) and len(end) == 3):
                    raise ValueError("'start' and 'end' must be 3-element [x, y, z] coordinates.")
                route = nav_routes.compute_route(
                    nav_dir,
                    tuple(float(v) for v in start),
                    tuple(float(v) for v in end),
                    destination_name=str(body.get("destination_name") or "Destination"),
                    walking_speed_mps=float(body.get("walking_speed_mps", nav_routes.DEFAULT_WALK_SPEED_MPS)),
                )
                self._send_json(200, route)
                return True

            if m := re.fullmatch(r"/api/scenes/([^/]+)/ar", path):
                sid = urllib.parse.unquote(m.group(1))
                _sid, _out_dir, nav_dir = nav_storage.resolve_scene_dirs(sid, projects_root, root_dir)
                bundle = nav_storage.load_navigation_bundle(sid, projects_root, root_dir)
                markers_file = nav_dir / "ar_markers.json"
                markers = []
                if markers_file.is_file():
                    try:
                        markers = json.loads(markers_file.read_text(encoding="utf-8")).get("markers", [])
                    except (OSError, json.JSONDecodeError):
                        markers = []
                self._send_json(200, {**bundle, "ar_markers": markers})
                return True

            if method == "POST" and (m := re.fullmatch(r"/api/scenes/([^/]+)/ar/markers", path)):
                sid = urllib.parse.unquote(m.group(1))
                _sid, _out_dir, nav_dir = nav_storage.resolve_scene_dirs(sid, projects_root, root_dir)
                body = self._read_json()
                markers = body.get("markers")
                if not isinstance(markers, list):
                    raise ValueError("'markers' must be a list of registered reference marker objects.")
                nav_dir.mkdir(parents=True, exist_ok=True)
                mfile = nav_dir / "ar_markers.json"
                mfile.write_text(json.dumps({"version": 1, "markers": markers}, indent=2), encoding="utf-8")
                self._send_json(200, {"version": 1, "markers": markers})
                return True

        except KeyError as exc:
            self._send_json(404, {"error": str(exc)})
            return True
        except FileNotFoundError as exc:
            self._send_json(400, {"error": str(exc)})
            return True
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            self._send_json(400, {"error": str(exc)})
            return True
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})
            return True

        self._send_json(404, {"error": "Unknown scene navigation endpoint."})
        return True

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)

        if self._handle_scene_api("GET", path, query):
            return

        if path in ("/", "/index.html"):
            index = self.web_dir / "index.html"
            if not index.is_file():
                self.send_error(404)
                return
            body = index.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/status":
            self._send_json(200, {
                "missing_tools": missing_tools(),
                "qualities": {k: q.label for k, q in pipeline.QUALITIES.items()},
                "min_photos": photos.MIN_PHOTOS,
                "video_ext": sorted(VIDEO_EXT),
                "photo_ext": sorted(PHOTO_EXT),
            })
            return

        if path == "/api/projects":
            self._send_json(200, {"projects": self.manager.list_projects()})
            return

        if path == "/api/system/profile":
            self._send_json(200, profiler.collect_system_profile(self.manager.projects_root))
            return

        if m := re.fullmatch(r"/api/jobs/([^/]+)", path):
            try:
                job = self.manager.get_job(m.group(1))
                since = int(query.get("since", ["0"])[0])
                self._send_json(200, self.manager.serialize_job(job, since=since))
            except (KeyError, ValueError) as exc:
                self._send_json(404, {"error": str(exc)})
            return

        if m := re.fullmatch(r"/api/jobs/([^/]+)/download\.zip", path):
            try:
                job = self.manager.get_job(m.group(1))
                if not job.project_folder or not (job.project_folder / "output").is_dir():
                    self._send_json(404, {"error": "Output folder not ready yet."})
                    return
                out_dir = job.project_folder / "output"
                with tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024) as tmp:
                    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
                        for file in sorted(out_dir.rglob("*")):
                            if file.is_file():
                                zf.write(file, file.relative_to(out_dir).as_posix())
                    size = tmp.tell()
                    tmp.seek(0)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Disposition", f'attachment; filename="{job.project_folder.name}.zip"')
                    self.send_header("Content-Length", str(size))
                    self.end_headers()
                    shutil.copyfileobj(tmp, self.wfile, CHUNK)
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
            return

        if path.startswith("/viewer/") and path.endswith("/"):
            path = path + "index.html"
            self.path = path + (("?" + parsed.query) if parsed.query else "")

        if path.startswith("/viewer/vendor_src/"):
            self.send_error(404)
            return

        if not path.startswith(self.ALLOWED_STATIC) or ".." in path or path.endswith("/"):
            self.send_error(404)
            return
        super().do_GET()

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)

        if self._handle_scene_api("POST", path, query):
            return

        if path == "/api/jobs":
            job = self.manager.create_job()
            self._send_json(201, self.manager.serialize_job(job))
            return

        if m := re.fullmatch(r"/api/jobs/([^/]+)/files", path):
            try:
                length = int(self.headers.get("Content-Length", "-1"))
                if length < 0:
                    self._send_json(411, {"error": "Content-Length header is required."})
                    return
                filename = query.get("name", [""])[0]
                if not filename:
                    self._send_json(400, {"error": "Missing 'name' query parameter."})
                    return
                res = self.manager.add_file(m.group(1), filename, self.rfile, length)
                self._send_json(200, res)
            except KeyError as exc:
                if 0 < length <= 65536:
                    self.rfile.read(length)
                self._send_json(404, {"error": str(exc)})
            except ValueError as exc:
                if 0 < length <= 65536 and "empty" not in str(exc) and "unexpectedly" not in str(exc):
                    self.rfile.read(length)
                self._send_json(400, {"error": str(exc)})
            return

        if m := re.fullmatch(r"/api/jobs/([^/]+)/clear", path):
            try:
                self.manager.clear_files(m.group(1))
                self._send_json(200, {"ok": True})
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if m := re.fullmatch(r"/api/jobs/([^/]+)/start", path):
            try:
                params = self._read_json()
                self.manager.start_job(m.group(1), params)
                self._send_json(202, {"ok": True})
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
            except RuntimeError as exc:
                self._send_json(409, {"error": str(exc)})
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if m := re.fullmatch(r"/api/jobs/([^/]+)/cancel", path):
            try:
                self.manager.cancel_job(m.group(1))
                self._send_json(200, {"ok": True})
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
            return

        if m := re.fullmatch(r"/api/jobs/([^/]+)/mesh", path):
            try:
                self.manager.convert_to_mesh(m.group(1))
                self._send_json(202, {"ok": True})
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
            except RuntimeError as exc:
                self._send_json(409, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if m := re.fullmatch(r"/api/jobs/([^/]+)/geometry", path):
            try:
                res = self.manager.convert_to_geometry(m.group(1))
                self._send_json(200, res)
            except KeyError as exc:
                self._send_json(404, {"error": str(exc)})
            except (ValueError, IndexError, OSError) as exc:
                self._send_json(400, {"error": str(exc)})
            return

        self._send_json(404, {"error": "Unknown endpoint."})

    def do_PUT(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        if not self._handle_scene_api("PUT", path, query):
            self._send_json(404, {"error": "Unknown endpoint."})

    def do_PATCH(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        if not self._handle_scene_api("PATCH", path, query):
            self._send_json(404, {"error": "Unknown endpoint."})

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        if not self._handle_scene_api("DELETE", path, query):
            self._send_json(404, {"error": "Unknown endpoint."})


def create_server(host: str = "127.0.0.1", port: int = DEFAULT_PORT,
                  manager: JobManager | None = None,
                  web_dir: Path = WEB_DIR, root_dir: Path = ROOT) -> http.server.ThreadingHTTPServer:
    mgr = manager or JobManager()

    class BoundHandler(WebHandler):
        pass

    BoundHandler.manager = mgr
    BoundHandler.web_dir = web_dir
    BoundHandler.root_dir = root_dir
    return http.server.ThreadingHTTPServer((host, port), BoundHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the SYMBIONEX-R Studio local web app.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    httpd = create_server(args.host, args.port)
    print(f"SYMBIONEX-R Studio running at http://{args.host}:{httpd.server_port}/", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
