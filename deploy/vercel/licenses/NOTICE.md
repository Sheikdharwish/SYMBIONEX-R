# NOTICE — Provenance & Attribution

**SYMBIONEX-R — AI-Catalyzed Spatial Intelligence & Extended Reality Ecosystem**  
Developed and extended by **TECH AVERIX** (Chennai Institute of Technology, Chennai) for **Namma Space — Techfest 2026–27, IIT Bombay**.

---

## Upstream Provenance

SYMBIONEX-R builds upon **video-3d-map** (`https://github.com/yahyio/video-3d-map`), an open-source MIT-licensed local 3D reconstruction application created by `yahyio` (`Copyright (c) 2026 yahyio`). All original upstream copyright notices and the MIT [`LICENSE`](LICENSE) are preserved unchanged.

Original third-party open-source software, frontend bundles, fonts, and external reconstruction engines (including COLMAP, OpenMVS, Brush, FFmpeg, Three.js, Spark, recast-navigation-js / Recast & Detour, Fuse.js, qrcode-generator, Space Grotesk, Inter, and JetBrains Mono) remain the property of their respective authors and are governed strictly by their respective licenses documented in [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md) and [`viewer/vendor/LICENSES/`](viewer/vendor/LICENSES/).

---

## SYMBIONEX-R Extensions by TECH AVERIX

Building on top of the inherited local reconstruction foundation, **TECH AVERIX** engineered and integrated:

1. **Spatial Navigation & Recast Integration (`navigation/`, `viewer/navigation/`):** Automatic Recast NavMesh voxelization & Detour pathfinding (`navmesh.bin`), ceiling/elevated-island filtering, collision-aware pedestrian walk mode (`moveAlongSurface`), gold turn-by-turn 3D corridor routing, and off-route recovery.
2. **Spatial POIs, Search & Indoor Mapping (`navigation/pois.py`, `navigation/mapgen.py`, `viewer/navigation/`):** Raycast 3D POI placement (Mesh and Splat), persistent visual-anchor + walkable-approach records (`pois.json`), fuzzy search via Fuse.js, automatic `floor_map.png` / `occupancy_grid.json` generation, synchronized live minimap, full-screen indoor map, and optional metric scale calibration.
3. **Ultra-Fast Reconstruction Engine (`core/cache.py`, `core/controller.py`, `core/quality_gate.py`, `core/frames.py`, `core/tiles.py`):** Motion-aware intelligent keyframing with SfM fallback, adaptive GPU/CPU hardware control, 14-thread `NORMAL_PRIORITY_CLASS` OpenMVS execution, anti-explosion Brush Splat memory tiling, `mtime`-free content-aware stage caching, and progressive Nav-Ready OBJ delivery with empirical stage ETA telemetry.
4. **SYMBIONEX-R Spatial Intelligence Studio UI/UX (`web/`, `branding/`):** Full-width workstation dashboard interface, self-hosted SIL-OFL WOFF2 typography, SYMBIONEX-R logo & Obsidian/Champagne Gold visual system, technical pipeline console, and searchable Spatial Library.
5. **Mobile AR Companion & Static Public Deployment (`viewer/ar.html`, `navigation/static_export.py`):** Client-side reference-marker mobile AR preview endpoint (`/api/scenes/<id>/ar`) and standalone static web bundle exporter (`dist_public/`).
