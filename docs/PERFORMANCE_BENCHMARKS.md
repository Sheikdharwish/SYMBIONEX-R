# Performance Benchmarks & Published Scene Catalog — SYMBIONEX-R

All reconstruction timings and published asset telemetry below are measured directly on local hardware (`performance_benchmarks.json`) and recorded inside the deployed manifest (`deploy/vercel/scenes.json`).

---

## 1. Reference Workstation Hardware (`performance_benchmarks.json`)

| Component | Verified Specification |
| --- | --- |
| **CPU** | AMD Ryzen 7 260 w/ Radeon 780M Graphics (`8c / 16t`, `14` dedicated worker threads) |
| **System RAM** | `15.28 GB` |
| **GPU** | NVIDIA GeForce RTX 5050 Laptop GPU (`8151 MB` VRAM, CUDA + Vulkan WGPU) |

---

## 2. Controlled Pipeline Benchmarks (`ultra` vs `normal` / `high`)

Measured end-to-end across hybrid reconstruction (`Mesh + NavMesh + 3D Gaussian Splat`) comparing cold runs, cached re-runs (`core/cache.py`), and historical baselines:

| Test Case | Quality Preset | Frames (Reg / Total) | Triangles | Mesh + NavMesh Ready (`progressive_mesh_s`) | NavMesh Time | Full Total Runtime | Cache Hits |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **10s HD Walkthrough (`hd_10s` Fresh)** | `ultra` | `37 / 37` | `171,583` | `166.41 s` (`2.77 min`) | `0.88 s` | `361.0 s` (`6.02 min`) | `[]` |
| **10s HD Walkthrough (`hd_10s` Cached)** | `ultra` | `37 / 37` | `171,583` | `14.37 s` (**`-91.4%`**) | `0.81 s` | `224.07 s` (`3.73 min`) | `frames`, `sfm`, `fused` |
| **31s HD Walkthrough (`hd_31s` Fresh)** | `ultra` | `64 / 69` | `226,590` | `465.65 s` (`7.76 min`) | `1.03 s` | `644.54 s` (`10.74 min`) | `[]` |
| **60s Indoor Scan (`indoor_60s` Fresh)** | `ultra` | `73 / 132` | `160,761` | `232.08 s` (`3.87 min`) | `0.82 s` | `444.14 s` (`7.40 min`) | `[]` |
| **Controlled Baseline (60 frames)** | `normal` | `60 / 60` | `254,988` | — | — | `304.56 s` (`5.08 min`) | — |
| **Controlled Baseline (80 frames)** | `normal` | `80 / 80` | `112,688` | — | — | `377.07 s` (`6.28 min`) | — |
| **Controlled Baseline (60 frames, Mesh High)** | `high` | `60 / 60` | `352,822` | — | — | `655.85 s` (`10.93 min`) | — |
| **Historical Full Run (`125` frames Corridor)** | `high` | `114 / 125` | `595,817` | — | — | `100.2 min` | — |
| **Historical Full Run (`239` frames Hall)** | `high` | `133 / 239` | `481,180` | — | — | `39.6 min` | — |

### Stage-Level Timing Breakdown (`hd_10s` Fresh vs Cached)
- **Fresh Run (`360.86 s` total):** Frames `1.33 s` → COLMAP SfM `11.34 s` → OpenMVS Dense + Mesh (`patch_match_s 131.92 s`, `fusion 4.32 s`, `interface 3.96 s`, `reconstruct 4.35 s`, `clean 0.04 s`, `texture 8.40 s`) = `153.0 s` → Orient `0.53 s` → NavMesh `0.88 s` → Brush 3DGS (`15k` steps) `193.56 s`.
- **Cached Re-Run (`223.91 s` total):** Frames `0.04 s` + SfM `0.04 s` + MVS from fused cache `13.75 s` → Inspectable 3D Mesh & Walkable NavMesh available in **`14.37 s`**.

---

## 3. Published Vercel Spatial Library (12 Live Scenes)

