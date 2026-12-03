# Spatial Navigation, NavMesh & Wayfinding Reference — SYMBIONEX-R

**SYMBIONEX-R** converts reconstructed 3D surfaces into metric walkable navigation spaces across Python preprocessing (`navigation/`), Node.js headless Recast building (`navigation/recast_cli.mjs`), and browser WebAssembly execution (`viewer/navigation/`).

---

## 1. Canonical Coordinate System (`navigation/coords.py`, `viewer/navigation/coords.js`)

Reconstructed outputs use a shared right-handed metric space:
- **Up axis:** `+Y` (`y = 0.0` aligns to the dominant estimated floor surface from `core/orient.py`).
- **Units:** Meters (`1.0` world unit = `1.0 m`, scaled cleanly by `scale_calibration.json` when two-point calibration is applied).
- **Synchronized Views:** Camera poses, 3D POI anchors/approach points, Recast Detour waypoints, 2D `floor_map.png` pixels, Live Floor Map minimap markers, and AR marker frames share identical coordinates without axis drift.

---

## 2. Recast NavMesh Generation (`navigation/navmesh.py`, `navigation/recast_cli.mjs`)

Immediately after `model.obj` completes (even before 3D Gaussian Splat training finishes), `navigation/storage.py` runs floor/obstacle analysis and invokes `@recast-navigation/wasm 0.44.0`:

### Verified Default `NavParams` (`navigation/navmesh.py`)

| Parameter | Default Value | Purpose |
| --- | --- | --- |
| `agent_radius_m` | `0.22 m` | Wall and obstacle clearance radius for pedestrian capsules |
| `agent_height_m` | `1.65 m` | Minimum vertical headroom beneath arches, signs, or lintels |
| `max_climb_m` | `0.20 m` | Maximum step/threshold height traversable |
| `max_slope_deg` | `35.0°` | Maximum walkable incline angle |
| `cell_size_m` | `0.05 m` | Voxelization X/Z grid resolution (`5 cm`) |
| `cell_height_m` | `0.05 m` | Voxelization Y height step (`5 cm`) |
| `min_island_area_m2` | `0.35 m²` | Prunes tiny disconnected triangles during BFS island filtering |
| `max_floor_elevation_delta_m` | `0.45 m` | Discards non-floor surfaces (tabletops, elevated shelves, roofs) above floor plane |

`analyzeAndPruneComponents()` inside `navigation/recast_cli.mjs` performs connected-component BFS across Detour polygons and strips spurious elevated or tiny surface islands before writing `navmesh.bin`.

---

## 3. Points of Interest (`navigation/pois.py`) & Fuzzy Search (`viewer/navigation/poi-search.js`)

Each POI record stores both a visual **3D anchor** (where the object sits) and a **walkable approach coordinate** projected onto the nearest NavMesh polygon so route generation always ends safely on navigable floor space.

Supported categories (`POI_CATEGORIES` in `navigation/pois.py`):
`Entrance`, `Exit`, `Classroom`, `Meeting Room`, `Workstation`, `Desk`, `Reception`, `Equipment`, `Restroom`, `Emergency Exit`, `Staircase`, `Elevator`, `Doorway`, `Custom`.

In the browser studio, `Fuse.js 7.5.0` indexes POI names, aliases, categories, and descriptions for instant client-side filtering.

---

## 4. Obstacle-Aware Route & Turn-by-Turn Instructions (`navigation/routes.py`)

`generate_turn_instructions()` smooths raw Detour path waypoints by collapsing collinear micro-segments below `0.15 m`, computes consecutive segment vectors in the horizontal `X-Z` plane (`DEFAULT_WALK_SPEED_MPS = 1.25 m/s`), and classifies turn angles (`angle_deg`) deterministically:

| Angular Deviation `|angle_deg|` | Generated Maneuver |
| --- | --- |
| First segment | `start` (*"Head straight for X.X m"*) |
| `< 22.0°` | `straight` (*"Continue straight for X.X m"*) |
| `22.0°` to `< 58.0°` | `bear_left` / `bear_right` (*"Bear left/right, then walk X.X m"*) |
| `58.0°` to `< 128.0°` | `turn_left` / `turn_right` (*"Turn left/right and walk X.X m"*) |
| `>= 128.0°` | `sharp_left` / `sharp_right` (*"Make a sharp left/right turn and walk X.X m"*) |
| Final waypoint | `arrive` (*"Arrive at <Destination>"*) |

In the browser (`viewer/navigation/navmesh-worker.js`), the serialized `navmesh.bin` executes Detour pathfinding directly inside a Web Worker so UI responsiveness stays smooth during real-time `Walk Nav` or `Indoor Map` navigation.
