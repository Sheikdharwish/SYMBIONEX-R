<div align="center">

[![SYMBIONEX-R Banner](branding/logo-full.jpg)](branding/logo-full.jpg)

# SYMBIONEX-R

### AI-Catalyzed Spatial Intelligence & Extended Reality Ecosystem

*Transform ordinary smartphone videos and multi-view photos into metric 3D textured meshes, photorealistic 3D Gaussian Splats, walkable Detour NavMeshes, 2D indoor maps, and interactive browser navigation — with zero cloud GPU hosting costs.*

<p>
  <a href="https://symbionex-r.vercel.app">
    <img src="https://img.shields.io/badge/Live_Demo-symbionex--r.vercel.app-0F2942?style=for-the-badge&logo=vercel&logoColor=00E5FF" alt="Live Demo" />
  </a>
  <a href="https://youtu.be/WoXE1ixYiqo">
    <img src="https://img.shields.io/badge/Video_Demo-Watch_on_YouTube-111827?style=for-the-badge&logo=youtube&logoColor=FF4B4B" alt="YouTube Demo" />
  </a>
  <a href="https://github.com/Sheikdharwish/SYMBIONEX-R">
    <img src="https://img.shields.io/badge/GitHub-Sheikdharwish%2FSYMBIONEX--R-0F2942?style=for-the-badge&logo=github&logoColor=FFFFFF" alt="GitHub Repository" />
  </a>
</p>

<p>
  <img src="https://img.shields.io/badge/Release-v1.1.0-0B3954?style=flat-square" alt="Release v1.1.0" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-1D4ED8?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/3D_Engine-Three.js_0.180_%2B_Spark_2.2-0891B2?style=flat-square" alt="Three.js + Spark" />
  <img src="https://img.shields.io/badge/Pathfinding-Recast_%26_Detour_WASM-0F766E?style=flat-square" alt="Recast Detour WASM" />
  <img src="https://img.shields.io/badge/Reconstruction-COLMAP_%2B_OpenMVS_%2B_Brush-1E3A8A?style=flat-square" alt="COLMAP OpenMVS Brush" />
  <img src="https://img.shields.io/badge/Tests-75_Passing-15803D?style=flat-square" alt="Tests Passing" />
  <img src="https://img.shields.io/badge/License-MIT-334155?style=flat-square" alt="MIT License" />
</p>

<p>
  <strong>Developed by <a href="AUTHORS.md">TECH AVERIX</a></strong> · Chennai Institute of Technology · Built for <strong>Namma Space Techfest 2026–27</strong> (IIT Bombay)
</p>

<p>
  <a href="#application-screenshots">Screenshots</a> ·
  <a href="#project-overview">Overview</a> ·
  <a href="#key-features">Features</a> ·
  <a href="#system-architecture">Architecture</a> ·
  <a href="#technology-stack">Tech Stack</a> ·
  <a href="#installation-and-setup">Installation</a> ·
  <a href="#demonstration-video">Demo Video</a>
</p>

</div>

---

