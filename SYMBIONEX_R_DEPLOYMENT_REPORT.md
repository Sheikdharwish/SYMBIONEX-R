# SYMBIONEX-R — GitHub Repository & Production Vercel Deployment Report

**Product:** SYMBIONEX-R — AI-Catalyzed Spatial Intelligence & Extended Reality Ecosystem  
**Team:** TECH AVERIX (Chennai Institute of Technology, Chennai)  
**Competition:** Namma Space — Techfest 2026–27, IIT Bombay  
**Deployment Date:** 2026-12-01  

---

## 1. Live URLs & Verified Coordinates

- **Public Production URL:** **https://symbionex-r.vercel.app**
- **Latest Verified 12-Scene Deployment URL:** `https://symbionex-i97txumhi-sheik-dharwish-s.vercel.app` (`● Ready`, built from `main` commit `fa1a8d7155b7fb1cbcd532878bf5c6010460c61e`; final documentation update committed separately on `main`)
- **GitHub Repository:** **https://github.com/Sheikdharwish/SYMBIONEX-R** (`main` branch, preserving initial remote commit `fdceff82f8ebe425a7edf308be26fe1e67b5e4d8`)
- **Local Workstation Server:** `http://127.0.0.1:8766/` (`SYMBIONEX-R Studio`, running independently without changes to core reconstruction pipelines or saved `projects/`)

---

## 2. Deployment Architecture Separation

SYMBIONEX-R preserves two strictly separated runtime modes:

1. **Local Full Workstation (`python web_app.py` / `python app.py`):**
   - Retains complete smartphone `.mp4`/photo upload, FFmpeg frame extraction, COLMAP `4.2.0` CUDA SfM & PatchMatch Stereo, OpenMVS `2.4.0` meshing/texturing, Brush `0.3.0` Gaussian Splatting, NavMesh builder, disk-backed POIs/AR markers, and HTTPS Wi-Fi phone capture (`8443`).
2. **Public Vercel Static Application (`deploy/vercel/`):**
   - Self-contained static site requiring zero Python, CUDA, COLMAP, OpenMVS, or Brush on Vercel.
   - Executes Three.js (`0.180.0`) GLB/Mesh & Spark (`2.2.0`) `.spz` Splat rendering, `@recast-navigation/core` + `@recast-navigation/wasm` (`0.44.0`) WebAssembly obstacle-aware routing, Fuse.js (`7.5.0`) POI spatial search, synchronized 2D indoor maps, Walk Nav collision stepping (`moveAlongSurface`), and Static AR Companion routing entirely inside the visitor's browser.
   - Displays an honest **Public Cloud Edition** architecture note explaining that new smartphone video/image reconstruction runs on local/dedicated GPU workers while visitor POI additions on Vercel persist in browser `localStorage`.

---

## 3. Authorized 12-Scene Catalog & Asset Optimization

### Privacy & Competition Governance
- **Published Scenes (`12` team-captured spatial scenes in `deploy/vercel/`):**

