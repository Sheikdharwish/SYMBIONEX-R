# SYMBIONEX-R Spatial Navigation, POIs & Indoor Mapping

## 1. Recast & Detour NavMesh (`navigation/navmesh.py`)
- Reads `projects/<scene>/output/model.obj` (already metric Y-up calibrated) without altering original mesh files.
- Filters upward ceiling caps and elevated isolated islands (tabletops/shelves) above pedestrian clearance so only valid traversable floor triangles form the navigation mesh (`navmesh.bin`).
- Generates region counts (`walkable_regions_count`), total area (`walkable_area_m2`), and polygon metadata (`navigation_metadata.json`).

## 2. Points of Interest (`navigation/pois.py` & `viewer/navigation/poi-search.js`)
- POIs can be placed by clicking reconstructed surfaces in either Textured Mesh or Gaussian Splat mode (`model.obj` acts as an invisible raycast surface when viewing `splat.ply`).
- Each POI stores both `visual_position` (exact clicked object/landmark anchor) and `nav_position` (snapped nearest walkable point on `navmesh.bin`), persisting safely in `projects/<scene>/navigation/pois.json` across restarts.
- Offline fuzzy search is powered by bundled Fuse.js `7.5.0`.

## 3. Indoor Maps, Minimap & Walk Guidance
- `navigation/mapgen.py` slices floor/obstacle occupancy grids (`occupancy_grid.json`) and exports crisp top-down PNG plans (`floor_map.png`).
- `viewer/navigation/minimap.js` mirrors live avatar coordinates & yaw; `viewer/navigation/fullmap.js` provides full-screen interactive route destination picking.
- `Walk Nav` enforces Detour `moveAlongSurface` collision walls and draws a gold floor route ribbon with automatic off-route recalculation.
