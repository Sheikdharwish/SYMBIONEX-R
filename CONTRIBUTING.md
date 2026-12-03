# Contributing to SYMBIONEX-R

Thank you for helping improve **SYMBIONEX-R**! Please follow the guidelines below so changes stay reliable across local CUDA/OpenMVS workstations, Node/WASM NavMesh builders, and static Vercel browser deployments.

---

## Development Setup

1. Clone the repository and install Python dependencies (`Python 3.10+`, tested on `3.11`):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. Install Node.js `18+` so headless Recast/Detour checks (`navigation/recast_cli.mjs`) execute cleanly.
3. *(Optional for live reconstruction runs)* Install external engines via `python setup_tools.py` (or `--no-cuda`).

---

## Running Verification Checks

Run the full automated suite before opening a pull request:

```powershell
python -m unittest discover -s tests -v
```

Coverage spans:
- `tests/test_capture.py` — Guided HTTPS capture auth/upload validation and photo blur filtering
- `tests/test_core.py` — Frame scoring, SfM CUDA fallback, MVS, orientation alignment, mesh cleanup, tiled Splat budgets
- `tests/test_optimization.py` — Content-addressed cache fingerprints, progressive job telemetry, quality gates
- `tests/test_navigation.py` — Coordinate transforms, Recast WASM NavMesh floor/island pruning, POI & route HTTP APIs
- `tests/test_static_export.py` — GLB quantization, path sanitization, and static Vercel manifest verification
- `tests/test_web_app.py` / `tests/test_web_frontend.py` — Local HTTP keep-alive uploads, status APIs, UI & font contracts

---

## Updating Frontend Dependencies

Runtime browser modules in `viewer/vendor/` (`three`, `@sparkjsdev/spark`, `@recast-navigation/*`, `fuse.js`, `qrcode-generator`) are pre-bundled so end users never need Node/npm just to open the studio. If you update `viewer/vendor_src/package.json`, regenerate `viewer/vendor/` cleanly with:

```powershell
cd viewer\vendor_src
npm install
node build_vendor.mjs
```

Keep generated open-source license copies under `viewer/vendor/LICENSES/` up to date.

---

## Pull Request Expectations

- **Documentation truthfulness:** Keep claims, paths, presets, and CLI flags strictly aligned with `core/`, `navigation/`, `web_app.py`, and `app.py`.
- **No secrets or generated build artifacts:** Never commit `.env`, `.pem`/`.key` certificates, `tools/`, `projects/`, `captures/`, or temporary `.log` files.
- **Preserve upstream notices:** Retain MIT attributions and third-party license headers in [LICENSE](LICENSE), [NOTICE.md](NOTICE.md), and [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
- **Static export discipline:** If updating `deploy/vercel/`, verify outputs with `python -m navigation.static_export` and ensure bundle sizes comply with hosting limits.
