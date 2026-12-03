# System Architecture — SYMBIONEX-R

**SYMBIONEX-R** is a hybrid local-compute and browser-native WebAssembly/WebGL spatial intelligence platform. It transforms handheld smartphone videos or photo batches into textured 3D meshes, 3D Gaussian Splats, walkable Detour NavMeshes, 2D floor plans, and interactive indoor navigation experiences.

---

## 1. Dual-Environment Design

To eliminate server GPU hosting costs while preserving full local CUDA acceleration, SYMBIONEX-R cleanly separates **heavy 3D reconstruction** from **browser-native spatial visualization**:

| Layer | Local Workstation Edition (`web_app.py` / `app.py`) | Public Cloud Edition (`deploy/vercel/`) |
| --- | --- | --- |
| **Runtime Server** | Python `http.server.ThreadingHTTPServer` (`StudioHTTPServer`) or `PySide6` Desktop Qt GUI | Static CDN edge hosting on Vercel (`deploy/vercel/vercel.json`) |
| **AI/ML & 3D Compute** | `FFmpeg`, `COLMAP 4.2.0 CUDA`, `OpenMVS 2.4.0`, `Brush 0.3.0 WGPU/Vulkan`, `recast_cli.mjs` | None required (serves pre-built `.glb`, `.spz`, `navmesh.bin`, `floor_map.png`) |
| **3D Rendering Engine** | `Three.js 0.180.0` + `@sparkjsdev/spark 2.2.0` | `Three.js 0.180.0` + `@sparkjsdev/spark 2.2.0` |
| **Pathfinding Engine** | Server (`recast_cli.mjs`) + Client WASM (`@recast-navigation/wasm 0.44.0`) | Browser WebAssembly (`@recast-navigation/wasm 0.44.0`) |
| **Persistence** | Local filesystem JSON + binary artifacts (`projects/`, `captures/`) | Static `scenes.json` + browser `localStorage` for visitor POI/calibration edits |

---

## 2. End-to-End System Architecture

```mermaid
flowchart TB
    subgraph Clients["Client Layer (Browser & Mobile)"]
        WebUI["Local Studio UI (web/index.html)"]
        PublicUI["Public Cloud Showcase (deploy/vercel/index.html)"]
        PhoneCapture["Mobile Wi-Fi Capture (capture/web/index.html)"]
        Viewer3D["3D & Indoor Map Studio (viewer/index.html)"]
        MobileAR["Mobile AR Companion (viewer/ar.html)"]
    end

    subgraph Servers["Local Server & Desktop Layer (Python 3.10+)"]
        HTTP["StudioHTTPServer (web_app.py - ThreadingHTTPServer)"]
        Desktop["Desktop GUI (app.py - PySide6 Qt)"]
        LAN["Guided HTTPS Capture Server (capture/server.py - Port 8443)"]
        Exporter["Static Site Exporter (navigation/static_export.py)"]
    end

    subgraph Pipeline["Reconstruction Pipeline (core/)"]
        Controller["Adaptive Controller & Profiler (controller.py / profiler.py)"]
        Cache["Content-Addressed Stage Cache (cache.py)"]
        Frames["Keyframe Extraction & Blur Filter (frames.py / photos.py / FFmpeg)"]
        SfM["Structure-from-Motion (sfm.py / retrieval.py / COLMAP 4.2.0 CUDA)"]
        QGate["SfM & Mesh Quality Gate (quality_gate.py)"]
        MVS["Dense MVS & Clean Mesh & UV Bake (mvs.py / mesh_clean.py / bake.py / OpenMVS)"]
        Orient["Floor Plane & Metric Alignment (orient.py / meshio.py)"]
        Splat["Tiled 3D Gaussian Splatting (splat.py / tiles.py / Brush 0.3.0)"]
    end

    subgraph Spatial["Spatial Navigation Engine (navigation/)"]
        Floor["Floor & Obstacle Analysis (floor.py / obstacles.py / coords.py)"]
        Recast["NavMesh Generator (navmesh.py / recast_cli.mjs)"]
        MapGen["2D Floor Map Renderer (mapgen.py / Pillow)"]
        POI["POI & Turn-by-Turn Routes (pois.py / routes.py / storage.py)"]
    end

    subgraph Storage["Filesystem Artifacts (No SQL Database)"]
        ProjDir["projects/scene_id/output and navigation"]
        VercelDir["deploy/vercel/projects and scenes.json"]
    end

    WebUI -->|HTTP REST API| HTTP
    PhoneCapture -->|LAN HTTPS + TLS| LAN
    Desktop --> Pipeline
    Desktop --> LAN
    HTTP --> Pipeline
    HTTP --> Spatial

    Frames --> SfM --> QGate --> MVS --> Orient
    Orient --> Splat
    Orient --> Floor
    Controller -.-> Pipeline
    Cache -.-> Pipeline

    Floor --> Recast --> MapGen --> POI
    MVS --> ProjDir
    Splat --> ProjDir
    POI --> ProjDir

    ProjDir --> Exporter --> VercelDir
    VercelDir --> PublicUI
    ProjDir --> Viewer3D
    VercelDir --> Viewer3D
    Viewer3D --> MobileAR
```