Exported with `navigation/static_export.py` using `KHR_mesh_quantization` `.glb` meshes (`--max-tex 2048`), `.spz` Gaussian Splats, and WASM NavMeshes (`166.08 MB` scene payloads; `176.68 MB` / `319` files total across `deploy/vercel/`):

| Scene Title | Scene ID | Preset | Triangles | Registered | Walkable Area | POIs | Bundle Size | Formats |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| CIT Campus — Main Corridor & Register Office *(Default)* | `college_cit_20261130-182125` | `Normal` | `836,399` | `300 / 300` | `87.125 m²` | `2` | `29.51 MB` | `GLB`, `NavMesh` |
| CIT Block Corridor — Room 418 & Lift *(Featured Splat)* | `test_1_20261130-174247` | `Ultra` | `478,480` | `162 / 167` | `10.479 m²` | `4` | `24.15 MB` | `GLB`, `SPZ 3DGS`, `NavMesh` |
| TECH AVERIX AR Capture Showcase | `AR_Navigation_TECH_AVERIX_20261130-165644` | `Ultra` | `8,919` | `179 / 179` | — | `0` | `8.45 MB` | `GLB`, `SPZ 3DGS` |
| Indoor Hall & Passage | `WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261130-164116` | `Ultra` | `157,590` | `74 / 132` | `96.514 m²` | `0` | `10.22 MB` | `GLB`, `SPZ 3DGS`, `NavMesh` |
| Indoor Walkway & Kit Zone | `WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261130-114333` | `Fast` | `133,538` | `43 / 47` | `17.015 m²` | `2` | `5.34 MB` | `GLB`, `SPZ 3DGS`, `NavMesh` |
| Indoor Walkway Scan | `WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261129-174529` | `Normal` | `212,122` | `74 / 80` | `6.382 m²` | `2` | `7.54 MB` | `GLB`, `NavMesh` |
| Large Hall & Corridor | `WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261129-214829` | `High` | `481,180` | `133 / 239` | `114.476 m²` | `0` | `19.95 MB` | `GLB`, `SPZ 3DGS`, `NavMesh` |
| Indoor Hall Reconstruction | `WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261129-184403` | `Normal` | `270,608` | `67 / 120` | `62.380 m²` | `0` | `9.70 MB` | `GLB`, `NavMesh` |
| Long Indoor Wing | `WhatsApp_Video_2026-11-29_at_3_05_58_PM_20261129-175611` | `Fast` | `488,896` | `60 / 83` | `90.086 m²` | `0` | `17.49 MB` | `GLB`, `NavMesh` |
| Corridor Multi-Material Scan | `WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261130-002355` | `High` | `595,817` | `114 / 125` | `22.625 m²` | `0` | `22.45 MB` | `GLB`, `SPZ 3DGS`, `NavMesh` |
| Corridor Hybrid Scan | `WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261129-225810` | `Normal` | `172,822` | `72 / 80` | `3.953 m²` | `0` | `8.03 MB` | `GLB`, `SPZ 3DGS`, `NavMesh` |
| Multi-View Photo Batch (Path 1 & 2) | `20261129-150649-1ce1fd_20261129-150650` | `Normal` | `87,053` | `17 / 17` | `3.843 m²` | `2` | `3.25 MB` | `GLB`, `NavMesh` |

---

## 4. Client Runtime Telemetry (`https://symbionex-r.vercel.app`)

Observed live via Playwright desktop runtime (`1920 × 1080`, `college_cit_20261130-182125` & `WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261130-114333`):
- **GLB Compression Ratio:** `college_cit_20261130-182125` reduces from `106,713,824` bytes (`101.8 MiB`) `.obj` to `30,830,436` bytes (`29.4 MiB`) quantized `.glb`.
- **Browser Frame Rate & WASM NavMesh:** `165 fps` WebGL rendering; `213.5 ms` client-side Recast/Detour NavMesh diagnostics / initialization; `3.4 ms` interactive route computation (`3.6 m`, `3` waypoints).