| # | Scene ID | Formats | Triangles | POIs / Nav | Exported Size |
| ---: | --- | --- | ---: | --- | ---: |
| 1 | `test_1_20261130-174247` *(Default Preview)* | `GLB + SPZ 3DGS + NavMesh` | `478,480` | `4` POIs (`venting machine`, `Room 418`, `kit`, `Lift`) | `24.15 MiB` |
| 2 | `college_cit_20261130-182125` | `GLB + NavMesh` | `836,399` | `2` POIs (`kaveri`, `Register office`) | `29.51 MiB` |
| 3 | `AR_Navigation_TECH_AVERIX_20261130-165644` | `GLB + SPZ 3DGS` | `8,919` | Static studio preview (`nav=False`) | `8.45 MiB` |
| 4 | `WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261130-164116` | `GLB + SPZ 3DGS + NavMesh` | `157,590` | NavMesh ready | `10.22 MiB` |
| 5 | `WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261130-114333` | `GLB + SPZ 3DGS + NavMesh` | `133,538` | `2` POIs (`kit`, `kit3`) + `ar_markers.json` | `5.34 MiB` |
| 6 | `WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261129-174529` | `GLB + NavMesh` | `212,122` | `2` POIs (`ii`, `sheik`) | `7.54 MiB` |
| 7 | `WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261129-214829` | `GLB + SPZ 3DGS + NavMesh` | `481,180` | NavMesh ready | `19.95 MiB` |
| 8 | `WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261129-184403` | `GLB + NavMesh` | `270,608` | NavMesh ready | `9.70 MiB` |
| 9 | `WhatsApp_Video_2026-11-29_at_3_05_58_PM_20261129-175611` | `GLB + NavMesh` | `488,896` | NavMesh ready | `17.49 MiB` |
| 10 | `WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261130-002355` | `GLB + SPZ 3DGS + NavMesh` | `595,817` | NavMesh ready | `22.45 MiB` |
| 11 | `WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261129-225810` | `GLB + SPZ 3DGS + NavMesh` | `172,822` | NavMesh ready | `8.03 MiB` |
| 12 | `20261129-150649-1ce1fd_20261129-150650` | `GLB + NavMesh` | `87,053` | `2` POIs (`Path 2`, `Path 1`) | `3.25 MiB` |

- **Explicitly Excluded:** `test_2_hostel_20261130-191736` (private hostel capture), stock footage sample (`9658661-*`), intermediate work/cache directories (`_cache/`, `work/`), raw videos (`captures/`), downloaded toolchains (`tools/`), and archive zips (`backups/`) are excluded from both GitHub and Vercel.
- **Metadata Sanitization:** Static `output/info.json` files strip machine-local directory prefixes down to bare filenames while keeping original local `projects/` untouched.

### Quantized GLB, Texture Scaling & Spark `.spz` Optimization
- **Microsoft Edge Subframe Reliability Fix:** Earlier export shipped a `51.74 MiB` `college_cit` GLB embedding an uncompressed `8192×8192` JPEG (`~268 MB` decoded GPU RGBA surface) alongside `X-Frame-Options: SAMEORIGIN`, triggering an unresponsive iframe view in Microsoft Edge.
- **Mesh Optimization (`convert_obj_to_glb` in `navigation/static_export.py`):**
  - Encodes exact vertex/triangle topology with glTF `KHR_mesh_quantization` (`INT16` normalized quantized coordinates achieving `<= 0.52 mm` worst-case precision across largest scene dimensions and normalized `UNSIGNED_SHORT` UVs).
  - Scales embedded diffuse textures cleanly to `max_tex_dim = 2048` (`<= 16 MB` decoded RGBA texture budget), shrinking `college_cit_20261130-182125` from `101.77 MiB` raw ASCII OBJ (+ `11.06 MiB` JPG) down to `29.402 MiB` (`30,830,436 B`).
- **Gaussian Splat Compression (`convert_ply_to_spz`):** Compresses all 6 Gaussian Splat `.ply` captures ~10× into `.spz` (`0.97–8.08 MiB` among top assets; `29.402 MiB` remains largest single file in bundle) via vendored `@sparkjsdev/spark` WASM.
- **Total Self-Contained Bundle (`deploy/vercel/`):** **`319` files · `185,263,550 B` (`176.68 MB`)**, with every file well below GitHub's `50 MiB` warning (`under_github_50mib_warning: true`, `under_github_100mib_hard: true`). Because total bundle size exceeds Vercel Hobby CLI's `100 MB` direct upload cap, deployments run cleanly via GitHub `main` integration (`14s` Ready build).

---

## 4. Vercel & GitHub Configuration

| Setting | Configured Value |
| --- | --- |
| **Vercel Project** | `sheik-dharwish-s/symbionex-r` (`prj_IJX9EJQPKCcVobHSY1hl0BUzqlG3`) |
| **GitHub Integration** | `Sheikdharwish/SYMBIONEX-R` (`main` branch) |
| **Root Directory** | `deploy/vercel` |
| **Framework Preset** | `Other` (`null` — overridden from auto-detected `python`) |
| **Build / Install / Output Command** | `None` / `None` / `.` |
| **Deployment Protection** | Disabled (`ssoProtection: null`) strictly on `symbionex-r` for public demo access |
| **Headers (`deploy/vercel/vercel.json`)** | `.wasm` -> `application/wasm` immutable; `/viewer/vendor/` & `/web/fonts/` immutable; `/scenes.json` & `/projects/*.json` `max-age=0, must-revalidate`; `Content-Security-Policy: frame-ancestors 'self'`; zero blanket SPA fallback rewrite |

