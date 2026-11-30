<p align="center">
  <img src="branding/logo-full.jpg" alt="SYMBIONEX-R — AI-Catalyzed Spatial Intelligence & Extended Reality Ecosystem" width="460">
</p>

# SYMBIONEX-R

**AI-Catalyzed Spatial Intelligence & Extended Reality Ecosystem**  
*Reconstruct Reality. Navigate Beyond.*

Developed and extended by **TECH AVERIX** (Chennai Institute of Technology, Chennai) for **Namma Space — Techfest 2026–27, IIT Bombay**.  
Built upon open-source photogrammetry, Gaussian Splatting, WebGL visualization, and Recast/Detour spatial navigation (see [Open-Source Acknowledgments](#18-open-source-acknowledgments--licensing) and [`NOTICE.md`](NOTICE.md)).

- **Live Public Web Showcase (Vercel):** **https://symbionex-r.vercel.app**
- **Source Repository (GitHub):** **https://github.com/Sheikdharwish/SYMBIONEX-R**

---

### Two Operating Environments

| Environment | Purpose | Where It Runs |
| --- | --- | --- |
| **Local Full Workstation (`python web_app.py`)** | Full smartphone video/photo upload, CUDA COLMAP SfM & PatchMatch Dense, OpenMVS meshing, Brush Gaussian Splatting, NavMesh generation, persistent disk POIs, map export, and Wi-Fi phone capture (`8443`) | Windows RTX Workstation (`http://127.0.0.1:8766/`) |
| **Public Web Showcase (`https://symbionex-r.vercel.app`)** | Unauthenticated judge/visitor interactive access to authorized reconstructed 3D scenes (`deploy/vercel/`), Three.js GLB/Mesh & Spark Splat viewer, browser-side Recast & Detour WASM pathfinding, Fuse.js spatial POI search, indoor floor map, Walk Nav, and Static AR Companion | Vercel Edge CDN (`Root Directory: deploy/vercel`, browser-only WASM) |

> **Honest Scope:** The public Vercel deployment executes 3D rendering, POI search, and Recast Detour routing entirely inside your browser via WebAssembly using exported scene bundles—**it does not execute native CUDA video reconstruction online** (new uploads/reconstructions run on the local GPU workstation or a separately hosted GPU worker backend; see [`docs/DEPLOYMENT_AND_AR.md`](docs/DEPLOYMENT_AND_AR.md)).

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Problem Statement & Solution](#2-problem-statement--solution)
3. [Major Implemented Capabilities](#3-major-implemented-capabilities)
4. [System Architecture](#4-system-architecture)
5. [End-to-End Reconstruction & Spatial Navigation Workflows](#5-end-to-end-reconstruction--spatial-navigation-workflows)
6. [Technology Stack](#6-technology-stack)  
7. [Hardware Requirements](#7-hardware-requirements)
8. [Installation & Setup](#8-installation--setup)
9. [Running SYMBIONEX-R](#9-running-symbionex-r)
10. [Reconstruction Quality Presets](#10-reconstruction-quality-presets)
11. [POI Management, Search, Indoor Mapping & Desktop Navigation](#11-poi-management-search-indoor-mapping--desktop-navigation)
12. [Mobile AR Companion & Static Public Deployment](#12-mobile-ar-companion--static-public-deployment)
13. [Project Directory Structure](#13-project-directory-structure)
14. [Measured Performance Benchmarks](#14-measured-performance-benchmarks)
15. [Testing & Integrity Verification](#15-testing--integrity-verification)
16. [Known Limitations & Roadmap](#16-known-limitations--roadmap)
17. [Team Information & Competition Scope](#17-team-information--competition-scope)
18. [Open-Source Acknowledgments & Licensing](#18-open-source-acknowledgments--licensing)

---

## 1. Project Overview

**SYMBIONEX-R** converts ordinary smartphone videos and multi-image photo batches of real indoor spaces into metric-scaled, upright interactive 3D digital twins—combining textured OBJ triangle geometry (`model.obj`), 3D Gaussian Splats (`splat.ply`), automatic Recast/Detour Navigation Meshes (`navmesh.bin`), persistent Points of Interest (`pois.json`), automatic 2D floor maps (`floor_map.png`), obstacle-aware pathfinding, and standalone static export—entirely locally on a Windows workstation without cloud uploads.

---

## 2. Problem Statement & Solution

- **Problem:** Non-technical users capturing indoor spaces with smartphones face complex multi-tool photogrammetry workflows, multi-hour processing times on consumer laptops, unoriented raw meshes unsuitable for walking, and zero built-in spatial search or walkable floor routing.
- **SYMBIONEX-R Solution:** Unifies **video/photo capture → GPU camera pose estimation → dense meshing + Gaussian Splatting → metric upright orientation → Recast NavMesh + 2D floor map + Fuse.js POI search + collision-aware 3D navigation** behind one industrial-grade local Studio UI (`http://127.0.0.1:8766/`) and desktop shell, accelerated via motion-aware keyframing, stage caching, and compact GPU splat planning.

---

## 3. Major Implemented Capabilities

- **Local Video & Photo 3D Reconstruction (`core/`):** Accepts single smartphone videos (`.mp4`, `.mov`, `.m4v`, `.avi`, `.mkv`, `.webm`) or `8+` photographs (`.jpg`, `.jpeg`, `.png`, `.webp`) and builds `model.obj` + `splat.ply` + optional `geometry/primitives.obj`.
- **Ultra-Fast Quality-Preserving Engine (`core/controller.py`, `core/cache.py`, `core/frames.py`, `core/tiles.py`):** Motion-aware keyframe selection with SfM fragmentation recovery, `14`-thread `NORMAL_PRIORITY_CLASS` CPU scheduling (`dedicated` mode) alongside `responsive` mode, compact Brush tile planning preventing 12-tile splitting overhead, and `mtime`-independent stage caching (`frames`, `sfm`, `fused`).
- **Progressive Nav-Ready Mesh Delivery:** Automatically constructs the Recast NavMesh immediately when `model.obj` is ready and opens interactive navigation in the browser while Gaussian Splat training completes in the background.
- **Automatic Recast & Detour NavMesh (`navigation/`):** Derives floor walkability from `model.obj` (`navmesh.bin`, `navigation_metadata.json`), filtering ceilings and elevated furniture surfaces cleanly.
- **Persistent POIs & Fuzzy Spatial Search (`navigation/pois.py`, `viewer/navigation/poi-search.js`):** Raycast-placed 3D POI pins (working in both Mesh and Gaussian Splat viewer modes) with separate visual anchor vs. walkable destination point (`pois.json`), searched offline via Fuse.js (`7.5.0`).
- **Automatic Indoor Floor Mapping & Minimap (`navigation/mapgen.py`, `viewer/navigation/minimap.js`, `fullmap.js`):** Renders top-down metric `floor_map.png` and `occupancy_grid.json` with a live heading/position minimap and expandable full-screen map picker.
- **Collision-Aware Navigation & Guidance (`viewer/navigation/`):** Constrained pedestrian movement (`moveAlongSurface`), gold turn-by-turn floor path rendering, dynamic off-route recalculation, and optional interactive metric scale calibration.
- **Mobile AR Companion (`viewer/ar.html`):** Shared scene navigation API (`/api/scenes/<id>/ar`) with camera feed HUD, QR venue pairing (`viewer/qr.html`), reference image-marker alignment, and tracking-loss safety pause *(code implemented; pending physical smartphone venue validation)*.
- **Static Public Deployment (`navigation/static_export.py`):** Packages any reconstructed scene + NavMesh + POIs + vendor viewer assets into a standalone static web folder (`dist_public/`).

---

## 4. System Architecture

```mermaid
flowchart LR
    A["Smartphone Video / Photos / Wi-Fi Capture"] --> B["Keyframes & Quality Gate (FFmpeg NVDEC + core/frames.py)"]
    B --> C["COLMAP 4.2.0 CUDA SfM (SIFT + TF-IDF BoW + Global/Incremental)"]
    C --> D["CUDA PatchMatch Stereo + OpenMVS 2.4.0 Mesh & 8K Texture"]
    C --> E["Brush 0.3.0 Vulkan 3D Gaussian Splatting (core/tiles.py)"]
    D --> F["Metric Upright Alignment (core/orient.py)"]
    F --> G["Recast & Detour WASM NavMesh + Floor Map + POIs (navigation/)"]
    E --> H["SYMBIONEX-R Studio & Three.js/Spark Viewport (web/ & viewer/)"]
    G --> H
    G --> I["Static Deployment Exporter (navigation.static_export)"]
    G --> J["Mobile AR Companion (viewer/ar.html)"]
```

---

## 5. End-to-End Reconstruction & Spatial Navigation Workflows

### Reconstruction Pipeline (`core/pipeline.py`)
1. **Stage Cache & Keyframing (`core/cache.py`, `core/frames.py`):** Fingerprints raw input bytes (ignoring `mtime`), decodes candidates via FFmpeg (`6 fps`, CUDA NVDEC when present), selects sharp high-parallax keyframes while skipping static pauses/blur, and automatically falls back to uniform frame recovery if SfM coverage fragments.
2. **Camera Pose Solving (`core/sfm.py`, `core/retrieval.py`):** GPU SIFT extraction (`12,288` features), exhaustive matching (`<= 120` frames) or SIFT TF-IDF BoW pair retrieval (`> 120` frames), focal calibration (`view_graph_calibrator`), `global_mapper` (with incremental fallback), orientation alignment, and `image_undistorter`.
3. **Dense Stereo & Textured Mesh (`core/mvs.py`, `core/mesh_clean.py`):** CUDA `patch_match_stereo` + `stereo_fusion` → OpenMVS `InterfaceCOLMAP` → `ReconstructMesh` (plus `--reduce-memory 0 --scales 2` `RefineMesh` in `high`) → floating fragment cleanup → `TextureMesh` (`model.obj`, `.mtl`, `.jpg`).
4. **Metric Alignment & Progressive NavMesh (`core/orient.py`, `navigation/storage.py`):** Levels floor (`y = 0`), aligns dominant walls, scales metrics from user **Camera height** (`1.5 m` walking default), generates `navigation/navmesh.bin` + `floor_map.png`, and signals `mesh_ready` to the UI.
5. **Tiled 3D Gaussian Splat (`core/tiles.py`, `core/splat.py`):** Checks live free RAM/commit budget (`MIN_FREE_COMMIT_GB = 2.6`), uses `select_tile_plan()` to keep splats in `1–2` seam-free tiles under `16 GB` laptop memory constraints, and writes `output/splat.ply` + `splat_frame.json`.

### Spatial Navigation Workflow (`navigation/` & `viewer/navigation/`)
1. Load `navmesh.bin`, `floor_regions.json`, `obstacles.json`, and `pois.json` for a scene (`GET /api/scenes/<id>/navigation`).
2. Search or click a POI destination (exact/fuzzy match via Fuse.js) or click directly on the floor/minimap.
3. Compute a constrained floor path (`POST /api/scenes/<id>/route` or in-browser Detour `NavMeshQuery`) and walk in collision-aware **Walk Nav** mode (`WASD` / mouse look).

---

## 6. Technology Stack

| Layer | Technologies Used |
| --- | --- |
| **Backend & Orchestration** | Python `3.11+`, `http.server.ThreadingHTTPServer`, `PySide6`, `NumPy`, `SciPy`, `Pillow`, `cryptography` |
| **3D Reconstruction Engines** | COLMAP `4.2.0` (CUDA SIFT + PatchMatch Stereo), OpenMVS `2.4.0` (CPU meshing/texturing), Brush `0.3.0` (WGPU/Vulkan 3DGS), FFmpeg (NVDEC/CPU) |
| **3D Rendering & Web UI** | Three.js `0.180.0`, Spark `2.2.0`, HTML5 / CSS3 (`Space Grotesk`, `Inter`, `JetBrains Mono` self-hosted WOFF2) |
| **Spatial Navigation & Search** | `@recast-navigation/*` `0.44.0` (Recast & Detour WASM), Fuse.js `7.5.0`, `qrcode-generator` `1.4.4`, WebXR / Mobile AR companion (`viewer/ar.html`) |

---

## 7. Hardware Requirements

- **OS:** Windows 10 / 11 x64 (bundled prebuilt COLMAP, OpenMVS, Brush, and FFmpeg releases in `setup_tools.py` target Win64).
- **Python:** Python `3.10+` (verified on Python `3.11.9`).
- **Node.js *(optional)*:** Node `20+` (verified on Node v24; required only for headless Recast NavMesh generation from CLI/Python tests or rebuilding `viewer/vendor/`).
- **RAM & Storage:** `16 GB` RAM recommended (verified on `15.28 GB` RAM with `>= 2.6 GB` committable floor), NVMe SSD with `>= 10–25 GB` free workspace headroom.
- **GPU:** NVIDIA RTX GPU recommended for CUDA SfM + PatchMatch Stereo (`8 GB` VRAM RTX 5050 Laptop GPU verified; CPU fallback exists when CUDA is unavailable; Brush runs via Vulkan).

---

## 8. Installation & Setup

```bash
# 1. Install Python dependencies
pip install -r requirements.txt

# 2. Download external reconstruction engines into tools/ (COLMAP, OpenMVS, Brush, FFmpeg)
python setup_tools.py
```

- Pass `--no-cuda` on machines without an NVIDIA GPU, or `--force` to re-download engines cleanly.
- Prebuilt frontend runtime bundles (`three`, `spark`, `recast`, `fuse`, `qrcode`) already live offline in `viewer/vendor/`. To regenerate them from `viewer/vendor_src/`:
  ```bash
  cd viewer/vendor_src && npm install && node build_vendor.mjs
  ```

---

## 9. Running SYMBIONEX-R

### Local Spatial Intelligence Web Studio (Recommended)
```bash
# Launcher (opens http://127.0.0.1:8766/)
Launch_SYMBIONEX_R_Web.bat

# Or launch directly via Python (supports --host and --port; default port 8765)
python web_app.py --host 127.0.0.1 --port 8766
```

### Windows Desktop GUI & Phone Capture Pairing
```bash
# Branded desktop launcher (or legacy Baslat.bat)
Launch_SYMBIONEX_R.bat

# Or via Python CLI
python app.py [optional_video_path]
```
- **Guided Wi-Fi Phone Capture (`capture/server.py`):** Launchable from the desktop app (**Capture with Phone**), running HTTPS on port `8443` with a local self-signed TLS certificate (`captures/.cert/`) and guided 24-sector QR mobile capture (`viewer/qr.html`, `capture/web/index.html`).

### User Workflow
1. **01 Import Capture:** Drag & drop 1 smartphone video or `8+` photos into the drop zone.
2. **02–04 Configure:** Choose **Textured Mesh** (`model.obj`) / **Gaussian Splat** (`splat.ply`), select a **Quality** preset (`Ultra-Fast` recommended), pick **Dedicated Mode** (`14` threads) or **Responsive PC** (`8` threads), and keep **Reuse cache** + **Open Mesh before Splat finishes** enabled.
3. **Generate & Explore:** Click **Generate 3D Environment**. As soon as `model.obj` + `navmesh.bin` complete, click **Open Nav-Ready 3D Now** (or auto-open) to walk and label POIs while Brush finishes the splat.

---

## 10. Reconstruction Quality Presets

Defined in [`core/pipeline.py`](core/pipeline.py):

| Preset | Label | Frame Budget | SfM Max Side | Dense Stereo / MVS | Gaussian Splat Target |
| --- | --- | --- | --- | --- | --- |
| **`ultra`** | Ultra-Fast (Quality Preserving) | `2.2` fps (`60–220`) motion-aware | `1920 px` | `1440`/`1280 px`, `4` iters, `12` samples, `8` src, `Refine` off, `8192` tex | `1600`/`1280 px`, `15k` max steps |
| **`normal`** | Balanced | `2.0` fps (`80–300`) | `1600 px` | `1280 px`, `Refine` off, `8192` tex | `1600 px`, `15k` max steps |
| **`high`** | Original Max Quality | `4.0` fps (`120–500`) | `2400 px` | `1600 px`, `5` iters, `15` samples, `RefineMesh` on (`1200 px`), `8192` tex | `1920 px`, `30k` max steps |
| **`fast`** | Fast Preview | `1.5` fps (`40–100`) | `1280 px` | `960 px`, `Refine` off, `4096` tex | `1280 px`, `7k` max steps |

---

## 11. POI Management, Search, Indoor Mapping & Desktop Navigation

- **POI Authoring (`viewer/navigation/poi-search.js`, `navigation/pois.py`):** Double-click or use **Add POI** in Studio mode to raycast surfaces (including splat proxy meshes), assign categories (`room`, `furniture`, `door`, `landmark`, `custom`), inspect visual vs. snapped walkable coordinates, and persist changes to `projects/<scene>/navigation/pois.json`.
- **Fuzzy Search:** Instant client-side Fuse.js search filters POIs by name, aliases, category, and descriptions.
- **Indoor Mapping (`navigation/mapgen.py`):** Projects `navmesh.bin` floor geometry and pedestrian-level slices into `floor_map.png` + `occupancy_grid.json`, driving both the corner **Live Floor Map** minimap and interactive **Indoor Map** modal (`M` / top bar).
- **Navigation Modes:** Toggle `Orbit`, `Explore` (`F` free-fly), `Walk Nav` (`F` constrained to NavMesh via Detour), wireframe (`T`), grid (`G`), recenter (`R`), or click any POI → **Navigate Here** for turn-by-turn floor guidance.

---

## 12. Mobile AR Companion & Static Public Deployment (Vercel)

- **Live Production Demo:** **https://symbionex-r.vercel.app** (`deploy/vercel/` published from `main`).
- **Mobile AR Companion (`viewer/ar.html`):** Works both against the local Python API (`/api/scenes/<id>/ar`) and purely in-browser via `?static=1` using client-side Recast WASM routing, shared `pois.json` / `ar_markers.json`, indoor map overlay, compass orientation hook, and tracking-loss pause guard. **Validation status:** verified via API and headless Chrome tests; physical smartphone camera tracking in real indoor venues remains pending field testing.
- **Static Public Exporter (`navigation/static_export.py`):** Packages authorized scenes into a self-contained static site (`deploy/vercel/` — currently **12 team-captured public scenes**, `176.68 MB` across `319` files, max single asset `29.40 MiB`) with zero runtime Python/GPU dependencies: converting large Wavefront OBJs into quantized binary `.glb` (`KHR_mesh_quantization`, `max_tex_dim=2048`) and compressing Gaussian Splat `.ply` files into `.spz` via Spark WASM alongside `navmesh.bin`, sanitized `info.json`, `pois.json`, `scenes.json`, `vercel.json`, `branding/`, `licenses/`, and a filterable Public Cloud Workstation dashboard without altering original `projects/` files:
  ```bash
  # Publish multiple authorized scenes with quantized GLB + SPZ optimization
  python -m navigation.static_export --scenes college_cit_20261130-182125 test_1_20261130-174247 --out deploy/vercel

  # Legacy single-scene syntax (backward compatible)
  python -m navigation.static_export <scene_id> dist_public
  ```
- **Visitor POI Behaviour in Static Mode:** Published POIs load read-only from JSON; visitor POI edits in public mode persist strictly inside the visitor's browser `localStorage` and do not modify the shared GitHub repository.
- See [`docs/DEPLOYMENT_AND_AR.md`](docs/DEPLOYMENT_AND_AR.md) and [`SYMBIONEX_R_DEPLOYMENT_REPORT.md`](SYMBIONEX_R_DEPLOYMENT_REPORT.md) for Vercel setup and optional cloud GPU reconstruction architecture.

---

## 13. Project Directory Structure

```text
SYMBIONEX-R/
├── branding/                  # Official SYMBIONEX-R logo assets, favicons & brand guidelines
├── capture/                   # Local HTTPS Wi-Fi phone capture server & scan guide UI
├── core/                      # Reconstruction pipeline, controller, caching, quality gate, SfM, MVS, Brush tiling
├── deploy/vercel/             # Self-contained Vercel static deployment root (authorized public showcase + GLB + WASM)
├── docs/                      # Architecture, capture SOP, navigation, benchmarks, deployment & competition docs
├── navigation/                # Recast/Detour NavMesh builder, 2D floor map gen, POIs, routing, static export
├── tests/                     # 71 automated unit & contract tests + synthetic & export fixtures
├── tools/                     # Downloaded Win64 COLMAP, OpenMVS, Brush & FFmpeg executables (gitignored)
├── viewer/                    # Three.js + Spark 3D Studio, GLTFLoader, Recast Navigation JS/WASM modules, AR companion, QR page
├── web/                       # Redesigned Obsidian & Gold workstation UI, local WOFF2 fonts & logo emblem
├── app.py                     # PySide6 Windows desktop GUI
├── web_app.py                 # Local HTTP API, progressive job manager & static studio host
├── setup_tools.py             # External engine downloader with Brush SHA-256 verification
├── Launch_SYMBIONEX_R.bat     # Branded desktop launcher (relative path safe)
├── Launch_SYMBIONEX_R_Web.bat # Branded Web Studio launcher (http://127.0.0.1:8766/)
├── Baslat.bat                 # Legacy upstream launcher retained for backward compatibility
├── pyproject.toml             # Standardized Python project metadata (`symbionex-r`)
├── requirements.txt           # Core Python dependencies
├── README.md                  # Primary product documentation
├── SYMBIONEX_R_DEPLOYMENT_REPORT.md # Measured GitHub & Vercel deployment audit report
├── LICENSE                    # Preserved upstream MIT license
├── THIRD_PARTY_LICENSES.md    # Complete third-party dependency & tool licenses
├── NOTICE.md                  # Provenance & TECH AVERIX extension disclosures
├── AUTHORS.md                 # Team TECH AVERIX & upstream author acknowledgments
└── CHANGELOG.md               # Milestone & release history
```

---

## 14. Measured Performance Benchmarks

All benchmarks measured empirically on **AMD Ryzen 7 260 (8c/16t) · 15.28 GB RAM · NVIDIA GeForce RTX 5050 Laptop GPU (8,151 MiB VRAM)** and summarized in [`docs/PERFORMANCE_BENCHMARKS.md`](docs/PERFORMANCE_BENCHMARKS.md):

| Capture | Baseline (`high`) | Optimized **`ultra`** Fresh | Nav-Ready Mesh Time | Speedup (Mesh / Total) | NavMesh Verification |
| --- | ---: | ---: | ---: | --- | --- |
| **31.1s HD** (`2560×1440`) | `100.2 min` (`6,012s`) | **`10.74 min`** (`644.54s`) | **`7.76 min`** (`465.65s`) | **`12.91×` Mesh · `9.33×` Full** | `22.444 m²` walkable · `15.38m` route OK |
| **59.9s Indoor** (`478×850`) | `39.6 min` (`2,376s`) | **`7.40 min`** (`444.14s`) | **`3.87 min`** (`232.08s`) | **`10.24×` Mesh · `5.35×` Full** | `33.445 m²` walkable · `6.75m` route OK |
| **10.0s HD** (`hd_10s.mp4`, Fresh) | `10.9 min` (`655.85s`, MVS-only) | **`6.02 min`** (`361.00s`, Full Hybrid) | **`2.77 min`** (`166.41s`) | **`3.94×` vs MVS baseline** | `7.145 m²` walkable · `6.05m` route OK |
| **10.0s HD** (`hd_10s_copy.mp4`, Cached Re-upload) | `10.9 min` (`655.85s`) | **`3.73 min`** (`224.07s`) | **`14.37s`** | **`45.64×` vs baseline** (`11.58×` vs cold) | Exact `171,583` tris & `7.145 m²` preserved |

---

## 15. Testing & Integrity Verification

```bash
python -m unittest discover -s tests -v
```
- Verified **`71 / 71` automated tests** across `test_capture.py`, `test_core.py`, `test_navigation.py`, `test_optimization.py`, `test_static_export.py`, `test_web_app.py`, and `test_web_frontend.py`.
- Cross-browser UI and live unauthenticated 12-scene Vercel deployment (`https://symbionex-r.vercel.app`) verified in headless Google Chrome and Microsoft Edge Playwright (`0` console errors, `0` HTTP `>= 400` responses, `0` localhost requests, `0` mobile overflow).

---

## 16. Known Limitations & Roadmap

- **Bundled COLMAP Ceres Solver:** Upstream Windows COLMAP `4.2.0` binary ships without CUDA/cuDSS Ceres support, so `global_mapper` bundle adjustment runs on CPU while SIFT and PatchMatch Stereo run on CUDA.
- **OpenMVS CPU-Only Binaries:** OpenMVS `2.4.0` executes meshing and texturing on CPU; mitigated via 14-thread scheduling and `--reduce-memory 0 --scales 2`.
- **Mobile AR Physical Venue Validation:** Live AR tracking on physical smartphones in reconstructed venues remains to be field-validated.
- **Roadmapped Extensions:** Live multi-user waypoint sync, multi-floor stairwell transitions, and server-side semantic object tagging.

---

## 17. Team Information & Competition Scope

- **Development Team:** **TECH AVERIX**
- **Institution:** Chennai Institute of Technology, Chennai
- **Competition:** **Namma Space — Techfest 2026–27, IIT Bombay**

---

## 18. Open-Source Acknowledgments & Licensing

SYMBIONEX-R is developed and extended by **TECH AVERIX**, building upon [`yahyio/video-3d-map`](https://github.com/yahyio/video-3d-map) (MIT) and open-source reconstruction, visualization, and navigation software including **COLMAP** (BSD), **OpenMVS** (AGPL-3.0), **Brush** (Apache-2.0), **FFmpeg** (GPL), **Three.js** (MIT), **Spark** (MIT), **recast-navigation-js** / **Recast & Detour** (MIT / Zlib), **Fuse.js** (Apache-2.0), and **qrcode-generator** (MIT). Original third-party software remains subject to its respective copyright and licensing terms.

See [`LICENSE`](LICENSE), [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md), [`NOTICE.md`](NOTICE.md), and [`AUTHORS.md`](AUTHORS.md).
