# SYMBIONEX-R Static Public Deployment, Vercel Setup & Mobile AR Companion

- **Production Web Application:** https://symbionex-r.vercel.app
- **GitHub Source Repository:** https://github.com/Sheikdharwish/SYMBIONEX-R

---

## 1. Two Separated Operating Environments

1. **Local Reconstruction & Studio Server (`python web_app.py` / `python app.py`):**
   - Executes full video/photo ingestion, FFmpeg keyframe extraction, COLMAP `4.2.0` CUDA SfM & PatchMatch Stereo, OpenMVS `2.4.0` meshing/texturing, Brush `0.3.0` Gaussian Splatting, server-side NavMesh generation, persistent POI/AR marker disk writes, and local HTTPS Wi-Fi phone capture (`8443`).
2. **Public Vercel Web Application (`deploy/vercel/`):**
   - Pure static hosting served from Vercel Edge CDN with zero Python, CUDA, or native executables required in the cloud.
   - Currently serves **12 authorized team-captured scenes** (`176.68 MB` total across `319` files; largest single asset `29.402 MiB`).
   - Executes Three.js (`0.180.0`) GLB/Mesh & Spark (`2.2.0`) `.spz` Splat rendering, `@recast-navigation/*` (`0.44.0`) WebAssembly NavMesh loading & Detour pathfinding, Fuse.js (`7.5.0`) POI search, interactive 2D/full-screen indoor map synchronization, collision-constrained Walk Nav, and Static Mobile AR routing entirely client-side inside the visitor's browser.
   - Visitor POI edits in public mode are scoped strictly to the visitor's browser `localStorage` and never mutate shared published `pois.json` files.

---

## 2. Static Deployment Exporter (`navigation/static_export.py`)

Export one or multiple **authorized** reconstructed scenes into a self-contained static directory without modifying original files under `projects/`:

```bash
# Multi-scene / production export with quantized GLB + SPZ compression (recommended)
python -m navigation.static_export --scenes college_cit_20261130-182125 test_1_20261130-174247 ... --out deploy/vercel

# Keep raw Wavefront OBJ + MTL + JPG + uncompressed PLY instead of GLB/SPZ conversion
python -m navigation.static_export --scenes <scene_id> --out deploy/vercel --raw

# Customize texture cap when optimizing GLB assets (default: 2048 px)
python -m navigation.static_export --scenes <scene_id> --out deploy/vercel --max-tex 2048

# Legacy single-scene positional CLI (retained for compatibility)
python -m navigation.static_export <scene_id> dist_public
```

### What `export_static_bundle()` Builds in `deploy/vercel/`
- `index.html` & `scenes.json`: Searchable & filterable SYMBIONEX-R Public Cloud Workstation dashboard (`All Scenes`, `Has 3D Splat`, `Has POIs`, `NavMesh Ready`, auto-previewing a lightweight default hybrid scene with an iframe load fallback CTA; zero fake upload forms, `/api/` endpoints, or `localhost` references).
- `projects/<scene_id>/output/model.glb`: Binary glTF 2.0 derivative preserving exact triangle counts using `KHR_mesh_quantization` (`INT16` quantized positions) and embedded textures capped at `2048px` (`<= 16 MB` decoded RGBA GPU texture budget per map — `29.402 MiB` for the 836,399-triangle CIT scene vs `101.77 MiB` raw ASCII OBJ). Original files in `projects/` remain untouched.
- `projects/<scene_id>/output/splat.spz`: Gaussian Splat captures (`splat.ply`) compressed ~10× into `.spz` (`0.38–8.08 MiB`) via vendored `@sparkjsdev/spark` Node WASM (`convert_ply_to_spz`).
- `projects/<scene_id>/output/info.json`: Sanitized scene metadata with local workstation filesystem paths stripped.
- `projects/<scene_id>/navigation/`: `navmesh.bin` (when present), `navigation_metadata.json`, `occupancy_grid.json`, `floor_map.png`, `pois.json`, `obstacles.json`, `floor_regions.json`, `scale_calibration.json`, and `ar_markers.json` (clean placeholders written only inside the export copy when optional files are absent so static requests never 404).
- `viewer/`, `web/`, `branding/`, `licenses/`: Self-contained frontend, WASM runtimes, SIL-OFL WOFF2 fonts, brand emblems, and attribution files.
- `vercel.json` & `ASSET_MANIFEST.json`: Platform headers (`Content-Security-Policy: frame-ancestors 'self'`, `application/wasm`, cache policies, zero blanket SPA rewrite) and asset size audit inventory.

---

## 3. Production Vercel Configuration (`sheik-dharwish-s/symbionex-r`)

| Setting | Value |
| --- | --- |
| **Project Name** | `symbionex-r` |
| **GitHub Repository** | `Sheikdharwish/SYMBIONEX-R` |
| **Production Branch** | `main` |
| **Root Directory** | `deploy/vercel` |
| **Framework Preset** | `Other` (`null`) |
| **Build / Install / Output Command** | `None` / `None` / `.` |
| **Environment Variables** | None required |
| **Public Access** | Unauthenticated judge access enabled (`ssoProtection: null` on `symbionex-r` only) |

> **Deploying Updates:** Because the 12-scene `deploy/vercel/` bundle (`176.68 MB`) exceeds Vercel Hobby CLI's `100 MB` direct upload cap (while every individual file stays under `30 MiB`, well below GitHub's `50 MiB` warning / `100 MiB` hard limit), push updated `deploy/vercel/` assets to GitHub `main` — Vercel's GitHub integration builds and deploys directly from `main` without hitting CLI upload limits. (`.vercelignore` keeps smaller CLI deployments scoped to `/deploy` when total bundle size is `< 100 MB`.)

---

## 4. Mobile AR Companion (`viewer/ar.html`)

- Supports both live local studio endpoints (`/api/scenes/<id>/ar`, `/api/scenes/<id>/route`) and pure static mode (`?scene=<id>&static=1`) using browser-side `NavigationEngine` (`navmesh.bin` + `@recast-navigation/core` WASM).
- Implements venue localization via `ar_markers.json` / walkable seed pose, POI search, walkable Detour routing, turn-by-turn arrow & distance HUD, floor-map trajectory rendering, orientation sensor hook, and tracking-loss safety pause.
- **Validation Status:** API persistence, static Recast routing, and headless browser execution are verified; live physical smartphone camera calibration inside reconstructed physical buildings awaits field testing.

---

## 5. Optional Architecture for Future Online Video Reconstruction

To support public online video uploads and live reconstruction without exposing a local workstation:

```mermaid
flowchart LR
    V["Vercel Static UI"] --> U["Signed Upload API (Auth & Quota)"]
    U --> S["Object Storage (Cloudflare R2 / S3)"]
    U --> Q["Durable Job Queue (Redis / SQS / Celery)"]
    Q --> G["Isolated GPU Worker (RTX / Cloud GPU running core/pipeline.py)"]
    G --> B["Generated GLB, Splat & NavMesh -> R2 / CDN + Postgres Metadata"]
    B --> V
```

- **Security Boundary:** Never expose a local dev workstation (`127.0.0.1:8766`) directly to the public internet without authentication, file quotas, isolated container execution, and object storage.
