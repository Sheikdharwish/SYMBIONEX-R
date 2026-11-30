# SYMBIONEX-R Static Public Deployment & Mobile AR Companion

## 1. Standalone Static Deployment (`navigation/static_export.py`)
Package any completed scene into a self-contained static website with zero runtime Python, COLMAP, OpenMVS, or GPU dependencies:

```bash
python -m navigation.static_export <scene_id> dist_public
```

The exported folder includes:
- Copied scene `output/` (`model.obj`, textures, `splat.ply`, `splat_frame.json`) and `navigation/` (`navmesh.bin`, `pois.json`, `floor_map.png`, `navigation_metadata.json`)
- Offline frontend runtime bundles under `viewer/vendor/` & `viewer/navigation/`
- Branded entry page (`index.html`) + `static_manifest.json`

## 2. Mobile AR Companion (`viewer/ar.html`)
- Shares the exact coordinate system, POI database, and Recast route backend via `/api/scenes/<scene_id>/ar` and `/api/scenes/<scene_id>/ar/markers` (also compatible with static exported JSON bundles via `?static=1`).
- Implements live mobile camera feed overlay, heading compass HUD, distance-to-next-turn prompt, reference marker anchoring, and tracking-loss safety pause.
- **Validation Status:** Backend persistence APIs and desktop browser scripts are tested; live physical smartphone camera tracking in real indoor spaces remains pending field validation.
