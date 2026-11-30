# SYMBIONEX-R — GitHub Repository & Production Vercel Deployment Report

**Product:** SYMBIONEX-R — AI-Catalyzed Spatial Intelligence & Extended Reality Ecosystem  
**Team:** TECH AVERIX (Chennai Institute of Technology, Chennai)  
**Competition:** Namma Space — Techfest 2026–27, IIT Bombay  
**Deployment Date:** 2026-12-01  

---

## 1. Live URLs & Verified Coordinates

- **Public Production URL:** **https://symbionex-r.vercel.app** *(alias also live at `https://symbionex-r-sheik-dharwish-s.vercel.app`)*
- **Verified Preview URL:** `https://symbionex-q8x6pum46-sheik-dharwish-s.vercel.app` (`READY`)
- **Production Deployment ID:** `dpl_5uq2KoAerX31kaqv5VCcbYbDjVhu` (`● Ready`)
- **GitHub Repository:** **https://github.com/Sheikdharwish/SYMBIONEX-R** (`main` branch, preserving initial remote commit `fdceff82f8ebe425a7edf308be26fe1e67b5e4d8`)
- **Local Workstation Server:** `http://127.0.0.1:8766/` (`SYMBIONEX-R Studio`, running independently without changes)

---

## 2. Deployment Architecture Separation

SYMBIONEX-R preserves two strictly separated runtime modes:

1. **Local Full Workstation (`python web_app.py` / `python app.py`):**
   - Retains complete smartphone `.mp4`/photo upload, FFmpeg frame extraction, COLMAP `4.2.0` CUDA SfM & PatchMatch Stereo, OpenMVS `2.4.0` meshing/texturing, Brush `0.3.0` Gaussian Splatting, NavMesh builder, disk-backed POIs/AR markers, and HTTPS Wi-Fi phone capture (`8443`).
2. **Public Vercel Static Application (`deploy/vercel/`):**
   - Self-contained static site requiring zero Python, CUDA, COLMAP, OpenMVS, or Brush on Vercel.
   - Executes Three.js (`0.180.0`) GLB/Mesh & Spark (`2.2.0`) Splat rendering, `@recast-navigation/core` + `@recast-navigation/wasm` (`0.44.0`) WebAssembly obstacle-aware routing, Fuse.js (`7.5.0`) POI spatial search, synchronized 2D indoor maps, Walk Nav collision stepping (`moveAlongSurface`), and Static AR Companion routing entirely in the visitor's browser.
   - Displays an honest **Public Cloud Edition** architecture note: online GPU reconstruction is not simulated in Vercel Serverless Functions; local or dedicated GPU workers generate scenes uploaded to static hosting.

---

## 3. Authorized Scene Selection & Large-Asset Optimization

### Privacy & Competition Governance
- **Published Scene (`1`):** `college_cit_20261130-182125` (Team-captured CIT institutional space; `300/300` registered cameras, `836,399` triangles, `87.125 m²` walkable NavMesh floor area across `3` regions, `2` POIs: `kaveri`, `Register office`; no `splat.ply` present, handled cleanly without fake Splat actions).
- **Explicitly Excluded:** All un-authorized, private/hostel (`test_2_hostel_*`), intermediate (`_cache/`, `work/`), raw capture videos (`captures/`), stock footage, and archive zips (`backups/`) were excluded from both GitHub source control and `deploy/vercel/`.
- **Metadata Sanitization:** `output/info.json` inside `deploy/vercel/` strips machine-specific `C:\Users\...` paths to filenames only (`college_cit.mp4`) while leaving local `projects/` originals byte-identical.

### Lossless-Geometry GLB Export vs GitHub/Vercel Limits
Original `projects/college_cit_20261130-182125/output/model.obj` (`106,713,824` bytes = `101.77 MiB`) + `model_material_00_map_Kd.jpg` (`11.06 MiB`) exceeded GitHub's `100 MiB` hard per-file block and Vercel Hobby's `100 MB` CLI source limit.

In `navigation/static_export.py` (`convert_obj_to_glb`), the exporter creates an **isolated deployment-only derivative** (`deploy/vercel/projects/college_cit_20261130-182125/output/model.glb`):
- Exact `float32` vertex positions (`418,494` unique source vertices, exact `836,399` triangles, bounds `[-29.51496, -0.50953, -10.09772]` to `[4.49954, 2.77655, 22.16542]` — zero triangle reduction or geometric drift).
- Core glTF 2.0 `UNSIGNED_SHORT` normalized UVs (`[0, 1]` range verified `0.000122..0.999881`, sub-pixel `1/65535` accuracy) + embedded `8192×8192` JPEG texture bytes.
- Loaded in Three.js via the already-vendored `viewer/vendor/three/addons/loaders/GLTFLoader.js` (single Three.js instance, zero external CDN dependencies).

### Deployment Size Breakdown (`deploy/vercel/`)

| Component / File | Type | Size |
| --- | --- | ---: |
| `projects/college_cit_20261130-182125/output/model.glb` | Binary glTF 2.0 (`836,399` tris + embedded `8K` texture) | `51,743,184 B` (`49.346 MiB`) |
| `viewer/vendor/spark/spark.module.js` | Vendored Gaussian Splat runtime | `2,881,309 B` (`2.748 MiB`) |
| `viewer/vendor/three/three.core.js` + `three.module.js` | Vendored Three.js `0.180.0` core | `2,006,568 B` (`1.914 MiB`) |
| `viewer/vendor/recast/*` (`.wasm`, worker, core bindings) | Vendored Recast & Detour `0.44.0` WASM | `3,186,853 B` (`3.039 MiB`) |
| Remaining `viewer/`, `web/`, `branding/`, `licenses/`, navigation JSON/map/bin | Frontend, fonts, navmesh (`29,472 B`), `pois.json`, etc. | `3,062,984 B` (`2.921 MiB`) |
| **Total Self-Contained Deployment (`187` files)** | **All Limits Satisfied (`< 50 MiB/file` & `< 100 MB` CLI)** | **`62,880,898 B` (`59.97 MiB` / `62.88 MB`)** |

