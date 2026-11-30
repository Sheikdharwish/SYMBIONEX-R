# Changelog

All notable engineering milestones in **SYMBIONEX-R** by **TECH AVERIX** are documented below.

---

## [1.1.0] — 2026-12-01 · 12-Scene Public Cloud Showcase & Production Deployment

### GitHub Repository & Vercel Production Delivery
- Published source repository cleanly to **https://github.com/Sheikdharwish/SYMBIONEX-R** (`main` branch, preserving initial remote commit `fdceff82f8ebe425a7edf308be26fe1e67b5e4d8` and excluding private/hostel scenes, raw captures, caches, tools, and secrets).
- Upgraded [`navigation/static_export.py`](navigation/static_export.py) to package **12 authorized team-captured scenes** (`176.68 MB` across `319` files, max single asset `29.402 MiB` under GitHub's `50 MiB` warning threshold) into `deploy/vercel/` without modifying original `projects/` files:
  - Converts large Wavefront `.obj` meshes into `KHR_mesh_quantization` (`INT16`) binary `.glb` models preserving exact triangle counts with `2048px` max texture scaling (cutting Microsoft Edge decoded GPU texture pressure while retaining crisp visual detail).
  - Compresses Gaussian Splat `.ply` captures (`6` hybrid scenes) ~10× into `.spz` (`0.38–8.08 MiB`) via vendored `@sparkjsdev/spark` WASM (`convert_ply_to_spz`).
  - Generates defensive static placeholder navigation JSONs for scenes without prebuilt `navmesh.bin`/`ar_markers.json`, sanitized `info.json`, `scenes.json`, `ASSET_MANIFEST.json`, `vercel.json` (`Content-Security-Policy: frame-ancestors 'self'`, `application/wasm`, zero blanket SPA rewrites), and the searchable/filterable **Public Cloud Workstation Dashboard** (`All Scenes`, `Has 3D Splat`, `Has POIs`, `NavMesh Ready`, auto-previewing `test_1_20261130-174247` with iframe fallback CTA).
- Enabled `.glb` & `.spz` loading via vendored Three.js `GLTFLoader.js` + Spark in [`viewer/index.html`](viewer/index.html), added browser-side Recast WASM static route computation to [`viewer/ar.html`](viewer/ar.html), and refined static-mode POI `localStorage` and UI hints in [`viewer/navigation/studio.js`](viewer/navigation/studio.js).
- Added [`tests/test_static_export.py`](tests/test_static_export.py) (`71 / 71` passing automated tests).
- Deployed and verified live 12-scene production showcase on Vercel at **https://symbionex-r.vercel.app** across both Google Chrome and Microsoft Edge.

---

## [1.0.0] — 2026-11-30 · SYMBIONEX-R Studio Standardization & Ultra-Fast Engine

### Identity, Documentation & Repository Standardization
- Standardized project branding to **SYMBIONEX-R** (`Reconstruct Reality. Navigate Beyond.`) developed by **TECH AVERIX** (Chennai Institute of Technology, Chennai) for **Namma Space — Techfest 2026–27, IIT Bombay**.
- Organized supplied geometric logo and obsidian/gold brand assets under `branding/` and `web/assets/symbionex-logo.png`.
- Created comprehensive [`README.md`](README.md), [`NOTICE.md`](NOTICE.md), [`AUTHORS.md`](AUTHORS.md), updated [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md) while preserving upstream MIT [`LICENSE`](LICENSE), added [`pyproject.toml`](pyproject.toml), cross-directory Windows launchers (`Launch_SYMBIONEX_R.bat`, `Launch_SYMBIONEX_R_Web.bat`), expanded `.gitignore`, and authored structured technical guides under `docs/`.

### Spatial Intelligence Studio Frontend (`web/`)
- Transformed the web dashboard into a full-width spatial workstation (`web/index.html`, `web/styles.css`) following an Obsidian & Champagne Gold design language (`#101214`, `#15181B`, `#D6B574`).
- Bundled 8 offline SIL-OFL WOFF2 font files (`Space Grotesk`, `Inter`, `JetBrains Mono`) in `web/fonts/`.
- Added hardware readiness pill from `GET /api/system/profile`, selectable output cards, collapsible advanced spatial parameters, live telemetry & console controls (`Copy`, `Expand/Collapse`), dominant `Spatial Preview` viewport, and searchable `Spatial Library`.
- Fixed HTTP poll serialization race during Brush `_tiles/` cleanup and added transient poll retry resilience.

### Ultra-Fast, Quality-Preserving Reconstruction Engine (`core/`)
- Added adaptive hardware controller (`core/controller.py`), strict registration/NavMesh quality gate (`core/quality_gate.py`), and `Ultra-Fast` preset (`QUALITIES["ultra"]`).
- Added motion-aware keyframe selection (`core/frames.py`) with automatic SfM recovery fallback.
- Implemented `mtime`-independent content stage caching (`core/cache.py`) using same-volume OS hardlinks across `frames`, `sfm`, and `fused` (including `fused.ply.vis`), cutting cached Nav-Ready Mesh rebuilds on a 10s HD clip to `14.37s`.
- Scaled COLMAP/OpenMVS worker threads to `14/16` cores (`NORMAL_PRIORITY_CLASS`) in Dedicated Mode and `--reduce-memory 0 --scales 2` for `RefineMesh` (`-34%` RefineMesh time in ablation).
- Fixed Brush 12-tile splitting explosion via `select_tile_plan()` (`core/tiles.py`), reducing 31.1s HD reconstruction from `100.2 min` (`high` baseline) to `10.74 min` full hybrid (`7.76 min` to Nav-Ready OBJ).
- Enabled progressive Nav-Ready Mesh delivery + background Gaussian Splat training.

### Spatial Navigation, POIs, Mapping & AR (`navigation/`, `viewer/navigation/`)
- Integrated Recast & Detour (`@recast-navigation/*` v0.44.0) WASM NavMesh pipeline with automatic floor/ceiling separation (`navmesh.bin`).
- Implemented persistent scene POIs (`pois.json`) with Fuse.js fuzzy search, automatic `floor_map.png` + `occupancy_grid.json` map generation, synchronized live minimap, full-screen indoor map, collision-constrained Walk Mode, turn-by-turn routing, static bundle exporter (`navigation.static_export`), and mobile AR companion (`viewer/ar.html`, pending physical venue validation).

---

## Upstream Foundation
- Derived from `yahyio/video-3d-map` (MIT License): local Windows video/photo SfM + CUDA PatchMatch + OpenMVS + Brush reconstruction pipeline, PySide6 desktop GUI (`app.py`), web server (`web_app.py`), HTTPS phone capture pairing (`capture/`), and Three.js + Spark 3D viewer (`viewer/`).
