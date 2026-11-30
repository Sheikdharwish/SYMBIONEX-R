# Changelog

All notable engineering milestones in **SYMBIONEX-R** by **TECH AVERIX** are documented below.

---

## [1.1.0] — 2026-12-01 · Public Cloud Showcase & Production Deployment

### GitHub Repository & Vercel Production Delivery
- Published source repository cleanly to **https://github.com/Sheikdharwish/SYMBIONEX-R** (`main` branch, preserving upstream attribution, licences, and omitting local captures/work/caches/secrets).
- Extended [`navigation/static_export.py`](navigation/static_export.py) to support single-scene & multi-scene exports, metadata path sanitization, `vercel.json` / `scenes.json` / `ASSET_MANIFEST.json` generation, lossless-geometry binary `.glb` packaging for large Wavefront OBJs (`836,399` triangles in `49.35 MiB`), and a dedicated **Public Cloud Workstation Dashboard** (`deploy/vercel/index.html`) without modifying original `projects/` files.
- Enabled `.glb`/`.spz` loading via vendored Three.js `GLTFLoader.js` inside [`viewer/index.html`](viewer/index.html), added browser-side Recast WASM static route computation to [`viewer/ar.html`](viewer/ar.html), and refined static-mode POI `localStorage` and UI hints in [`viewer/navigation/studio.js`](viewer/navigation/studio.js).
- Added [`tests/test_static_export.py`](tests/test_static_export.py) (raising automated suite coverage to **`70 / 70`** passing tests).
- Deployed and verified live production application on Vercel at **https://symbionex-r.vercel.app**.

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