---

## 4. Vercel & GitHub Configuration

| Setting | Configured Value |
| --- | --- |
| **Vercel Project** | `sheik-dharwish-s/symbionex-r` (`prj_IJX9EJQPKCcVobHSY1hl0BUzqlG3`) |
| **GitHub Integration** | `Sheikdharwish/SYMBIONEX-R` (`main` branch) |
| **Root Directory** | `deploy/vercel` |
| **Framework Preset** | `Other` (`null` — overridden from initial auto-detected `python`) |
| **Build / Install / Output Command** | `None` / `None` / `.` |
| **Deployment Protection** | Disabled (`ssoProtection: null`) strictly on `symbionex-r` for judge access |
| **Headers (`deploy/vercel/vercel.json`)** | `.wasm` -> `application/wasm` immutable; `/viewer/vendor/` & `/web/fonts/` immutable; `/scenes.json` & `/projects/*.json` `max-age=0, must-revalidate`; `X-Frame-Options: SAMEORIGIN`; **zero** blanket SPA fallback rewrite |

---

## 5. Verification Results (Unauthenticated Production & Local Integrity)

### Live Production Browser Verification (`https://symbionex-r.vercel.app`)
Executed via headless Google Chrome (Playwright, clean unauthenticated context, no local Python dependency):
- **Homepage & Embedded Studio:** HTTP `200`, title `SYMBIONEX-R · Public Spatial Intelligence & 3D Studio`, emblem loaded (`naturalWidth > 0`), no fake upload controls, embedded iframe initialized `836,399 tris · 1 tex` with Recast WASM active.
- **Navigation Studio & Indoor Map:** Opened `model.glb` (`836,399 tris · 1 tex`), Fuse.js search for `Register` matched `Register office`, calculated obstacle-aware route (`3.5 m` remaining in Walk mode), rejected unreachable out-of-bounds target (`computeRoute` returned `success: false`), moved camera with `KeyW` collision-constrained Walk Nav, and opened Full Indoor Map cleanly.
- **Mobile AR Companion (`?static=1`):** Localized at marker frame and calculated client-side Detour route (`Total route: 2.65 m · ETA ~3s`).
- **Mobile Responsive Viewport (`390×844`):** `0 px` horizontal scroll overflow.
- **Network & Console Integrity:** `CONSOLE_ERRORS: []`, `HTTP_BAD_RESPONSES: []`, `LOCALHOST_REQUESTS: []`.

### Local Application & Baseline Asset Integrity
- **Automated Unit & Contract Test Suite:** **`70 / 70` tests PASSED in `6.347s`** (`python -m unittest discover -s tests -v`), covering core pipeline (`test_core.py`), capture server (`test_capture.py`), Recast/Detour navigation (`test_navigation.py`), optimizer/cache (`test_optimization.py`), static GLB exporter (`test_static_export.py`), local API (`test_web_app.py`), and redesigned frontend contracts (`test_web_frontend.py`).
- **Protected Baseline SHA-256 Verification (`437` files checked):** **`429 / 437` unchanged (`0` missing, `0` unexpected changes)** against pre-deployment SHA-256 snapshot; all `projects/`, `captures/`, `core/`, `web/`, `branding/`, `viewer/vendor/`, and `backups/` remain byte-identical (`8` intentionally updated files listed in Section 6).
- **Local Web Studio Smoke Check (`http://127.0.0.1:8766/`):** `GET /api/status` HTTP `200` (`missing_tools: []`), `college_cit_20261130-182125` `navigation_ready: True` (`2` POIs), `POST /route` `success: True` (`dist_m: 2.65`).

---

## 6. Files Added or Modified for Deployment

- Modified (additive / static-safe): [`navigation/static_export.py`](navigation/static_export.py), [`viewer/index.html`](viewer/index.html), [`viewer/ar.html`](viewer/ar.html), [`viewer/navigation/studio.js`](viewer/navigation/studio.js), [`.gitignore`](.gitignore), [`README.md`](README.md), [`docs/DEPLOYMENT_AND_AR.md`](docs/DEPLOYMENT_AND_AR.md), [`CHANGELOG.md`](CHANGELOG.md)
- Added: [`.vercelignore`](.vercelignore), [`tests/test_static_export.py`](tests/test_static_export.py), [`SYMBIONEX_R_DEPLOYMENT_REPORT.md`](SYMBIONEX_R_DEPLOYMENT_REPORT.md), and generated static deployment directory [`deploy/vercel/`](deploy/vercel/)

---

## 7. Known Limitations

1. **No Online Video/Image Reconstruction on Vercel:** Vercel hosts the exported static showcase and client-side WebAssembly navigation runtime; generating new 3D models from raw smartphone captures requires the local RTX workstation (`python web_app.py`) or a dedicated GPU worker backend.
2. **Browser-Local POI Edits in Public Mode:** Creating or editing POIs on Vercel stores changes only in the visitor's browser `localStorage` and does not write back to GitHub.
3. **Physical Smartphone AR Tracking:** Mobile AR companion UI, localization markers, compass listener, and client-side Recast routing are tested in desktop Chromium; physical venue accuracy on an AR-capable phone awaits on-site field testing.
4. **Published Scene Count (`1`):** Only the explicitly authorized `college_cit_20261130-182125` scene (without Gaussian Splat) is published; private/hostel and unauthorized scenes remain local-only.