---

## 3. Reconstruction Pipeline Stages (`core/pipeline.py`)

When a reconstruction job starts via `web_app.py` or `app.py`, `core/pipeline.py` orchestrates:

1. **System Preflight (`core/system.py`, `core/controller.py`):**
   - Inspects CPU threads, RAM, Windows pagefile commit limits (`committable_now_gb()`, `grow_commit()`), disk free space (`DISK_RESERVE_GB`), and NVIDIA GPU availability (`core/tools.py`: `cuda_gpu()`, `gpu_env()`).
   - Builds an `ExecutionPlan` balancing quality presets (`ultra`, `normal`, `high`, `fast`) against `auto` / `low` / `high` resource modes.
2. **Stage 1 — Frame Extraction / Photo Import (`core/frames.py`, `core/photos.py`):**
   - Video inputs run through FFmpeg (`-hwaccel cuda` when supported, CPU fallback otherwise) to extract candidate frames, optionally using motion-aware intelligent keyframing and Laplacian sharpness scoring.
   - Photo batches are validated (`MIN_PHOTOS = 8`), normalized, and checked for severe blur.
   - Stage outputs are cached by input fingerprint + preset under `projects/_cache/` (`core/cache.py`).
3. **Stage 2 — Structure-from-Motion (`core/sfm.py`, `core/retrieval.py`):**
   - Runs `colmap.exe` feature extraction, GPU/exhaustive or vocabulary/sequential matching (up to `MAX_FRAMES = 500`, switching from exhaustive matching above `EXHAUSTIVE_MAX_FRAMES = 120`), mapping, and image undistortion into `work/dense/`.
   - **Coverage Safeguard (`core/quality_gate.py`):** Evaluates registered camera share (`evaluate_sfm`) and sparse component fragmentation; automatically recovers from uniform frame pools if intelligent keyframing under-registers frames.
4. **Stage 3 — Dense MVS, Cleaning & Baking (`core/mvs.py`, `core/mesh_clean.py`, `core/bake.py`):**
   - Executes OpenMVS `InterfaceCOLMAP` -> `DensifyPointCloud` -> `ReconstructMesh` -> `RefineMesh` -> `TextureMesh` to produce `model.obj`, `model.mtl`, and texture maps in `output/`.
   - Cleans geometry and applies optional UV baking and progressive readiness notifications (`mesh_ready`) so the viewer and NavMesh generator can start immediately while Gaussian Splat training runs.
5. **Stage 4 — Coordinate & Metric Alignment (`core/orient.py`, `core/meshio.py`):**
   - Estimates the ground plane and aligns camera height scale (`camera_height_m`, e.g. `1.5` m walking height or `0.4` m tabletop).
6. **Stage 5 — Gaussian Splat Training (`core/splat.py`, `core/tiles.py`):**
   - Plans tiled memory budgets against available virtual commit (`SPLAT_COMMIT_TARGET_GB`) and trains 3D Gaussian Splats (`output/splat.ply` + `splat_frame.json`) using `brush_app.exe` (`Brush 0.3.0`, WGPU/Vulkan).

---

## 4. Spatial Navigation & Floor Mapping (`navigation/`)

Immediately once `model.obj` is written, `navigation/storage.py` builds a standalone navigation bundle under `projects/<scene_id>/navigation/`:

- **Floor & Obstacle Extraction (`navigation/floor.py`, `navigation/obstacles.py`):** Projects reconstructed vertices into metric 2D occupancy/obstacle geometry in canonical `+Y`-up space (`navigation/coords.py`).
- **Walkable NavMesh Generation (`navigation/navmesh.py`, `navigation/recast_cli.mjs`):** Invokes `@recast-navigation/*` (`0.44.0` WASM) via Node.js to generate a Solo or Tiled Detour `navmesh.bin`, pruning small tabletop/shelf floating islands via `analyzeAndPruneComponents()`.
- **2D Floor Map Rendering (`navigation/mapgen.py`):** Renders dark-theme high-resolution `floor_map.png` and `occupancy_grid.json` via Pillow + NumPy.
- **POIs & Turn-by-Turn Guidance (`navigation/pois.py`, `navigation/routes.py`):** Persists categorical POIs (`pois.json`) with alias metadata, computes obstacle-aware Detour routes (`POST /api/scenes/<id>/route`), and emits maneuver instructions (`start`, `straight`, `bear_left/right`, `turn_left/right`, `sharp_left/right`, `arrive`).

---

## 5. Browser Studio & Static Export (`viewer/` & `navigation/static_export.py`)

