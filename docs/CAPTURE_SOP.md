# SYMBIONEX-R Indoor Capture Standard Operating Procedure (SOP)

## 1. Pre-Capture Preparation
- **Lighting:** Turn on room lighting for bright, even illumination. Turn off flickering screens or intense spotlights where practical.
- **File Transfer Quality:** Prefer original camera files via USB cable or local Wi-Fi transfer rather than compressed social/messaging app forwards (videos below `1080 px` short side trigger an automatic resolution warning).
- **Clear Floor Visibility:** Capture hallways, doorways, and floor junctions clearly so Recast NavMesh voxelization builds connected walkable floor regions.

## 2. Indoor Walkthrough Movement Pattern
- **Speed:** Walk slowly (~1–2 seconds per step) keeping turns smooth and deliberate to avoid motion blur.
- **Side-Stepping Over Spinning:** Translate sideways along walls (crab-walk) instead of pivoting cleanly in place; translation provides essential baseline parallax for Structure-from-Motion and CUDA dense stereo.
- **Overlap & Multi-Angle Coverage:** Maintain roughly 70–80% overlap between views. Scan corners, room transitions, desks, and landmarks from 2–3 angles.
- **Reflective / Textureless Surfaces:** Avoid lingering solely on mirrors, bare glass walls, or featureless blank drywall without nearby textured landmarks.

## 3. Photo vs. Video Inputs
- **Video Mode:** Best captured at `1080p` or `1440p/4K`, `30 fps`, landscape or portrait held steady.
- **Multi-Image Mode:** Upload at least `8` sharp overlapping photos (or use the guided 24-sector Wi-Fi **Scan Guide** via `Launch_SYMBIONEX_R.bat` -> **Capture with Phone**).

## 4. Metric Scale Reference (`Camera height`)
- Walking indoors at chest/eye level: set **`1.5 m`** (default).
- Tabletop object scan: set **`0.3`–`0.4 m`**.
- Interactive fine adjustment after reconstruction: use **Calibrate Scale** inside **SYMBIONEX-R Navigation Studio** to measure a known distance between two floor/wall points.