> [!IMPORTANT]
> ### Two Complementary Runtime Environments
> - **Local Workstation (`http://127.0.0.1:8765` / `:8766` via `python web_app.py` or `python app.py`):** Runs full end-to-end 3D reconstruction (`FFmpeg` → `COLMAP 4.2.0 CUDA` → `OpenMVS 2.4.0` → `Brush 0.3.0` → `Recast NavMesh`) on local Windows hardware, including guided Wi-Fi phone capture (`:8443`).
> - **Public Cloud Showcase ([`symbionex-r.vercel.app`](https://symbionex-r.vercel.app)):** Zero-backend static CDN bundle (`deploy/vercel/`) serving **12 reconstructed scenes** (`176.68 MB` quantized `.glb`, `.spz` Gaussian Splats, `navmesh.bin`, POIs, and floor maps) directly in your browser via WebGL2 and WebAssembly.

### Platform Navigation & Quick Links

| Subsystem | Core Stack | Repository Path | Primary Role |
| --- | --- | --- | --- |
| **Live Web Showcase** | Three.js `0.180`, Spark `2.2`, Detour WASM | [`deploy/vercel/`](deploy/vercel/) | Instant browser playback of 12 scenes at [symbionex-r.vercel.app](https://symbionex-r.vercel.app) |
| **Reconstruction Engine** | Python `3.10+`, COLMAP CUDA, OpenMVS, Brush | [`core/`](core/) | Adaptive keyframing, SfM, dense meshing, alignment, and tiled 3DGS |
| **Spatial Navigation** | Recast/Detour WASM, Fuse.js `7.5`, Pillow | [`navigation/`](navigation/) | Walkable NavMesh generation, 2D floor plans, POIs, and turn routing |
| **Workstation Servers** | `ThreadingHTTPServer`, PySide6, HTTPS TLS | [`web_app.py`](web_app.py), [`app.py`](app.py), [`capture/`](capture/) | Web studio REST API, desktop GUI, and LAN mobile capture |
| **3D & AR Studio UI** | HTML5/ES Modules, Web Workers | [`viewer/`](viewer/), [`web/`](web/) | Hybrid Mesh/Splat viewer, 2D Indoor Map, and Mobile AR Companion |

$$\text{Capture (Video / Wi-Fi Photos)} \longrightarrow \text{Reconstruct (COLMAP + OpenMVS + Brush)} \longrightarrow \text{Align (+Y Floor)} \longrightarrow \text{Build NavMesh (Recast WASM)} \longrightarrow \text{Navigate (3D / 2D / AR)}$$

---

## Application Screenshots

All screenshots below show authentic captures of the **SYMBIONEX-R** local GPU workstation, deployed browser 3D Studio ([https://symbionex-r.vercel.app](https://symbionex-r.vercel.app)), 3D Gaussian Splat / Mesh pathfinding, and real-world Mobile AR indoor navigation inside Chennai Institute of Technology. Click any image to open its original full-resolution screenshot under `docs/assets/screenshots/`.

### 1. 3D Rendering, Reconstruction Studio & Spatial Pathfinding

[![3D Gaussian Splat Pathfinding & Turn-by-Turn Guidance](docs/assets/screenshots/05-3d-splat-turn-by-turn-nav.png)](docs/assets/screenshots/05-3d-splat-turn-by-turn-nav.png)

*3D Gaussian Splat corridor (`test_1_20261130-174247`, `349,589 splats`) in **Explore** mode showing searchable POIs (`venting machine`, `Room 418`, `kit`, `Lift`), calculated walkable route ribbon with directional rings (`1.9 m · 4 waypoints`), Live Floor Map minimap, and turn-by-turn guidance.*

| Full-Screen 3D Gaussian Splat Corridor (`349,589 splats`) | Textured Mesh Indoor Navigation (`212,122 tris`) |
| :---: | :---: |
| [![Full-Screen 3D Gaussian Splat Corridor](docs/assets/screenshots/04-3d-gaussian-splat-corridor.png)](docs/assets/screenshots/04-3d-gaussian-splat-corridor.png) | [![Textured Mesh Turn-by-Turn Corridor Navigation](docs/assets/screenshots/07-3d-mesh-indoor-navigation.png)](docs/assets/screenshots/07-3d-mesh-indoor-navigation.png) |
| Photorealistic corridor rendering from `splat.spz` displaying window grilles, stainless water cooler, corridor depth, and 4 floating POI labels. | Walkable Detour path (`Head forward 4.5 m · ETA 4s`) rendered directly inside the textured hallway mesh with synchronized POI search and floor minimap. |

| Complete Reconstructed Corridor Mesh Overview | Deployed Vercel Cloud Studio Showcase (`symbionex-r.vercel.app`) |
| :---: | :---: |
| [![Complete 3D Textured Mesh Orbit Overview](docs/assets/screenshots/06-3d-textured-mesh-overview.png)](docs/assets/screenshots/06-3d-textured-mesh-overview.png) | [![Deployed Vercel Cloud Studio Overview](docs/assets/screenshots/03-cloud-studio-showcase.png)](docs/assets/screenshots/03-cloud-studio-showcase.png) |
| Full-span exterior Orbit view (`212,122 tris`) framing the entire reconstructed corridor mesh with POI tags (`ii`, `sheik`) and Live Floor Map. | Live public showcase on `https://symbionex-r.vercel.app` featuring the Public Spatial Runtime panel, embedded corridor splat, and 12-scene Spatial Library. |

| Local Workstation Studio & Host Scan Preview (`293,003 tris`) | Local GPU Presets, Saved Models & Progressive Pipeline |
| :---: | :---: |
| [![Local Workstation 3D Reconstruction Studio](docs/assets/screenshots/01-local-studio-workstation-ui.png)](docs/assets/screenshots/01-local-studio-workstation-ui.png) | [![Local Workstation Presets and Saved Models](docs/assets/screenshots/02-local-studio-saved-models.png)](docs/assets/screenshots/02-local-studio-saved-models.png) |
| `web_app.py` Local Studio showing engines ready (`COLMAP · OpenMVS · Brush`), `test_2_hostel.mp4` loaded, `293,003 tris` preview, and Live Floor Map. | Preset controls (`Ultra-Fast`, `Balanced`, `Max Quality`, `Fast Preview`), `Dedicated Mode`, `Open Mesh before Splat finishes`, and Saved & Example Models list. |

| 3D Splat Twin vs. Real-World Indoor AR (`Venting Machine`) | Hybrid 3D Hall vs. Live AR Wayfinding (`Hall Entrance`) |
| :---: | :---: |
| [![3D Splat and Indoor AR Vending Machine Alignment](docs/assets/screenshots/08-hybrid-splat-and-indoor-ar.png)](docs/assets/screenshots/08-hybrid-splat-and-indoor-ar.png) | [![Hybrid Hall Rendering and Indoor AR Corridor Path](docs/assets/screenshots/09-hybrid-hall-and-indoor-ar.png)](docs/assets/screenshots/09-hybrid-hall-and-indoor-ar.png) |
| Direct spatial alignment between the `349,589`-splat corridor model and real-world smartphone AR guidance toward the vending kiosk. | Direct alignment between the Hybrid 3D hall (`204,168 splats`) and smartphone AR chevrons leading through the main hall entrance. |

---

### 2. Real-World Mobile AR Indoor Navigation

| Campus Entrance Route & Floor Minimap | Hallway Waypoints & Corridor Tracking | Saved Routes Menu (`7 Saved` POIs) | Arrival Pin: Principal Office |
| :---: | :---: | :---: | :---: |
| [![AR Campus Entrance Navigation](docs/assets/screenshots/10-ar-campus-entrance-route.png)](docs/assets/screenshots/10-ar-campus-entrance-route.png) | [![AR Corridor Multi-Waypoint Guidance](docs/assets/screenshots/11-ar-corridor-waypoints.png)](docs/assets/screenshots/11-ar-corridor-waypoints.png) | [![AR Saved Routes Selection Overlay](docs/assets/screenshots/12-ar-saved-routes-drawer.png)](docs/assets/screenshots/12-ar-saved-routes-drawer.png) | [![AR Principal Office 3D Marker](docs/assets/screenshots/13-ar-principal-office-pin.png)](docs/assets/screenshots/13-ar-principal-office-pin.png) |
| Real-time smartphone AR path from campus steps (`ENTRANCE` minimap cursor) with yellow chevrons & red sphere waypoints. | Long-corridor AR guidance synchronized with the top-left live blueprint floor map (`GROUND 1`, `DRONE LAB`, `CORRIDOR`). | Interactive route list (`IA LAB 58.0m`, `DRONE LAB 23.8m`, `KAVERI AUDITORIUM`, `PRINCIPAL OFFICE`) over live camera feed. | Spatial 3D destination marker and heading prompt arriving at `PRINCIPAL OFFICE`. |

| Destination Marker: Kaveri Auditorium | Destination Marker: Elevator (`Lift`) | Destination Marker: Vendolite Kiosk |
| :---: | :---: | :---: |
| [![AR Kaveri Auditorium Wayfinding](docs/assets/screenshots/14-ar-kaveri-auditorium-pin.png)](docs/assets/screenshots/14-ar-kaveri-auditorium-pin.png) | [![AR Lift Destination Guidance](docs/assets/screenshots/15-ar-lift-destination-pin.png)](docs/assets/screenshots/15-ar-lift-destination-pin.png) | [![AR Vendolite Machine Guidance](docs/assets/screenshots/16-ar-vendolite-machine-pin.png)](docs/assets/screenshots/16-ar-vendolite-machine-pin.png) |
| Directional floor chevrons and red location marker guiding inside the lobby toward `KAVERI AUDITORIUM`. | Continuous AR chevron path leading cleanly to the elevator doors (`LIFT`). | Last-meter AR chevron alignment arriving directly in front of the `VENDOLITE MACHINE`. |

---

## Project Overview

### What SYMBIONEX-R Is
**SYMBIONEX-R** is a complete spatial computing and indoor navigation platform extending [`yahyio/video-3d-map`](https://github.com/yahyio/video-3d-map) (MIT License) with an adaptive GPU-accelerated reconstruction controller, automated walkable NavMesh extraction, turn-by-turn browser/AR wayfinding, hybrid textured mesh + `.spz` Gaussian Splat playback, and one-command static public deployment.

### The Problem It Solves
1. **High Cost of Physical Scanning:** Commercial indoor digital twins and navigation maps typically depend on dedicated LiDAR rigs, proprietary cloud subscriptions, and manual CAD clean-up.
2. **Static 3D Models Lack Navigation Intelligence:** Raw photogrammetry meshes look visual, but cannot guide users through rooms, compute collision-free shortest paths, avoid obstacles, or localize landmarks.
3. **Cloud GPU Bottlenecks:** Hosting photogrammetry and 3D Gaussian Splatting pipelines in the cloud is expensive and slow over unstable internet uploads.

### How SYMBIONEX-R Solves It
- **Smartphone-to-Digital-Twin Pipeline:** Captures standard handheld video or Wi-Fi photo bursts and produces metric-aligned `.obj` / `.glb` textured meshes alongside photorealistic 3D Gaussian Splats (`.ply` / `.spz`).
- **Automated Walkable Space Understanding:** Extracts floor geometry, filters elevated tabletop/shelf islands, builds Recast/Detour WebAssembly NavMeshes, renders dark-theme 2D floor plans (`floor_map.png`), and supports semantic POI tagging.
- **Split-Compute Deployment:** Runs compute-intensive reconstruction once locally on NVIDIA CUDA/Vulkan GPUs, then exports ultra-compact static bundles (`KHR_mesh_quantization` `.glb` + compressed `.spz` + `navmesh.bin`) playable instantaneously in any modern browser.

---

## Key Features

### Implemented Features
- **Local Multi-Threaded Studio & Desktop Workstation:**
  - `ThreadingHTTPServer`-backed web studio (`web_app.py`) with streaming file uploads, real-time job stage progress, dynamic ETA telemetry, hardware profiling (`profiler.py`), and ZIP export.
  - Native **PySide6** desktop workstation (`app.py`) featuring drag-and-drop video/photo import, CUDA tool readiness checks, and clean cooperative subprocess cancellation.
- **LAN Guided Wi-Fi Phone Capture Server (`capture/server.py`):**
  - Auto-generates per-IP self-signed HTTPS certificates (`cryptography`) so mobile Chrome/Safari browsers can stream camera photos directly to the host PC over port `8443`.
- **Resilient GPU/Adaptive Reconstruction Pipeline (`core/`):**
  - Motion-aware intelligent keyframing (`frames.py`) + Laplacian blur rejection + automatic uniform-pool recovery (`quality_gate.py`) if sparse SfM camera registration drops.
  - Content-addressed stage caching (`_cache/` with hardlink reuse) for keyframes, SfM camera models, and dense MVS fused point clouds (`cache.py`).
  - Automatic NVIDIA GPU pinning (`CUDA_VISIBLE_DEVICES`, `WGPU_ADAPTER_NAME`, `WGPU_BACKEND=vulkan`), tiled Gaussian Splat memory planning (`tiles.py`), Windows pagefile commit pre-allocation (`system.py`), and progressive preview (`mesh_ready` opens before Brush 3DGS finishes).
- **Interactive 3D Studio, Floor Mapping & Indoor Pathfinding (`navigation/`, `viewer/`):**
  - Hybrid toggleable **Textured Mesh (`.glb` / `.obj`) + 3D Gaussian Splat (`.spz` / `.ply`)** viewer built on Three.js `0.180.0` and `@sparkjsdev/spark 2.2.0`.
  - Automated **Recast & Detour WASM** NavMesh generation (`recast_cli.mjs` + Web Worker `navmesh-worker.js`) with elevated island pruning, walkable polygon metrics, and sub-5 ms browser route calculation.
  - Pedestrian collision-aware **Walk Nav (`WASD`)**, **Orbit**, **Explore (`F`)**, and full-screen **Indoor Map** modes with a synchronized `LIVE FLOOR MAP` minimap.
  - **Fuse.js `7.5.0`** fuzzy POI search, 14 structured venue categories, interactive 3D anchor + approach picking, two-point metric scale calibration, and JSON import/export.
- **One-Command Static Web Exporter (`navigation/static_export.py`):**
  - Quantizes meshes (`KHR_mesh_quantization`), downscales large textures (`--max-tex 2048`), packs compressed `.spz` splats, and generates standalone Vercel deployments (`deploy/vercel/`).

### Partially Implemented Features
- **Mobile AR Companion (`viewer/ar.html`):** Marker-frame venue coordinate alignment, shared Detour route lookup, turn-by-turn guidance, orientation-sensor listener hooks, and tracking-loss safety pauses are implemented and live on Vercel. Live camera WebXR optical/fiducial tracking inside physical venues requires on-site physical hardware testing and calibrated venue fiducials.
- **Public Cloud Edits Persistence:** In the static Vercel edition (`?static=1`), user-added POIs and metric scale adjustments persist locally in browser `localStorage` (with JSON export/import), rather than syncing to a shared remote backend database.

### Planned Features (Roadmap)
- Continuous live camera WebXR / visual relocalization pipeline for multi-room physical venue AR field testing.
- Multi-floor / vertical level transition graphs (connecting stairwells and elevators across stacked NavMesh layers).
- Optional collaborative cloud storage adapter for team-shared POIs on public deployments.

---

## System Architecture

SYMBIONEX-R uses a modular Python + Node.js reconstruction & spatial navigation engine locally, paired with a self-contained pure WebGL/WASM viewer bundle that runs identically on localhost and Vercel edge servers.

```mermaid
flowchart TB
    subgraph Client["Browser & Mobile Interfaces"]
        StudioUI["Local Web Studio (web/index.html)"]
        CloudUI["Public Cloud Showcase (deploy/vercel/index.html)"]
        PhoneUI["Wi-Fi Phone Capture (capture/web/index.html)"]
        Viewer["3D & Indoor Map Viewer (viewer/index.html)"]
        ARView["Mobile AR Companion (viewer/ar.html)"]
    end

    subgraph Server["Local Python Server & Desktop Layer"]
        WebSrv["StudioHTTPServer (web_app.py - ThreadingHTTPServer)"]
        QtApp["Desktop Workstation (app.py - PySide6)"]
        CaptureSrv["LAN HTTPS Capture Server (capture/server.py - Port 8443)"]
        StaticExp["Static Bundle Exporter (navigation/static_export.py)"]
    end

    subgraph Recon["Reconstruction Engine (core/)"]
        Planner["Adaptive Planner & Profiler (controller.py / profiler.py / cache.py)"]
        Extract["FFmpeg Frame & Blur Extractor (frames.py / photos.py)"]
        SfM["COLMAP 4.2.0 CUDA SfM + Retrieval (sfm.py / retrieval.py / quality_gate.py)"]
        MVS["OpenMVS 2.4.0 Mesh + UV Bake + Orient (mvs.py / mesh_clean.py / orient.py)"]
        GS["Brush 0.3.0 Tiled 3DGS Training (splat.py / tiles.py)"]
    end

    subgraph Nav["Spatial Navigation Engine (navigation/)"]
        FloorObs["Floor & Obstacle Extraction (floor.py / obstacles.py)"]
        RecastNode["Recast WASM NavMesh Builder (navmesh.py / recast_cli.mjs)"]
        MapPOI["2D Floor Map & Turn Routes (mapgen.py / pois.py / routes.py)"]
    end

    subgraph Artifacts["Filesystem Artifacts (No SQL Database)"]
        Disk["projects/scene_id/output and navigation"]
        Vercel["deploy/vercel/projects, scenes.json, viewer"]
    end

    StudioUI <-->|REST API| WebSrv
    PhoneUI -->|LAN HTTPS| CaptureSrv
    QtApp --> Recon
    WebSrv --> Recon
    WebSrv --> Nav

    Extract --> SfM --> MVS --> GS
    Planner -.-> Recon
    MVS --> FloorObs --> RecastNode --> MapPOI

    MVS --> Disk
    GS --> Disk
    MapPOI --> Disk

    Disk --> StaticExp --> Vercel
    Vercel --> CloudUI
    Disk --> Viewer
    Vercel --> Viewer
    Viewer -->|QR Handoff| ARView
```

For detailed API endpoints, pipeline stage telemetry schemas, and progressive readiness triggers, read **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

---

## Technology Stack

| Layer | Verified Technologies |
| --- | --- |
| **Frontend** | Vanilla HTML5, CSS3, ES2022 Modules (`viewer/navigation/*.js`, `web/`), Fuse.js `7.5.0`, `qrcode-generator 1.4.4`, self-hosted `@fontsource` fonts (`Space Grotesk`, `Inter`, `JetBrains Mono`) |
| **Backend & Desktop** | Python `3.10+`, `http.server.ThreadingHTTPServer` (`StudioHTTPServer`), `PySide6 >= 6.7` (Desktop GUI), `cryptography >= 42.0` (LAN TLS certificates) |
| **AI/ML & 3D Compute** | `COLMAP 4.2.0` (`CUDA` & `nocuda` SfM / PatchMatch), `OpenMVS 2.4.0` (dense reconstruction, mesh refinement, UV texturing), `Brush 0.3.0` (WGPU/Vulkan 3D Gaussian Splatting), `FFmpeg` (`-hwaccel cuda` / CPU), `NumPy >= 1.26`, `SciPy >= 1.11`, `Pillow >= 10.0` |
| **Data & Persistence** | Filesystem artifact storage (`projects/`, `captures/`, `projects/_cache/`), JSON metadata (`info.json`, `pois.json`, `scenes.json`), binary `navmesh.bin`, browser `localStorage` in static showcase *(no SQL/NoSQL database)* |
| **3D Visualization** | `Three.js 0.180.0` (`GLTFLoader`, `OBJLoader`, `MTLLoader`, `OrbitControls`, `FirstPersonControls`), `@sparkjsdev/spark 2.2.0` (`.spz` / `.ply` Gaussian Splatting), `KHR_mesh_quantization` binary `.glb` |
| **Navigation & APIs** | `@recast-navigation/{core,generators,three,wasm}` `0.44.0`, Browser Web Workers (`navmesh-worker.js`), Node.js `recast_cli.mjs`, local JSON REST API (`/api/jobs/*`, `/api/scenes/*`) |
| **Deployment** | Vercel Static Hosting (`deploy/vercel/vercel.json`, `Content-Security-Policy`, immutable WASM cache headers), `navigation/static_export.py` |
| **Development Tools** | `esbuild 0.25.0` (`viewer/vendor_src/build_vendor.mjs`), Python `unittest` (`75` automated tests), Playwright (live deployment verification) |

---

## Project Structure

```text
SYMBIONEX-R/
├── .github/workflows/ci.yml            # GitHub Actions CI workflow (Windows + Python + Node)
├── CONTRIBUTING.md                     # Developer guidelines, vendor builds & PR checklist
├── app.py                              # PySide6 desktop studio GUI & LAN capture host
├── web_app.py                          # ThreadingHTTPServer studio UI & REST API server
├── setup_tools.py                      # Windows x64 downloader for COLMAP, OpenMVS, Brush, FFmpeg
├── pyproject.toml / requirements.txt   # Package definition & verified Python dependencies
├── .env.example                        # Optional GPU/OpenBLAS runtime overrides (zero secrets needed)
├── Launch_SYMBIONEX_R.bat / _Web.bat   # Windows one-click desktop and web studio launchers
│
├── core/                               # 3D reconstruction & adaptive hardware engine
│   ├── pipeline.py                     # End-to-end orchestrator, progressive mesh triggers & telemetry
│   ├── controller.py / profiler.py     # Hardware-aware execution planner, ETAs & GPU stats
│   ├── cache.py / system.py / tools.py # Stage cache, Windows commit/pagefile guard, GPU env pinning
│   ├── frames.py / photos.py           # Keyframe extraction, sharpness filter & photo import
│   ├── sfm.py / retrieval.py           # COLMAP SfM, vocabulary/sequential matching & quality gates
│   ├── mvs.py / mesh_clean.py / bake.py# OpenMVS meshing, cleaning, texture baking
│   └── orient.py / splat.py / tiles.py # Ground alignment & tiled WGPU Brush 3DGS training
│
├── navigation/                         # Spatial intelligence, NavMesh & static exporter
│   ├── floor.py / obstacles.py         # Metric floor estimation & obstacle extraction
│   ├── navmesh.py / recast_cli.mjs     # Headless Recast/Detour WASM generation & island pruning
│   ├── mapgen.py / pois.py / routes.py # 2D floor map PNGs, POI CRUD & turn-by-turn routes
│   ├── storage.py                      # Navigation bundle ZIP import/export & metadata
│   └── static_export.py                # GLB quantization + SPZ splat packer for deploy/vercel
│
├── capture/                            # Wi-Fi guided mobile HTTPS capture subsystem
│   ├── server.py                       # Self-signed TLS capture server (port 8443)
│   └── web/index.html                  # Mobile capture overlay & batch uploader
│
├── web/                                # Local studio frontend (HTML/CSS/self-hosted WOFF2 fonts)
├── viewer/                             # Interactive 3D + 2D Map + AR Studio frontend
│   ├── index.html / ar.html / qr.html  # 3D Studio, Mobile AR Companion, QR handoff pages
│   ├── navigation/*.js                 # Detour worker, minimap, fullmap, Fuse.js search, overlays
│   ├── vendor/                         # Pre-built Three.js, Spark, Recast WASM, Fuse.js ESM bundles
│   └── vendor_src/                     # Dependency manifest & esbuild bundle script
│
├── deploy/vercel/                      # Production static bundle deployed to symbionex-r.vercel.app
│   ├── vercel.json / scenes.json       # Vercel routing/CSP headers & 12-scene catalog manifest
│   ├── index.html / viewer/            # Public Cloud Studio dashboard & static viewers
│   └── projects/                       # 12 published digital twin scenes (GLB, SPZ, NavMesh, POIs)
│
├── docs/                               # Technical guides & live Playwright screenshots
│   ├── assets/screenshots/             # Genuine 1920x1080 PNG captures from symbionex-r.vercel.app
│   ├── ARCHITECTURE.md / WORKFLOW.md   # Deep-dive system architecture & operational workflows
│   ├── INSTALLATION.md / CAPTURE_SOP.md# Local setup troubleshooting & field capture guidelines
│   └── DEPLOYMENT_AND_AR.md / ...      # Static AR handoff, NavMesh specs & benchmark notes
│
├── branding/                           # Visual identity, logos, favicons & brand guidelines
├── tests/                              # 75 unit & integration tests (core, navigation, capture, web)
├── LICENSE / NOTICE.md / AUTHORS.md    # MIT license, upstream video-3d-map & TECH AVERIX attribution
└── THIRD_PARTY_LICENSES.md             # Complete license inventory (BSL/BSD/MIT/Apache/GPL/AGPL binaries)
```

---

## Installation and Setup

For full setup, GPU troubleshooting, and firewall instructions, see **[docs/INSTALLATION.md](docs/INSTALLATION.md)**.

### 1. Prerequisites
- **OS:** Windows 10 / 11 (x64) for local reconstruction binaries
- **Python:** `3.10+`
- **Node.js:** `18+` (required for backend `recast_cli.mjs` NavMesh generation)
- **GPU (Recommended):** NVIDIA RTX GPU with updated CUDA & Vulkan drivers (`python setup_tools.py --no-cuda` supported for CPU-only SfM)

### 2. Clone & Install Python Dependencies

```powershell
git clone https://github.com/Sheikdharwish/SYMBIONEX-R.git
cd SYMBIONEX-R
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Download External Engines (`tools/`)

```powershell
# Default: Downloads COLMAP 4.2.0 CUDA, OpenMVS 2.4.0, Brush 0.3.0, FFmpeg
python setup_tools.py

# CPU-only fallback:
python setup_tools.py --no-cuda
```

> **Environment Variables:** Zero API keys or database credentials are required. See `.env.example` if you want to override automatic GPU pinning (`CUDA_VISIBLE_DEVICES`, `WGPU_BACKEND=vulkan`, `OPENBLAS_NUM_THREADS`).

### 4. Run Locally

```powershell
# Option A: Web Workstation Studio (Recommended)
python web_app.py --host 127.0.0.1 --port 8766
# Open http://127.0.0.1:8766/

# Option B: PySide6 Desktop App + Wi-Fi Phone Capture (:8443)
python app.py

# Option C: Windows one-click batch launcher
.\Launch_SYMBIONEX_R_Web.bat
```

### 5. Export Static Bundle for Public Vercel Hosting

```powershell
python -m navigation.static_export --scenes <scene_id_1> <scene_id_2> --out deploy/vercel --max-tex 2048
```

### 6. Verify with Test Suite

```powershell
python -m unittest discover -s tests -v
```

---

## Demonstration Video

Watch the end-to-end **SYMBIONEX-R ("TECH AVERIX")** walkthrough showing smartphone video capture, local GPU reconstruction, interactive 3D mesh + Gaussian Splat switching, POI search, and walkable indoor routing:

<div align="center">

<a href="https://youtu.be/WoXE1ixYiqo">
  <img src="https://i.ytimg.com/vi/WoXE1ixYiqo/hqdefault.jpg" alt="SYMBIONEX-R TECH AVERIX YouTube Demonstration" width="600" />
</a>

<br />

**[Watch Full Demonstration on YouTube](https://youtu.be/WoXE1ixYiqo)** · Direct Embed URL: `https://www.youtube.com/embed/WoXE1ixYiqo`

</div>

---

## Quality Presets & Measured Benchmarks

Evaluated locally on an **AMD Ryzen 7 260 (8c/16t) · 15.28 GB RAM · NVIDIA GeForce RTX 5050 Laptop GPU (8 GB VRAM)** (`performance_benchmarks.json`):

| Quality Preset | Keyframe Budget | SfM Max Res | Dense MVS Size | Splat Steps | Splat Res | Measured Behavior / Role |
| --- | --- | --- | --- | --- | --- | --- |
| **`ultra` (`Ultra-Fast (Quality Preserving)`)** | 60–220 frames (`2.2 fps`) | `1920 px` | `1280 px` (`refine=False`, max tex `8192`) | `15,000` | `1600 px` | Tuned quality-preserving speed preset for RTX GPUs (`~213.5 ms` Studio WASM NavMesh gen observed) |
| **`fast` (`Fast Preview`)** | 40–100 frames (`1.5 fps`) | `1280 px` | `960 px` (`refine=False`, max tex `4096`) | `7,000` | `1280 px` | Rapid draft preview & spatial boundary verification |
| **`normal` (`Balanced`)** | 80–300 frames (`2.0 fps`) | `1600 px` | `1280 px` (`refine=False`, max tex `8192`) | `15,000` | `1600 px` | Campus corridors (e.g., `CIT Campus`: `836,399 tris`, `87.125 m²` walkable area) |
| **`high` (`Original Max Quality`)** | 120–500 frames (`4.0 fps`) | `2400 px` | `1600 px` (`refine=True`, max tex `8192`) | `30,000` | `1920 px` | Highest mesh refinement (`RefineMesh`) and dense multi-material textures |

### Static Public Showcase & Measured Optimization Highlights
- **12 Published Reconstructed Scenes** (`deploy/vercel/`) totaling `176.68 MB` across `319` static files (`166.08 MB` scene payloads).
- **Stage Cache & Progressive Acceleration (`hd_10s` `ultra`):** Fresh hybrid run finishes progressive Mesh + NavMesh in `166.41 s` (`0.88 s` NavMesh build, `6.02 min` full hybrid); cached re-runs (`frames` + `sfm` + `fused`) deliver inspectable 3D Mesh + NavMesh in **`14.37 s`** (`-91.4%`).
- **Web Payload Reduction:** `college_cit_20261130-182125` compresses from `106.7 MB` (`106,713,824` bytes) source `.obj` down to `30.8 MB` (`30,830,436` bytes) quantized `.glb` (`-71.1%`) with `KHR_mesh_quantization` and `2048 px` max textures.
- **Browser Pathfinding Speed:** Detour WASM route queries run in client Web Workers (e.g., `3.4 ms` verified route query and `165 fps` rendering on desktop Studio capture).

<details>
<summary>Inspect all 12 live published scenes on symbionex-r.vercel.app (from deploy/vercel/scenes.json)</summary>

| Scene Name | Preset | Triangles | Registered | Walkable Area | POIs | Bundle | Formats | Launch |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| CIT Campus — Main Corridor & Register Office | `Normal` | `836,399` | `300/300` | `87.125 m²` | `2` | `29.51 MB` | `GLB`, `NavMesh` | [Open](https://symbionex-r.vercel.app/viewer/index.html?model=/projects/college_cit_20261130-182125/output/model.glb&scene=college_cit_20261130-182125&static=1) |
| CIT Block Corridor — Room 418 & Lift | `Ultra` | `478,480` | `162/167` | `10.479 m²` | `4` | `24.15 MB` | `GLB`, `SPZ`, `NavMesh` | [Open](https://symbionex-r.vercel.app/viewer/index.html?model=/projects/test_1_20261130-174247/output/splat.spz&scene=test_1_20261130-174247&static=1) |
| TECH AVERIX AR Capture Showcase | `Ultra` | `8,919` | `179/179` | — | `0` | `8.45 MB` | `GLB`, `SPZ` | [Open](https://symbionex-r.vercel.app/viewer/index.html?model=/projects/AR_Navigation_TECH_AVERIX_20261130-165644/output/splat.spz&scene=AR_Navigation_TECH_AVERIX_20261130-165644&static=1) |
| Indoor Hall & Passage | `Ultra` | `157,590` | `74/132` | `96.514 m²` | `0` | `10.22 MB` | `GLB`, `SPZ`, `NavMesh` | [Open](https://symbionex-r.vercel.app/viewer/index.html?model=/projects/WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261130-164116/output/splat.spz&scene=WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261130-164116&static=1) |
| Indoor Walkway & Kit Zone | `Fast` | `133,538` | `43/47` | `17.015 m²` | `2` | `5.34 MB` | `GLB`, `SPZ`, `NavMesh` | [Open](https://symbionex-r.vercel.app/viewer/index.html?model=/projects/WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261130-114333/output/splat.spz&scene=WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261130-114333&static=1) |
| Indoor Walkway Scan | `Normal` | `212,122` | `74/80` | `6.382 m²` | `2` | `7.54 MB` | `GLB`, `NavMesh` | [Open](https://symbionex-r.vercel.app/viewer/index.html?model=/projects/WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261129-174529/output/model.glb&scene=WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261129-174529&static=1) |
| Large Hall & Corridor | `High` | `481,180` | `133/239` | `114.476 m²` | `0` | `19.95 MB` | `GLB`, `SPZ`, `NavMesh` | [Open](https://symbionex-r.vercel.app/viewer/index.html?model=/projects/WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261129-214829/output/splat.spz&scene=WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261129-214829&static=1) |
| Indoor Hall Reconstruction | `Normal` | `270,608` | `67/120` | `62.380 m²` | `0` | `9.70 MB` | `GLB`, `NavMesh` | [Open](https://symbionex-r.vercel.app/viewer/index.html?model=/projects/WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261129-184403/output/model.glb&scene=WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261129-184403&static=1) |
| Long Indoor Wing | `Fast` | `488,896` | `60/83` | `90.086 m²` | `0` | `17.49 MB` | `GLB`, `NavMesh` | [Open](https://symbionex-r.vercel.app/viewer/index.html?model=/projects/WhatsApp_Video_2026-11-29_at_3_05_58_PM_20261129-175611/output/model.glb&scene=WhatsApp_Video_2026-11-29_at_3_05_58_PM_20261129-175611&static=1) |
| Corridor Multi-Material Scan | `High` | `595,817` | `114/125` | `22.625 m²` | `0` | `22.45 MB` | `GLB`, `SPZ`, `NavMesh` | [Open](https://symbionex-r.vercel.app/viewer/index.html?model=/projects/WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261130-002355/output/splat.spz&scene=WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261130-002355&static=1) |
| Corridor Hybrid Scan | `Normal` | `172,822` | `72/80` | `3.953 m²` | `0` | `8.03 MB` | `GLB`, `SPZ`, `NavMesh` | [Open](https://symbionex-r.vercel.app/viewer/index.html?model=/projects/WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261129-225810/output/splat.spz&scene=WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261129-225810&static=1) |
| Multi-View Photo Batch (Path 1 & 2) | `Normal` | `87,053` | `17/17` | `3.843 m²` | `2` | `3.25 MB` | `GLB`, `NavMesh` | [Open](https://symbionex-r.vercel.app/viewer/index.html?model=/projects/20261129-150649-1ce1fd_20261129-150650/output/model.glb&scene=20261129-150649-1ce1fd_20261129-150650&static=1) |

</details>

---

## Documentation Index

| Document | Scope |
| --- | --- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Dual-environment architecture, Mermaid diagrams, REST API contracts & artifact schemas |
| [docs/INSTALLATION.md](docs/INSTALLATION.md) | Prerequisites, `setup_tools.py` binary setup, vendor builds & troubleshooting |
| [docs/WORKFLOW.md](docs/WORKFLOW.md) | Step-by-step usage for Local Studio, Phone Wi-Fi Capture, NavMesh, AR & Vercel export |
| [docs/CAPTURE_SOP.md](docs/CAPTURE_SOP.md) | Field camera trajectory, lighting, loop closure & frame overlap standard operating procedure |
| [docs/SPATIAL_NAVIGATION.md](docs/SPATIAL_NAVIGATION.md) | Coordinate alignment, Recast NavMesh tuning, POI search & turn-by-turn routing details |
| [docs/DEPLOYMENT_AND_AR.md](docs/DEPLOYMENT_AND_AR.md) | Static Vercel deployment security headers, QR handoff & Mobile AR marker frame behavior |
| [docs/PERFORMANCE_BENCHMARKS.md](docs/PERFORMANCE_BENCHMARKS.md) | Recorded GPU reconstruction benchmarks & static asset compression savings |
| [docs/COMPETITION_SUBMISSION.md](docs/COMPETITION_SUBMISSION.md) | Competition summary for Namma Space Techfest 2026–27 (IIT Bombay) |

---

## Contributing

Contributions improving photogrammetry robustness, multi-floor spatial routing, or WebXR localization are welcome! Read **[CONTRIBUTING.md](CONTRIBUTING.md)** for full instructions on development setup, testing, and regenerating frontend vendor bundles:

1. Fork this repository and create a dedicated feature branch.
2. Run existing unit checks (`python -m unittest discover -s tests -v`) before opening a pull request.
3. Preserve upstream copyright notices in [LICENSE](LICENSE), [NOTICE.md](NOTICE.md), and [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

---

## License & Acknowledgments

- **License:** Distributed under the [MIT License](LICENSE).
- **Upstream Foundation:** Built upon [`yahyio/video-3d-map`](https://github.com/yahyio/video-3d-map) (MIT License — see [NOTICE.md](NOTICE.md)).
- **Team & Attribution:** Extended by **TECH AVERIX** (Chennai Institute of Technology) — see [AUTHORS.md](AUTHORS.md).
- **Third-Party Engines:** Bundles MIT/Apache-2.0 JS libraries under `viewer/vendor/LICENSES/` and orchestrates external upstream tools (`COLMAP`, `OpenMVS` AGPL-3.0, `Brush` Apache-2.0, `FFmpeg` GPL) as isolated local subprocesses — see [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for complete terms.