- **3D Studio (`viewer/index.html`, `viewer/navigation/studio.js`):**
  - Renders textured meshes (`.obj`/`.glb`) alongside 3D Gaussian Splats (`.ply`/`.spz`) using Three.js and Spark.
  - Runs client-side Detour WASM (`navmesh-worker.js` + `nav-engine.js`) for sub-millisecond route queries (`~3.4 ms` verified in Studio telemetry), interactive `Orbit` / `Explore (F)` / `Walk Nav` collision-aware controls, `Indoor Map` 2D view (`fullmap.js`), Synchronized `LIVE FLOOR MAP` minimap (`minimap.js`), and fuzzy POI search (`poi-search.js` via Fuse.js `7.5.0`).
- **Mobile AR Companion (`viewer/ar.html`):**
  - Loads scene POIs, NavMesh, `floor_map.png`, and `ar_markers.json` for QR/marker frame localization and step-by-step floor guidance (`?scene=<id>&static=1`).
- **Static Vercel Packaging (`navigation/static_export.py`):**
  - Converts heavy `.obj` + multi-MB textures into quantized `KHR_mesh_quantization` `.glb` assets (`--max-tex 2048`), packs `.ply` splats into compressed `.spz`, exports navigation bundles, generates `scenes.json`, and builds `deploy/vercel/` for zero-backend Vercel deployment.

---

## 6. Local HTTP API Reference (`web_app.py`)

`StudioHTTPServer` exposes REST endpoints consumed by `web/index.html` and `viewer/index.html`:

| Category | Method & Path | Purpose |
| --- | --- | --- |
| **System & Projects** | `GET /api/status` | Tool readiness (`missing_tools`), quality presets, active job state |
| | `GET /api/projects` | Enumerates reconstructed projects and metadata in `projects/` |
| | `GET /api/system/profile` | Live CPU, RAM, NVIDIA RTX VRAM/temp telemetry (`profiler.py`) |
| **Reconstruction Jobs** | `POST /api/jobs` | Allocate a new upload/reconstruction job |
| | `POST /api/jobs/<id>/files?name=...` | Stream-upload video or photo files to job workspace |
| | `POST /api/jobs/<id>/clear` | Clear staged upload files |
| | `POST /api/jobs/<id>/start` | Start reconstruction pipeline (`quality`, `resource_mode`, `mesh`, `splat`, `use_cache`, `progressive`) |
| | `POST /api/jobs/<id>/cancel` | Signal cooperative cancellation to running subprocesses |
| | `GET /api/jobs/<id>?since=N` | Poll progress, stage ETA estimates, and incremental log lines |
| | `GET /api/jobs/<id>/download.zip` | Download finished `output/` directory as a ZIP archive |
| | `POST /api/jobs/<id>/mesh` / `.../geometry` | Convert splat-only scan to mesh (`can_convert_to_mesh`) or inspect geometry |
| **Scene Navigation** | `GET /api/scenes/<id>/navigation` | Load navigation bundle (`navmesh.bin`, `pois.json`, `floor_map.png`, metadata); `?auto=1` triggers auto-build |
| | `POST /api/scenes/<id>/navigation/generate` | Rebuild NavMesh with custom agent parameters (`agentRadius`, `agentHeight`, `cellSize`) or metric calibration |
| | `POST /api/scenes/<id>/calibration` | Save real-world metric scale calibration and regenerate NavMesh |
| | `GET /api/scenes/<id>/navigation/export.zip` | Export portable navigation bundle ZIP |
| | `GET, POST /api/scenes/<id>/pois` | List or create POIs |
| | `PUT, PATCH, DELETE /api/scenes/<id>/pois/<pid>` | Update or delete a specific POI |
| | `GET /api/scenes/<id>/pois/export` / `POST .../import` | Bulk export/import POI JSON |
| | `POST /api/scenes/<id>/route` | Compute Detour path + turn-by-turn steps between `[x,y,z]` points |
| | `GET /api/scenes/<id>/ar` / `POST .../ar/markers` | Read or persist venue reference AR markers (`ar_markers.json`) |

---

## 7. Persistence & Storage Model

SYMBIONEX-R uses **no SQL or NoSQL database server**. Every scene is self-contained on disk:

```text
projects/<scene_id>/
├── output/
│   ├── info.json                 # Run metadata, timings, quality gate score, bounding box
│   ├── model.obj / model.mtl     # Oriented textured mesh + textures (local)
│   ├── model.glb                 # Quantized glTF binary mesh (exported scenes)
│   ├── splat.ply / splat.spz     # 3D Gaussian Splat model + splat_frame.json
├── navigation/
│   ├── navmesh.bin               # Serialized Detour NavMesh binary
│   ├── navigation_metadata.json  # Walkable area m², regions, bounds, generation timings
│   ├── pois.json                 # Scene POIs, categories, anchors, approach points
│   ├── obstacles.json            # Extracted obstacle contours
│   ├── floor_regions.json        # Pruned floor polygons
│   ├── occupancy_grid.json       # 2D occupancy grid metadata
│   ├── floor_map.png             # Top-down dark-theme floor plan image
│   ├── scale_calibration.json    # Optional metric calibration factor
│   └── ar_markers.json           # Registered venue reference markers
└── work/                         # Intermediate SfM/MVS files (auto-cleaned unless keep_work=true)
```
