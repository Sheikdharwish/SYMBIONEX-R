# SYMBIONEX-R System Architecture

## 1. Layered Workspace Design
1. **Capture & Web Studio Layer (`web/`, `web_app.py`, `app.py`, `capture/`):** Accepts local smartphone videos/photos and Wi-Fi guided phone captures (`https://<lan-ip>:8443`), manages reconstruction jobs, streams engine logs, and exposes live hardware/ETA telemetry via `/api/jobs/<id>` and `/api/system/profile`.
2. **Reconstruction Engine (`core/`):**
   - `frames.py` / `photos.py`: FFmpeg NVDEC/CPU extraction (`6 fps`, max `1920 px`), Laplacian sharpness scoring, motion-aware keyframing, and SfM recovery fallback (`recover_frames()`).
   - `sfm.py` / `retrieval.py`: COLMAP `4.2.0` GPU SIFT, exhaustive (`<= 120`) or 512-word TF-IDF BoW (`> 120`) matching, `view_graph_calibrator`, `global_mapper` + incremental fallback, orientation aligner, and `image_undistorter`.
   - `mvs.py` / `mesh_clean.py` / `meshio.py`: CUDA `patch_match_stereo` + `stereo_fusion` feeding OpenMVS `2.4.0` (`InterfaceCOLMAP`, `ReconstructMesh`, optional `RefineMesh`, `TextureMesh`) and `mesh_clean` (`>= 2%` main component filter).
   - `orient.py`: Manhattan/RANSAC leveling (`y = 0` floor) and metric scaling from `camera_height_m`.
   - `splat.py` / `tiles.py`: Memory/commit budget planner (`MIN_FREE_COMMIT_GB = 2.6`), compact anti-splitting planner (`select_tile_plan()`), NTFS directory-junction tiling, and Brush `0.3.0` Vulkan training.
   - `cache.py` / `controller.py` / `quality_gate.py`: `mtime`-independent stage cache (`frames`, `sfm`, `fused`), adaptive hardware plans (`ultra`/`normal`/`high`/`fast`), and registration/NavMesh validation gates.
3. **Spatial Navigation Layer (`navigation/`):** Recast/Detour WASM NavMesh generation (`navmesh.py`), `floor_map.png` & occupancy projection (`mapgen.py`), POIs (`pois.py`), corridor routing (`routes.py`), metric calibration (`scale.py`), and static exporter (`static_export.py`).
4. **3D Studio & AR Frontend (`viewer/`, `viewer/navigation/`):** Three.js + Spark hybrid visualization (`viewer/index.html`), Detour walk controller (`nav-engine.js`), Fuse.js POI search (`poi-search.js`), live minimap & full map (`minimap.js`, `fullmap.js`), and Mobile AR companion (`viewer/ar.html`).
