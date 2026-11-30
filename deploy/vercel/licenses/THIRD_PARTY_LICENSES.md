# Third-Party Open-Source Licenses & Acknowledgments

**SYMBIONEX-R** (developed and extended by **TECH AVERIX**, Chennai Institute of Technology, Chennai) builds upon the open-source libraries, engines, fonts, and upstream projects cataloged below.

Full text copies of bundled JavaScript/WebAssembly frontend dependency licenses are preserved verbatim under [`viewer/vendor/LICENSES/`](viewer/vendor/LICENSES/) and [`web/fonts/LICENSES.txt`](web/fonts/LICENSES.txt).

---

## 1. Upstream Application Foundation

| Component | Source Repository | Copyright / Maintainer | License | Role in SYMBIONEX-R |
| --- | --- | --- | --- | --- |
| **video-3d-map** | `https://github.com/yahyio/video-3d-map` | Copyright (c) 2026 `yahyio` | MIT | Base Python reconstruction pipeline (`core/`), PySide6 desktop GUI (`app.py`), web server foundation (`web_app.py`), phone capture server (`capture/`), and base 3D viewer (`viewer/`) |

---

## 2. Bundled Frontend Runtime Dependencies (`viewer/vendor/` & `web/fonts/`)

| Component | Version | Copyright Notice | License | Bundled Path |
| --- | --- | --- | --- | --- |
| **Three.js** | `0.180.0` | Copyright (c) 2010–2025 three.js authors | MIT | `viewer/vendor/three/` |
| **Spark (`@sparkjsdev/spark`)** | `2.2.0` | Copyright (c) 2025 WORLD LABS TECHNOLOGIES, INC. | MIT | `viewer/vendor/spark/` |
| **recast-navigation-js** (`@recast-navigation/*`) | `0.44.0` | Copyright (c) 2025 Isaac Mason | MIT | `viewer/vendor/recast/` |
| **Recast & Detour** (`recastnavigation/recastnavigation`) | Upstream WASM | Mikko Mononen / Recast Navigation contributors | Zlib | Compiled inside `@recast-navigation/wasm` |
| **Fuse.js** | `7.5.0` | Copyright Kiro Risk (`krisk/Fuse`) | Apache-2.0 | `viewer/vendor/fuse/` |
| **qrcode-generator** | `1.4.4` | Copyright (c) 2009 Kazuhiko Arase | MIT | `viewer/vendor/qrcode/` |
| **Space Grotesk** (`@fontsource/space-grotesk`) | `5.1.1` | Florian Karsten | SIL OFL 1.1 | `web/fonts/space-grotesk-latin-*.woff2` |
| **Inter** (`@fontsource/inter`) | `5.1.1` | Rasmus Andersson | SIL OFL 1.1 | `web/fonts/inter-latin-*.woff2` |
| **JetBrains Mono** (`@fontsource/jetbrains-mono`) | `5.1.1` | JetBrains s.r.o. | SIL OFL 1.1 | `web/fonts/jetbrains-mono-latin-*.woff2` |

---

## 3. External Reconstruction Binaries (Downloaded via `setup_tools.py` into `tools/`)

These prebuilt executables are downloaded locally by `setup_tools.py` from their official upstream releases (`gitignored`, not redistributed in source commits) and executed strictly as external OS subprocesses:

| Binary Engine | Version | Upstream Repository | License | Usage & Distribution Notice |
| --- | --- | --- | --- | --- |
| **COLMAP** | `4.2.0` (`cuda` / `nocuda`) | `colmap/colmap` | BSD (3-Clause) | Camera pose estimation (SfM) and CUDA PatchMatch dense stereo |
| **OpenMVS** | `2.4.0` (Win64 x64) | `cdcseacave/openMVS` | AGPL-3.0 | Dense meshing (`ReconstructMesh`), mesh refinement (`RefineMesh`), and UV texturing (`TextureMesh`). Note: any networked distribution embedding OpenMVS must observe AGPL-3.0 terms. |
| **Brush** | `0.3.0` (`brush_app.exe`) | `ArthurBrussee/brush` | Apache-2.0 | WGPU/Vulkan 3D Gaussian Splatting training |
| **FFmpeg / FFprobe** | Latest Win64 GPL release | `BtbN/FFmpeg-Builds` / `FFmpeg` | GPL-3.0 / GPL | Video frame extraction (`-hwaccel cuda` NVDEC / CPU) and stream probing. Note: GPL binaries are kept outside version control and fetched locally by the user. |

---

## 4. Python Runtime Packages (`requirements.txt`)

| Package | Requirement | License | Role |
| --- | --- | --- | --- |
| **PySide6** | `>=6.7` | LGPL-3.0 / GPL-3.0 (Qt for Python) | Desktop GUI (`app.py`) |
| **NumPy** | `>=1.26` | BSD-3-Clause | Geometry, matrix orientation, and frame math |
| **SciPy** | `>=1.11` | BSD-3-Clause | Spatial KD-trees and optimization |
| **Pillow** | `>=10.0` | HPND | Image normalization, Laplacian sharpness, UV texture baking, floor map PNG rendering |
| **cryptography** | `>=42.0` | Apache-2.0 / BSD-3-Clause | Self-signed HTTPS TLS certificate generation for local LAN capture (`capture/server.py`) |
