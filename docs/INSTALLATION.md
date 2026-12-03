# Installation & Setup Guide — SYMBIONEX-R

This guide covers installing and running **SYMBIONEX-R** on a local Windows workstation (for full 3D video/photo reconstruction, desktop/web studio execution, and NavMesh generation) as well as exporting scenes to the static Vercel web showcase.

> **Important Environment Distinction**
> - **Local Workstation (`python web_app.py` / `python app.py`):** Runs full end-to-end 3D reconstruction (`FFmpeg` -> `COLMAP` -> `OpenMVS` -> `Brush` -> `Recast NavMesh`) on local hardware.
> - **Public Cloud Edition (`https://symbionex-r.vercel.app`):** Pure static deployment (`deploy/vercel/`) serving pre-reconstructed scenes (`.glb`, `.spz`, `navmesh.bin`, `pois.json`, `floor_map.png`) directly in the browser via Three.js, Spark, and WebAssembly Detour. No Python backend or GPU is needed to browse it.

---

## 1. Prerequisites

### Required for Local Workstation
- **Operating System:** Windows 10 or Windows 11 (x64) — external prebuilt reconstruction binaries fetched by `setup_tools.py` target Windows x64 (`win64`).
- **Python:** Python `3.10+` (`>=3.10` declared in `pyproject.toml`, verified on Python 3.11).
- **Node.js:** Node.js `18+` (required for backend `recast_cli.mjs` NavMesh generation via `subprocess`, and for rebuilding `viewer/vendor/` from `viewer/vendor_src/`).
- **Disk Space:** Allocate at least **5–10 GB free SSD space** for external `tools/` binaries, intermediate reconstruction caches, and reconstructed project assets, plus adequate Windows pagefile headroom (`core/system.py` enforces commit/disk safety checks before heavy stages).

### Recommended Hardware
- **GPU (Strongly Recommended):** NVIDIA CUDA-capable GPU (e.g., RTX series with CUDA + Vulkan drivers) for GPU-accelerated COLMAP SfM / PatchMatch dense stereo (`COLMAP 4.2.0 CUDA`), NVDEC FFmpeg decoding, and WGPU/Vulkan 3D Gaussian Splatting (`Brush 0.3.0`).
- **CPU Fallback:** Supported via `python setup_tools.py --no-cuda` for COLMAP CPU mode when NVIDIA CUDA is unavailable (significantly slower).

---

## 2. Repository Setup

```powershell
git clone https://github.com/Sheikdharwish/SYMBIONEX-R.git
cd SYMBIONEX-R
```

Create and activate a virtual environment (recommended):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Install the required Python packages:

```powershell
pip install -r requirements.txt
```

Installed Python packages (`requirements.txt`):
- `PySide6>=6.7` — Desktop workstation GUI (`app.py`)
- `numpy>=1.26` — Geometry transforms, orientation matrices, frame scoring
- `scipy>=1.11` — Spatial queries and numerical optimization
- `Pillow>=10.0` — Image processing, UV texture resizing/baking, floor map PNG rendering
- `cryptography>=42.0` — Self-signed TLS certificate generation for Phone Wi-Fi Capture (`capture/server.py`)

---

## 3. Download External Reconstruction Engines (`tools/`)

Run the built-in bootstrapper to download verified upstream Windows x64 binaries into `tools/` (this directory is `.gitignore`d and not committed to Git):

```powershell
# Default: NVIDIA CUDA build of COLMAP + OpenMVS + Brush + FFmpeg
python setup_tools.py

# CPU-only machines (installs COLMAP nocuda variant):
python setup_tools.py --no-cuda

# Re-download even if tools/ already exists:
python setup_tools.py --force
```

`setup_tools.py` fetches and unpacks:

| Tool | Version | Purpose | Local Destination |
| --- | --- | --- | --- |
| **COLMAP** | `4.2.0` (`cuda` or `nocuda`) | Structure-from-Motion camera calibration & sparse/dense undistortion | `tools/colmap/` |
| **OpenMVS** | `2.4.0` (`Windows_x64`) | Dense cloud densification, meshing, refinement, UV texturing | `tools/openmvs/` |
| **Brush** | `0.3.0` (`brush-app`) | WGPU/Vulkan 3D Gaussian Splatting (`splat.ply` training; SHA-256 verified) | `tools/brush/` |
| **FFmpeg** | Latest Win64 GPL release | Video stream probing & frame extraction (skipped if already on `PATH`) | `tools/ffmpeg/` |

---

## 4. Environment Configuration (`.env`)

**SYMBIONEX-R requires zero API keys, database URLs, or cloud secrets.**

