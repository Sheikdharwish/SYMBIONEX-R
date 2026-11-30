# SYMBIONEX-R Performance Benchmarks & Validation

**Test Workstation:** Windows 11 x64 · AMD Ryzen 7 260 (8c / 16t, 3801 MHz) · 15.28 GB RAM · NVMe SSD · NVIDIA GeForce RTX 5050 Laptop GPU (8,151 MiB VRAM, Driver `596.13`, CUDA `13.2`).  
Full telemetry JSON: [`../performance_benchmarks.json`](../performance_benchmarks.json) and [`../SYMBIONEX_R_ULTRA_FAST_RECONSTRUCTION_REPORT.md`](../SYMBIONEX_R_ULTRA_FAST_RECONSTRUCTION_REPORT.md).

## End-to-End Controlled & Historical Comparison

| Capture | Baseline (`high`) | Optimized **`ultra`** Fresh | Nav-Ready Mesh Time | Speedup (Mesh / Total) | Quality & NavMesh Gate |
| --- | ---: | ---: | ---: | ---: | --- |
| **31.1s HD** (`2560×1440`) | `100.2 min` (`6,012s`) | **`10.74 min`** (`644.54s`) | **`7.76 min`** (`465.65s`) | **`12.91×` / `9.33×`** | `69`/`64` reg · `226,590` tris · `22.444 m²` walkable · `15.38m` route OK |
| **59.9s Indoor** (`478×850`) | `39.6 min` (`2,376s`) | **`7.40 min`** (`444.14s`) | **`3.87 min`** (`232.08s`) | **`10.24×` / `5.35×`** | `132`/`73` reg · `160,761` tris · `33.445 m²` walkable · `6.75m` route OK |
| **10s HD Fresh** (`hd_10s.mp4`) | `10.9 min` (`655.85s`, MVS-only) | **`6.02 min`** (`361.00s`, Full Hybrid) | **`2.77 min`** (`166.41s`) | **`3.94×` vs MVS baseline** | `37`/`37` reg · `171,583` tris · `7.145 m²` walkable · `6.05m` route OK |
| **10s HD Cached** (`hd_10s_copy.mp4`) | `10.9 min` (`655.85s`) | **`3.73 min`** (`224.07s`) | **`14.37s`** | **`45.64×` vs baseline** (`11.58×` cold) | Cache hits `["frames", "sfm", "fused"]` · `171,583` tris preserved |

## Key Optimization Drivers Measured
1. **Brush Compact Tile Planning (`core/tiles.py`):** Stopped 12-tile splitting explosion on 63 overlapping corridor cameras (`~85 min` projected -> `177.70s` cohesive training).
2. **Motion-Aware Keyframing (`core/frames.py`):** Cut redundant stationary frames (`60 -> 37` on 10s HD, `125 -> 69` on 31s HD) while retaining 92.8–100% SfM registration.
3. **OpenMVS Threading & Priority (`core/mvs.py`, `core/tools.py`):** `14/16` threads + `NORMAL_PRIORITY_CLASS` + `--reduce-memory 0 --scales 2` reduced `RefineMesh` runtime by `34%` in ablation sweeps (`105.66s -> 69.71s`).
4. **Content-Aware Stage Caching (`core/cache.py`):** `mtime`-free hashing + same-volume OS hardlinks reduced Nav-Ready OBJ rebuilds from `166.41s` down to `14.37s`.
