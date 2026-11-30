# SYMBIONEX-R Static Public Deployment, Vercel Setup & Mobile AR Companion

- **Production Web Application:** https://symbionex-r.vercel.app
- **GitHub Source Repository:** https://github.com/Sheikdharwish/SYMBIONEX-R

---

## 1. Two Separated Operating Environments

1. **Local Reconstruction & Studio Server (`python web_app.py` / `python app.py`):**
   - Executes full video/photo ingestion, FFmpeg keyframe extraction, COLMAP `4.2.0` CUDA SfM & PatchMatch Stereo, OpenMVS `2.4.0` meshing/texturing, Brush `0.3.0` Gaussian Splatting, server-side NavMesh generation, persistent POI/AR marker disk writes, and local HTTPS Wi-Fi phone capture.
2. **Public Vercel Web Application (`deploy/vercel/`):**
   - Pure static hosting served from Vercel Edge CDN with zero Python, CUDA, or native executables required in the cloud.
   - Executes Three.js (`0.180.0`) GLB/OBJ/Splat rendering, `@recast-navigation/*` (`0.44.0`) WebAssembly NavMesh loading & Detour pathfinding, Fuse.js (`7.5.0`) POI search, interactive 2D/full-screen indoor map synchronization, collision-constrained Walk Nav, and Static Mobile AR routing entirely client-side inside the visitor's browser.
   - Visitor POI edits in public mode are scoped strictly to the visitor's browser `localStorage` and never mutate the shared published `pois.json`.

---

## 2. Static Deployment Exporter (`navigation/static_export.py`)

Export one or multiple **authorized** reconstructed scenes into a self-contained deployment directory without modifying original files under `projects/`:

```bash
# Multi-scene / production export (recommended)
python -m navigation.static_export --scenes college_cit_20261130-182125 --out deploy/vercel

# Keep raw Wavefront OBJ + MTL + JPG instead of converting deployment copy to GLB
python -m navigation.static_export --scenes <scene_id> --out deploy/vercel --raw

# Legacy single-scene positional CLI
python -m navigation.static_export <scene_id> dist_public
```

### What `export_static_bundle()` Builds in `deploy/vercel/`
- `index.html` & `scenes.json`: Branded SYMBIONEX-R Public Cloud Workstation UI and scene catalog (with zero fake upload UI, zero `/api/` endpoints, and zero `localhost` references).
- `projects/<scene_id>/output/model.glb`: Lossless-geometry binary glTF 2.0 derivative preserving exact `float32` vertex positions and all triangles, with embedded texture and core glTF normalized `uint16` UV coordinates (`49.35 MiB` for the 836,399-triangle CIT scene vs `101.77 MiB` raw ASCII OBJ). Original files in `projects/` remain untouched.
- `projects/<scene_id>/output/info.json`: Sanitized metadata with local workstation filesystem paths stripped.
- `projects/<scene_id>/navigation/`: `navmesh.bin`, `navigation_metadata.json`, `occupancy_grid.json`, `floor_map.png`, `pois.json`, `obstacles.json`, `floor_regions.json`, `scale_calibration.json`, and `ar_markers.json`.
- `viewer/`, `web/`, `branding/`, `licenses/`: Self-contained frontend, WASM runtimes, SIL-OFL WOFF2 fonts, brand emblems, and MIT/Apache/BSD/AGPL/Zlib attribution files.
- `vercel.json` & `ASSET_MANIFEST.json`: Platform routing/header config (`application/wasm`, cache policies, `X-Frame-Options: SAMEORIGIN`, zero blanket SPA rewrite) and asset size inventory.

---

## 3. Production Vercel Configuration (`sheik-dharwish-s/symbionex-r`)

| Setting | Value |
| --- | --- |
| **Project Name** | `symbionex-r` |
| **GitHub Repository** | `Sheikdharwish/SYMBIONEX-R` |
| **Production Branch** | `main` |
| **Root Directory** | `deploy/vercel` |
| **Framework Preset** | `Other` (`null`) |
| **Build Command** | `None` |
| **Install Command** | `None` |
| **Output Directory** | `.` (static files served directly from `deploy/vercel`) |
| **Environment Variables** | None required |
| **Public Access** | Unauthenticated judge access enabled (`ssoProtection: null` on `symbionex-r` only) |

To deploy updates after adding new authorized scenes with `navigation.static_export`:
1. Commit updated files under `deploy/vercel/` and push to `main` (Vercel Git integration rebuilds automatically), or
2. Run `vercel deploy --prod` from the repository root (`.vercelignore` restricts CLI upload strictly to `deploy/vercel/`).

---

## 4. Mobile AR Companion (`viewer/ar.html`)

- Supports both live local studio endpoints (`/api/scenes/<id>/ar`, `/api/scenes/<id>/route`) and pure static mode (`?scene=<id>&static=1`) using browser-side `NavigationEngine` (`navmesh.bin` + `@recast-navigation/core` WASM).
- Implements venue localization via `ar_markers.json` / walkable seed pose, POIs search, walkable Detour routing, turn-by-turn arrow & distance HUD, floor-map trajectory rendering, orientation sensor hook, and tracking-loss safety pause.
- **Validation Status:** API persistence, static Recast routing, and desktop Chromium execution are verified; live physical smartphone camera calibration inside reconstructed physical buildings awaits field testing.

---

## 5. Optional Architecture for Future Online Video Reconstruction

To support public online video uploads and live reconstruction without exposing a developer laptop:

```mermaid
flowchart LR
    V["Vercel Static UI"] --> U["Signed Upload API (Auth & Quota)"]
    U --> S["Object Storage (Cloudflare R2 / S3)"]
    U --> Q["Durable Job Queue (Redis / SQS / Celery)"]
    Q --> G["Isolated GPU Worker (RTX / Cloud GPU running core/pipeline.py)"]
    G --> B["Generated GLB, Splat & NavMesh -> R2 / CDN + Postgres Metadata"]
    B --> V
```

- **Security Boundary:** Never tunnel local dev workstations (`127.0.0.1:8766`) directly to the public internet without authentication, file quotas, isolated container execution, and object storage.
