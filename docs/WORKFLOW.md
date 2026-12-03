# End-to-End Application Workflow — SYMBIONEX-R

This document walks through all five operational workflows in **SYMBIONEX-R**, from capturing raw indoor video to navigating reconstructed digital twins on desktop and mobile browsers.

---

## Workflow 1 — Video / Photo Reconstruction in Local Studio (`web_app.py`)

```mermaid
flowchart LR
    A["1. Select Video or 8+ Photos"] --> B["2. Choose Quality & Outputs (Mesh / Splat)"]
    B --> C["3. Keyframes -> COLMAP SfM -> Quality Gate"]
    C --> D["4. OpenMVS Mesh + NavMesh Ready (Progressive)"]
    D --> E["5. Brush 3DGS Training -> Complete Scene"]
```

1. Start the local workstation server:
   ```powershell
   python web_app.py --host 127.0.0.1 --port 8766
   ```
2. Open `http://127.0.0.1:8766/` in Chrome or Edge.
3. Verify the top-right status badges show your detected hardware (e.g., `NVIDIA GeForce RTX 5050 Laptop GPU`) and no missing tools.
4. **01 — Import Capture:** Drag and drop a smooth walkthrough video (`.mp4`, `.mov`, `.m4v`, `.avi`, `.mkv`, `.webm`) or a batch of 8+ photographs (`.jpg`, `.jpeg`, `.png`, `.webp`). See `docs/CAPTURE_SOP.md` for overlap and lighting best practices.
5. **02 — Configure Reconstruction:**
   - **Outputs:** Select `Textured Mesh`, `Gaussian Splat`, or both.
   - **Quality Preset:** Choose `Ultra-Fast` (`ultra` — recommended for RTX 5050 speed), `Fast` (`fast`), `Balanced` (`normal`), or `Max Quality` (`high`).
   - **Resource Mode:** `auto` (adaptive telemetry planner), `low` (memory-conservative), or `high` (maximum threads).
   - **Camera Height:** Set approximate capture elevation (e.g., `1.5` m for standing room scans, `0.4` m for tabletop scans) for initial metric alignment.
   - **Options:** Keep **Stage Cache** enabled for fast re-runs and **Progressive Preview** enabled to explore the textured mesh + NavMesh as soon as Stage 3 finishes while Brush finishes training the Gaussian Splat.
6. Click **Upload & Create 3D Model** and monitor real-time stage ETAs, hardware utilization, and structured logs in the live telemetry rail.

---

## Workflow 2 — Wi-Fi Phone Capture Mode (`app.py` + `capture/server.py`)

Use the desktop application when you want live guided overlap capture straight from an Android/iOS browser over local Wi-Fi:

1. Launch `python app.py` (or `Launch_SYMBIONEX_R.bat`).
2. Start the embedded LAN HTTPS Capture Server (`port 8443` by default; uses a self-signed TLS certificate auto-generated per LAN IP by `capture/server.py` so mobile Chrome exposes camera/motion sensors).
3. Scan the displayed QR code (or visit `https://<LAN-IP>:8443`) from your phone on the same Wi-Fi network and accept the local certificate prompt.
4. Follow the guided overlap overlay to capture room (`1.5` m height) or object (`0.4` m height) photos directly into `captures/<session_id>/`, then trigger reconstruction without copying files manually over USB.

---

## Workflow 3 — 3D Inspection, NavMesh Tuning & POI Authoring (`viewer/index.html`)

Once a scene completes (or when browsing any scene on `https://symbionex-r.vercel.app`):

1. **Switch View Modes:**
   - `Orbit`: Inspect the whole structure (`drag`: orbit, `right-drag`: pan, `scroll`: zoom).
   - `Explore (F)` / `Walk Nav`: First-person pedestrian eye-level navigation (`WASD` / arrow keys) constrained against walkable surfaces.
   - `Indoor Map`: Full-screen top-down 2D map showing floor polygons, walls/obstacles, POIs, and click-anywhere route computation.
   - `View: Splat / Mesh`: Toggle seamlessly between the crisp textured mesh (`.glb`/`.obj`) and the photorealistic 3D Gaussian Splat (`.spz`/`.ply`) when both assets exist.
2. **Manage Points of Interest (`POIs` drawer):**
   - Search POIs instantly via fuzzy search (`Fuse.js 7.5.0`) or filter by category (`Entrance`, `Classroom`, `Workstation`, `Restroom`, `Elevator`, `Custom`, etc.).
   - Click **+ Add POI** to pick a 3D anchor + walkable approach point directly on the mesh, add aliases/descriptions, and export/import `pois.json`. (On the public static showcase, visitor edits save to browser `localStorage`; in Local Studio they persist via `POST /api/scenes/<id>/pois` to disk.)
3. **Compute Walkable Routes (`Navigate` drawer):**
   - Click **Navigate** on any POI (or click any point on the **Indoor Map** / **Live Floor Map** minimap).
   - Recast/Detour WASM computes an obstacle-aware shortest path and renders the 3D gold corridor ribbon, minimap trace, remaining distance, estimated walking time (`1.25 m/s` default), and turn-by-turn maneuver instructions.
4. **Calibrate Metric Scale & NavMesh (`Settings` drawer):**
   - Use **Measure 2 Pts** on a known real-world doorway or corridor span, enter the actual length in meters, and click **Apply** to rescale distances and regenerate the NavMesh.
   - Tune `Agent Radius`, `Agent Height`, `Max Climb`, `Max Slope`, and `Voxel Cell Size`, or enable **Show NavMesh** / **Show Obstacle Boundaries** diagnostics to inspect walkable polygons (`Recast/Detour` WASM overlay).

---

## Workflow 4 — Mobile AR Companion (`viewer/ar.html`)

To launch mobile companion navigation (`AR` tab in the Studio or `Mobile AR` button on any scene card):

1. Open the generated QR handoff link or navigate directly to:
   `https://symbionex-r.vercel.app/viewer/ar.html?scene=<scene_id>&static=1`
2. Select a registered venue reference marker (`ar_markers.json`) and tap **Localize at Selected Marker** to establish the user's current pose in metric floor coordinates.
3. Search or pick a destination POI and tap **Compute Walkable AR Route** to view distance, ETA, floor-aligned path overlay, and turn-by-turn guidance.

> **Current AR Implementation Scope & Limitation:**  
> Marker-coordinate localization, Detour route computation, orientation-sensor listener hooks, and tracking-loss safety pauses are implemented in `viewer/ar.html`. Continuous physical camera WebXR / visual relocalization inside a live venue requires on-site physical calibration with printed fiducials and compatible mobile browser hardware, and is documented as partially implemented for on-site field testing.

---

## Workflow 5 — Public Cloud Showcase Export (`navigation/static_export.py`)

When publishing newly reconstructed local scenes to `https://symbionex-r.vercel.app`:

1. Ensure the desired scenes under `projects/<scene_id>/` have completed `output/` and `navigation/` bundles.
2. Run the static exporter to compress `.obj` textures (`<= 2048px`), generate `KHR_mesh_quantization` `.glb` files, compress `splat.ply` into `.spz`, copy navigation files, and rebuild `deploy/vercel/scenes.json` and `deploy/vercel/index.html`:
   ```powershell
   python -m navigation.static_export --scenes <id1> <id2> --out deploy/vercel --max-tex 2048
   ```
3. Verify `deploy/vercel/` stays within Git/Vercel asset limits (`static_export.py` reports per-scene MB and compression ratios) and test locally by serving `deploy/vercel` before deploying with Vercel (`Root Directory: deploy/vercel`, `Framework Preset: Other`).