If you want to pin hardware selection or thread limits explicitly, inspect `.env.example` at the repository root. At runtime, `core/tools.py` automatically detects NVIDIA GPUs via `cuda_gpu()` / `gpu_env()` and sets:
- `CUDA_VISIBLE_DEVICES`
- `WGPU_ADAPTER_NAME` (`"NVIDIA"` when an NVIDIA adapter is found)
- `WGPU_POWER_PREF` (`"high"`)
- `WGPU_BACKEND` (`"vulkan"`)
- `OPENBLAS_NUM_THREADS` (defaults to `"2"` in `core/__init__.py`)

---

## 5. Rebuild Vendored Web Assets (Optional)

Pre-built ESM & WASM frontend bundles are already committed under `viewer/vendor/` so no bundler step is required to run locally or deploy to Vercel. If you modify dependencies in `viewer/vendor_src/package.json` (`three`, `@sparkjsdev/spark`, `@recast-navigation/*`, `fuse.js`, `qrcode-generator`), rebuild with:

```powershell
cd viewer\vendor_src
npm install
node build_vendor.mjs
```

`build_vendor.mjs` outputs production modules and third-party license notices into `viewer/vendor/`.

---

## 6. Running the Application

### Option A — Web Workstation (`web_app.py`) — Recommended
Launch the multi-threaded HTTP studio server and open it in Chrome/Edge:

```powershell
# Default port (8765):
python web_app.py

# Or custom host/port matching Launch_SYMBIONEX_R_Web.bat:
python web_app.py --host 127.0.0.1 --port 8766
```

Then open `http://127.0.0.1:8765/` (or `http://127.0.0.1:8766/`). You can also double-click `Launch_SYMBIONEX_R_Web.bat` on Windows.

### Option B — Desktop Application + LAN Phone Capture (`app.py`)
```powershell
python app.py
# Optionally pass a video path directly:
python app.py path\to\walkthrough.mp4
```

Or run `Launch_SYMBIONEX_R.bat` / `Baslat.bat`. The desktop window includes an embedded Wi-Fi HTTPS phone capture server (`capture/server.py`, port `8443`) accessible from mobile browsers via QR code.

---

## 7. Exporting Static Bundles for Vercel

To package one or more local reconstructed projects (`projects/<scene_id>/`) into a standalone browser-ready static deployment (`deploy/vercel/`):

```powershell
python -m navigation.static_export --scenes <scene_id_1> <scene_id_2> --out deploy/vercel --max-tex 2048
```

Key behaviors of `navigation/static_export.py`:
- Converts Wavefront `.obj` + `.mtl` + textures into compact binary `.glb` meshes with optional texture downscaling (`--max-tex 2048` by default) and `KHR_mesh_quantization` compression (`--raw` disables compaction).
- Compresses `splat.ply` into binary `.spz` Gaussian splats for fast web loading in `@sparkjsdev/spark`.
- Copies `navigation/` bundles (`navmesh.bin`, `pois.json`, `obstacles.json`, `floor_regions.json`, `ar_markers.json`, `floor_map.png`) and generates `scenes.json` + the public `index.html` dashboard.

---

## 8. Running Tests

Validate backend, navigation, cache, static export, and frontend contracts locally:

```powershell
python -m unittest discover -s tests -v
```

---

## 9. Troubleshooting

| Symptom | Likely Cause | Resolution |
| --- | --- | --- |
| UI banner reports `Missing required tools: ...` | External binaries in `tools/` have not been downloaded | Run `python setup_tools.py` (or install `ffmpeg` on `PATH`) |
| `colmap.exe` fails on CUDA feature extraction | No supported CUDA driver / older GPU | Verify NVIDIA drivers or run `python setup_tools.py --no-cuda` |
| Brush fails to train Gaussian Splat | Insufficient Windows virtual commit headroom or missing Vulkan driver | Close heavy apps; let Windows manage pagefile size (`core/system.py` attempts `grow_commit` automatically); update GPU drivers |
| Sparse reconstruction fails on video | Motion blur, pure rotation without translation, or too few sharp frames | Follow `docs/CAPTURE_SOP.md` (smooth translational walk, bright lighting, overlap) and avoid fast panning |
| Phone browser cannot reach LAN capture URL (`:8443`) | Windows Defender Firewall blocking LAN port or different subnet | Ensure phone and PC are on the same Wi-Fi network, accept the self-signed HTTPS warning in mobile Chrome/Safari, and allow Python through Windows Firewall on private networks |
| `navigation/navmesh.py` fails to build NavMesh | Node.js not installed / not on `PATH` | Install Node.js `18+` and confirm `node --version` works in PowerShell |