---

## 5. Verification Summary

- **Live Cross-Browser Production Checks (`https://symbionex-r.vercel.app`, `fa1a8d7`):**
  - **Microsoft Edge (Headless):** All `12` Spatial Library scene cards loaded; initial iframe rendered `test_1_20261130-174247` (`349,589 splats`); clicking `CIT Campus` (`college_cit_20261130-182125`) rendered `836,399 tris · 1 tex` cleanly (`CONSOLE_ERRORS: []`, `BAD_HTTP: []`, `LOCALHOST_REQUESTS: []`). Visual Edge screenshots confirmed clean 3D rendering with zero subframe cloud error.
  - **Google Chrome (Headless):** Verified `test_1` Hybrid Mesh/Splat viewer (`349,589 splats` with `View: Splat` toggle) and `AR_Navigation_TECH_AVERIX` (`363,303 splats`, clean fallback with `nav=False`) with `CONSOLE_ERRORS: []`, `BAD_HTTP: []`.
- **Automated Regression Suite (`python -m unittest discover -s tests -v`):** **`71 / 71` tests PASSED in `6.578s`** across `test_capture.py`, `test_core.py`, `test_navigation.py`, `test_optimization.py`, `test_static_export.py`, `test_web_app.py`, and `test_web_frontend.py`.
- **Protected Baseline SHA-256 Audit & Privacy Scan:** **`429 / 437` baseline files unchanged (`0` missing, `0` changes in protected directories `projects/`, `captures/`, `core/`, `web/`, `branding/`, `viewer/vendor/`, `backups/`)**; **`0` machine-local username path leaks** across all tracked and updated files.
- **Local Studio Server Check (`http://127.0.0.1:8766/`):** `GET /api/status` HTTP `200` (`missing_tools: []`), `14` local reconstructed projects preserved, and `POST /api/scenes/college_cit_20261130-182125/route` returned `success: True` (`4` turn instructions).

---

## 6. Files Added or Modified

- Modified (additive / static-safe): [`navigation/static_export.py`](navigation/static_export.py), [`viewer/index.html`](viewer/index.html), [`viewer/ar.html`](viewer/ar.html), [`viewer/navigation/studio.js`](viewer/navigation/studio.js), [`.gitignore`](.gitignore), [`README.md`](README.md), [`docs/DEPLOYMENT_AND_AR.md`](docs/DEPLOYMENT_AND_AR.md), [`CHANGELOG.md`](CHANGELOG.md)
- Added: [`.vercelignore`](.vercelignore), [`tests/test_static_export.py`](tests/test_static_export.py), [`SYMBIONEX_R_DEPLOYMENT_REPORT.md`](SYMBIONEX_R_DEPLOYMENT_REPORT.md), and static deployment bundle [`deploy/vercel/`](deploy/vercel/)

---

## 7. Known Limitations

1. **No Online Video/Image Reconstruction on Vercel:** Vercel serves the static `12`-scene bundle and browser WebAssembly navigation runtime; new video/image reconstruction runs on the local RTX workstation (`python web_app.py`) or a dedicated GPU backend.
2. **Browser-Local POI Edits in Public Mode:** Visitor POI edits in public mode persist only in browser `localStorage` and do not modify shared repository JSON files.
3. **Deployment Delivery Channel:** Because the full `12`-scene bundle is `176.68 MB` (`> 100 MB` Hobby CLI upload limit), updates to `deploy/vercel/` deploy via `git push origin main` (Vercel GitHub integration) rather than direct `vercel deploy --prod` CLI upload.
4. **Physical Smartphone AR Tracking:** Static Mobile AR UI and client-side Recast routing are tested in headless browsers; physical smartphone camera localization in venues awaits field testing.
