"""Builds a self-contained static public deployment bundle for SYMBIONEX-R (no Python, COLMAP, OpenMVS, or GPU needed).

Supports both single-scene exports and multi-scene static sites (e.g. Vercel):
    python -m navigation.static_export <scene_id> [output_dir]
    python -m navigation.static_export --scenes <id1> [<id2> ...] --out deploy/vercel [--raw]
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import shutil
import struct
import sys
from pathlib import Path
from typing import Any

import numpy as np

from core.tools import ROOT
from navigation.storage import EXAMPLE_SCENE_ID, resolve_scene_dirs

GITHUB_WARN_BYTES = 50 * 1024 * 1024
GITHUB_HARD_BYTES = 100 * 1024 * 1024
VERCEL_CLI_HOBBY_BYTES = 100 * 1000 * 1000

SAFE_META_IMAGES = (".png", ".jpg", ".jpeg", ".webp")


def _pad4(data: bytes, fill: bytes = b"\x00") -> bytes:
    rem = len(data) % 4
    return data if rem == 0 else data + fill * (4 - rem)


def _parse_mtl(mtl_path: Path) -> dict[str, Path]:
    """Extracts {material_name: texture_path} from a Wavefront .mtl file."""
    mapping: dict[str, Path] = {}
    if not mtl_path.is_file():
        return mapping
    current = "default"
    for raw in mtl_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        low = line.lower()
        if low.startswith("newmtl "):
            current = line.split(None, 1)[1].strip()
        elif low.startswith("map_kd "):
            tex_ref = line.split(None, 1)[1].strip().split()[-1]
            tex_path = (mtl_path.parent / tex_ref).resolve()
            if tex_path.is_file():
                mapping[current] = tex_path
    return mapping


def convert_obj_to_glb(obj_path: Path, glb_path: Path) -> dict[str, Any]:
    """Converts an OpenMVS/textured Wavefront OBJ + MTL into a lossless-geometry binary glTF 2.0 (.glb).

    Preserves exact float32 triangle vertices and embeds texture images cleanly without modifying source files.
    """
    verts: list[tuple[float, float, float]] = []
    uvs: list[tuple[float, float]] = []
    mtllib_name: str | None = None
    active_mat = "default"
    mat_faces: dict[str, tuple[list[int], list[int]]] = {}

    def _bucket(mat_name: str) -> tuple[list[int], list[int]]:
        if mat_name not in mat_faces:
            mat_faces[mat_name] = ([], [])
        return mat_faces[mat_name]

    with obj_path.open("r", encoding="utf-8", errors="ignore") as fp:
        for raw in fp:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("v "):
                p = line.split()
                if len(p) >= 4:
                    verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("vt "):
                p = line.split()
                if len(p) >= 3:
                    uvs.append((float(p[1]), float(p[2])))
            elif line.startswith("mtllib "):
                mtllib_name = line.split(None, 1)[1].strip()
            elif line.startswith("usemtl "):
                active_mat = line.split(None, 1)[1].strip()
            elif line.startswith("f "):
                tokens = line.split()[1:]
                if len(tokens) < 3:
                    continue
                parsed: list[tuple[int, int]] = []
                for tok in tokens:
                    sp = tok.split("/")
                    vi = int(sp[0])
                    vi = vi - 1 if vi > 0 else len(verts) + vi
                    if len(sp) > 1 and sp[1]:
                        vti = int(sp[1])
                        vti = vti - 1 if vti > 0 else len(uvs) + vti
                    else:
                        vti = -1
                    parsed.append((vi, vti))
                fv_list, fvt_list = _bucket(active_mat)
                for k in range(1, len(parsed) - 1):
                    for vi, vti in (parsed[0], parsed[k], parsed[k + 1]):
                        fv_list.append(vi)
                        fvt_list.append(vti)

    if not verts or not mat_faces:
        raise ValueError(f"OBJ '{obj_path}' contains no valid mesh geometry.")

    v_arr = np.asarray(verts, dtype=np.float32)
    vt_arr = np.asarray(uvs, dtype=np.float32) if uvs else None

    mtl_path = (obj_path.parent / mtllib_name) if mtllib_name else obj_path.with_suffix(".mtl")
    mat_textures = _parse_mtl(mtl_path)

    bin_chunks: list[bytes] = []
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    textures: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    primitives: list[dict[str, Any]] = []
    tex_cache: dict[Path, int] = {}
    byte_cursor = 0
    total_tris = 0

    def _append_view(raw_bytes: bytes, target: int | None = None) -> int:
        nonlocal byte_cursor
        padded = _pad4(raw_bytes)
        idx = len(buffer_views)
        view: dict[str, Any] = {"buffer": 0, "byteOffset": byte_cursor, "byteLength": len(raw_bytes)}
        if target is not None:
            view["target"] = target
        buffer_views.append(view)
        bin_chunks.append(padded)
        byte_cursor += len(padded)
        return idx

    for mat_name, (fv_list, fvt_list) in mat_faces.items():
        if not fv_list:
            continue
        fv_idx = np.asarray(fv_list, dtype=np.int64)
        pos_buf = np.ascontiguousarray(v_arr[fv_idx], dtype="<f4")
        total_tris += len(pos_buf) // 3

        pos_bv = _append_view(pos_buf.tobytes(), target=34962)
        pos_acc = len(accessors)
        accessors.append({
            "bufferView": pos_bv,
            "componentType": 5126,
            "count": int(len(pos_buf)),
            "type": "VEC3",
            "min": [float(x) for x in pos_buf.min(axis=0)],
            "max": [float(x) for x in pos_buf.max(axis=0)],
        })

        attrs: dict[str, int] = {"POSITION": pos_acc}
        fvt_idx = np.asarray(fvt_list, dtype=np.int64)
        has_uv = vt_arr is not None and len(fvt_idx) == len(pos_buf) and bool(np.all(fvt_idx >= 0))
        tex_path = mat_textures.get(mat_name)
        if has_uv:
            uv_gltf = np.array(vt_arr[fvt_idx], dtype=np.float32, copy=True)
            uv_gltf[:, 1] = 1.0 - uv_gltf[:, 1]  # OBJ bottom-left -> glTF top-left
            if float(uv_gltf.min()) >= 0.0 and float(uv_gltf.max()) <= 1.0:
                uv_data = np.clip(np.round(uv_gltf * 65535.0), 0, 65535).astype("<u2")
                uv_comp = 5123
                uv_norm = True
            else:
                uv_data = np.ascontiguousarray(uv_gltf, dtype="<f4")
                uv_comp = 5126
                uv_norm = False
            uv_bv = _append_view(uv_data.tobytes(), target=34962)
            uv_acc = len(accessors)
            uv_acc_obj: dict[str, Any] = {
                "bufferView": uv_bv,
                "componentType": uv_comp,
                "count": int(len(uv_data)),
                "type": "VEC2",
            }
            if uv_norm:
                uv_acc_obj["normalized"] = True
            accessors.append(uv_acc_obj)
            attrs["TEXCOORD_0"] = uv_acc

        mat_idx = len(materials)
        mat_def: dict[str, Any] = {
            "name": mat_name,
            "pbrMetallicRoughness": {"metallicFactor": 0.0, "roughnessFactor": 1.0},
            "doubleSided": True,
        }
        if tex_path and tex_path.is_file() and has_uv:
            if tex_path not in tex_cache:
                img_bytes = tex_path.read_bytes()
                mime = "image/png" if tex_path.suffix.lower() == ".png" else (
                    "image/webp" if tex_path.suffix.lower() == ".webp" else "image/jpeg"
                )
                img_bv = _append_view(img_bytes)
                img_idx = len(images)
                images.append({"bufferView": img_bv, "mimeType": mime})
                tex_idx = len(textures)
                textures.append({"sampler": 0, "source": img_idx})
                tex_cache[tex_path] = tex_idx
            mat_def["pbrMetallicRoughness"]["baseColorTexture"] = {"index": tex_cache[tex_path]}
        materials.append(mat_def)
        primitives.append({"attributes": attrs, "material": mat_idx, "mode": 4})

    gltf_doc: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "SYMBIONEX-R Static Deployment Exporter"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "ReconstructedMesh"}],
        "meshes": [{"name": "ReconstructedMesh", "primitives": primitives}],
        "materials": materials,
        "bufferViews": buffer_views,
        "accessors": accessors,
        "buffers": [{"byteLength": byte_cursor}],
    }
    if textures:
        gltf_doc["textures"] = textures
        gltf_doc["images"] = images
        gltf_doc["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]

    json_bytes = _pad4(json.dumps(gltf_doc, separators=(",", ":")).encode("utf-8"), b" ")
    bin_bytes = b"".join(bin_chunks)
    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)

    glb_path.parent.mkdir(parents=True, exist_ok=True)
    with glb_path.open("wb") as fp:
        fp.write(struct.pack("<III", 0x46546C67, 2, total_len))
        fp.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
        fp.write(json_bytes)
        fp.write(struct.pack("<II", len(bin_bytes), 0x004E4942))
        fp.write(bin_bytes)

    v_min = [float(x) for x in v_arr.min(axis=0)]
    v_max = [float(x) for x in v_arr.max(axis=0)]
    return {
        "triangles": total_tris,
        "vertices": int(len(v_arr)),
        "glb_bytes": glb_path.stat().st_size,
        "source_obj_bytes": obj_path.stat().st_size,
        "bounds_min": v_min,
        "bounds_max": v_max,
    }


def _sanitize_info_json(info: dict[str, Any]) -> dict[str, Any]:
    """Removes machine-specific local filesystem paths from exported scene metadata."""
    clean = json.loads(json.dumps(info))
    if isinstance(clean.get("video"), str) and clean["video"]:
        clean["video"] = Path(clean["video"]).name
    opts = clean.get("options")
    if isinstance(opts, dict) and isinstance(opts.get("video"), str) and opts["video"]:
        opts["video"] = Path(opts["video"]).name
    return clean


def _render_vercel_json() -> dict[str, Any]:
    return {
        "$schema": "https://openapi.vercel.sh/vercel.json",
        "cleanUrls": False,
        "trailingSlash": False,
        "headers": [
            {
                "source": "/(.*)",
                "headers": [
                    {"key": "X-Content-Type-Options", "value": "nosniff"},
                    {"key": "Referrer-Policy", "value": "strict-origin-when-cross-origin"},
                    {"key": "X-Frame-Options", "value": "SAMEORIGIN"},
                ],
            },
            {
                "source": "/(.*)\\.wasm",
                "headers": [
                    {"key": "Content-Type", "value": "application/wasm"},
                    {"key": "Cache-Control", "value": "public, max-age=31536000, immutable"},
                ],
            },
            {
                "source": "/viewer/vendor/(.*)",
                "headers": [{"key": "Cache-Control", "value": "public, max-age=31536000, immutable"}],
            },
            {
                "source": "/web/fonts/(.*)",
                "headers": [{"key": "Cache-Control", "value": "public, max-age=31536000, immutable"}],
            },
            {
                "source": "/projects/(.*)\\.(glb|ply|spz|obj|mtl|jpg|jpeg|png|webp|bin)",
                "headers": [{"key": "Cache-Control", "value": "public, max-age=86400, must-revalidate"}],
            },
            {
                "source": "/scenes\\.json",
                "headers": [{"key": "Cache-Control", "value": "public, max-age=0, must-revalidate"}],
            },
            {
                "source": "/projects/(.*)\\.json",
                "headers": [{"key": "Cache-Control", "value": "public, max-age=0, must-revalidate"}],
            },
        ],
    }


def _render_public_dashboard(manifest: dict[str, Any]) -> str:
    scenes = manifest.get("scenes", [])
    primary = scenes[0] if scenes else None
    hero_url = html.escape(primary["studio_viewer_url"]) if primary else ""
    scene_count_text = f"{len(scenes)} Published Scene" + ("" if len(scenes) == 1 else "s")
    total_mb = manifest.get("total_size_mb", 0)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SYMBIONEX-R · Public Spatial Intelligence &amp; 3D Studio</title>
<meta name="description" content="SYMBIONEX-R by TECH AVERIX — Interactive 3D digital twin explorer with browser-side Recast WebAssembly pathfinding, POI spatial search, and indoor navigation.">
<link rel="icon" type="image/png" href="/web/assets/symbionex-logo.png">
<link rel="stylesheet" href="/web/styles.css">
<style>
  .cloud-note {{ background: rgba(214, 181, 116, 0.08); border: 1px solid rgba(214, 181, 116, 0.3); border-radius: var(--radius-md); padding: 11px 12px; font-size: 12.2px; line-height: 1.5; color: var(--text-secondary); }}
  .cloud-note strong {{ color: var(--gold); }}
  .cap-list {{ display: grid; gap: 6px; font-size: 12px; color: var(--text-secondary); }}
  .cap-row {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 6px 9px; background: var(--bg-surface-2); border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); }}
  .cap-state-live {{ color: var(--success); font: 500 11px var(--font-mono); }}
  .cap-state-local {{ color: var(--gold); font: 500 11px var(--font-mono); }}
  .poi-chip-row {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }}
  .poi-chip {{ display: inline-flex; align-items: center; gap: 6px; padding: 5px 10px; border-radius: 6px; border: 1px solid var(--border-default); background: var(--bg-surface-2); color: var(--text-primary); font-size: 12px; text-decoration: none; cursor: pointer; }}
  .poi-chip:hover {{ border-color: var(--gold); color: var(--gold); }}
  .floormap-thumb {{ width: 100%; max-height: 160px; object-fit: contain; background: #0c0d10; border: 1px solid var(--border-subtle); border-radius: 6px; padding: 4px; }}
  .cli-box {{ font: 11.5px/1.45 var(--font-mono); background: #0b0d10; border: 1px solid var(--border-subtle); border-radius: 6px; padding: 9px 10px; color: var(--text-secondary); overflow-x: auto; }}
  .pub-footer {{ margin-top: 8px; padding-top: 12px; border-top: 1px solid var(--border-subtle); display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px; font-size: 11.5px; color: var(--text-muted); }}
  .pub-footer a {{ color: var(--text-secondary); text-decoration: none; }}
  .pub-footer a:hover {{ color: var(--gold); }}
</style>
</head>
<body>
<div class="studio-shell">
  <header class="studio-header" role="banner">
    <div class="brand-cluster">
      <div class="brand-mark">
        <img src="/web/assets/symbionex-logo.png" alt="SYMBIONEX-R logo" width="44" height="44" class="brand-logo-img">
      </div>
      <div class="brand-titles">
        <div class="brand-row">
          <h1 class="brand-name">SYMBIONEX<span class="brand-accent">-R</span></h1>
          <span class="brand-tagline">Reconstruct Reality. Navigate Beyond.</span>
        </div>
        <div class="brand-descriptor">
          AI-Catalyzed Spatial Intelligence &amp; Extended Reality Ecosystem · <span class="pipe-tag">PUBLIC CLOUD EDITION</span>
        </div>
      </div>
    </div>

    <div class="header-status" aria-label="Deployment and runtime status">
      <div class="meta-pill" title="Verified competition team">TECH AVERIX · Namma Space 2026–27</div>
      <div class="meta-pill">{scene_count_text} · {total_mb:.1f} MB Bundle</div>
      <div class="status-pill ok" aria-live="polite">Browser WASM Active (Recast · Three.js · Fuse.js)</div>
    </div>
  </header>

  <main class="workstation-grid">
    <!-- Left Rail: Cloud Runtime Capabilities, Active Scene Controls & Local Engine Guide -->
    <aside class="config-rail" aria-label="Public runtime controls and architecture">
      <section class="panel" aria-labelledby="headingCloud">
        <div class="panel-head">
          <h2 id="headingCloud" class="section-title">
            <span class="section-index">01</span>
            <span>Public Spatial Runtime</span>
          </h2>
        </div>
        <p class="section-sub">Explore team-captured 3D digital twins directly in your browser without Python, CUDA, or local tools installed.</p>

        <div class="cap-list">
          <div class="cap-row"><span>Textured 3D Reconstruction Viewer</span><span class="cap-state-live">ACTIVE</span></div>
          <div class="cap-row"><span>Recast &amp; Detour WASM Pathfinding</span><span class="cap-state-live">ACTIVE</span></div>
          <div class="cap-row"><span>Fuse.js POI Search &amp; Floor Map</span><span class="cap-state-live">ACTIVE</span></div>
          <div class="cap-row"><span>Collision-Aware Walk Nav (WASD)</span><span class="cap-state-live">ACTIVE</span></div>
          <div class="cap-row"><span>Mobile AR Companion (Static)</span><span class="cap-state-live">ACTIVE</span></div>
          <div class="cap-row"><span>Video / Image CUDA Reconstruction</span><span class="cap-state-local">LOCAL GPU</span></div>
        </div>

        <div class="cloud-note">
          <strong>Honest Architecture Note:</strong> New smartphone video-to-3D reconstruction runs COLMAP CUDA, OpenMVS, and Brush on a local RTX GPU workstation (<code>python web_app.py</code>) or dedicated GPU backend. This public Vercel deployment serves authorized reconstructed digital twins for interactive 3D inspection and browser-side WebAssembly navigation. Visitor POI additions stay in your browser <code>localStorage</code> and do not alter shared published files.
        </div>
      </section>

      <section class="panel" aria-labelledby="headingInspector">
        <div class="panel-head">
          <h2 id="headingInspector" class="section-title">
            <span class="section-index">02</span>
            <span>Active Scene Inspector</span>
          </h2>
        </div>
        <div id="activeSceneSummary" class="section-sub">Select a scene from the Spatial Library or launch directly below.</div>
        <div id="activePoiChips" class="poi-chip-row"></div>
        <img id="activeFloorMap" class="floormap-thumb" alt="Indoor floor map preview" style="display:none;">
        <div class="row" id="activeQuickActions"></div>
      </section>

      <section class="panel" aria-labelledby="headingLocalRun">
        <div class="panel-head">
          <h2 id="headingLocalRun" class="section-title">
            <span class="section-index">03</span>
            <span>Run Full Pipeline Locally</span>
          </h2>
        </div>
        <p class="section-sub">To upload new indoor videos and generate fresh 3D digital twins with CUDA acceleration:</p>
        <div class="cli-box">git clone https://github.com/Sheikdharwish/SYMBIONEX-R.git<br>python setup_tools.py<br>python web_app.py --port 8766</div>
        <div class="row">
          <a class="btn btn-compact" href="https://github.com/Sheikdharwish/SYMBIONEX-R" target="_blank" rel="noopener">GitHub Repository ↗</a>
          <a class="btn btn-compact" href="/licenses/THIRD_PARTY_LICENSES.md" target="_blank" rel="noopener">Open-Source Licences</a>
        </div>
      </section>
    </aside>

    <!-- Right Workspace: Embedded Interactive Studio + Published Scene Library -->
    <div class="workspace-stage">
      <section class="viewer-card" aria-label="Spatial 3D Preview">
        <div class="viewer-head">
          <div class="viewer-title-group">
            <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2L2 7l10 5 10-5-10-5z"/><path d="M2 17l10 5 10-5"/><path d="M2 12l10 5 10-5"/></svg>
            <span class="viewer-title-text" id="viewerTitle">Spatial Preview</span>
            <span class="viewer-mode-badge active" id="viewerModeBadge">Interactive Studio</span>
          </div>
          <div class="row">
            <a id="viewerArLink" class="btn btn-compact" href="#" target="_blank" rel="noopener" style="display:none;">Mobile AR ↗</a>
            <a id="viewerExternal" class="btn primary btn-compact" href="{hero_url}" target="_blank" rel="noopener" style="display:inline-flex;">Open Fullscreen ↗</a>
          </div>
        </div>

        <div id="viewerContainer" class="viewer-container">
          <div class="viewer-empty" id="viewerEmpty">
            <div class="viewer-empty-inner">
              <h3>Loading SYMBIONEX-R Spatial Environment…</h3>
              <p>Initializing Three.js renderer and Recast Navigation WebAssembly.</p>
            </div>
          </div>
          <iframe id="viewerFrame" class="viewer-frame" title="SYMBIONEX-R 3D Spatial Navigation Studio"></iframe>
        </div>
      </section>

      <section class="library-panel" aria-labelledby="headingLibrary">
        <div class="library-toolbar">
          <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
            <h2 id="headingLibrary" class="section-title">
              <span class="section-index">04</span>
              <span>Published Spatial Library</span>
            </h2>
            <span id="projCountBadge" class="meta-pill">Loading…</span>
          </div>
          <div class="library-tools-right">
            <div class="search-wrap">
              <svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
              <input id="projFilter" class="search-input" type="search" placeholder="Filter published scenes or POIs…" aria-label="Filter published scenes or POIs">
            </div>
          </div>
        </div>

        <div id="projList" class="proj-list" role="region" aria-label="Published reconstructed environments">
          <div class="section-sub">Loading published spatial scenes…</div>
        </div>

        <footer class="pub-footer">
          <span>SYMBIONEX-R · Developed &amp; extended by <strong>TECH AVERIX</strong> (Chennai Institute of Technology) · Powered by Three.js, Spark, Recast Detour WASM &amp; Fuse.js.</span>
          <span>
            <a href="/licenses/LICENSE" target="_blank" rel="noopener">MIT License</a> ·
            <a href="/licenses/NOTICE.md" target="_blank" rel="noopener">NOTICE</a> ·
            <a href="/licenses/AUTHORS.md" target="_blank" rel="noopener">Authors</a>
          </span>
        </footer>
      </section>
    </div>
  </main>
</div>

<script>
const $ = (id) => document.getElementById(id);
let publishedScenes = [];

function loadSceneInFrame(url, title, badgeLabel, arUrl) {{
  if (!url) return;
  $("viewerEmpty").style.display = "none";
  const frame = $("viewerFrame");
  frame.style.display = "block";
  frame.src = url;
  $("viewerTitle").textContent = title || "Spatial Preview";
  $("viewerModeBadge").textContent = badgeLabel || "Studio / NavMesh";
  $("viewerExternal").href = url;
  $("viewerExternal").style.display = "inline-flex";
  if (arUrl) {{
    $("viewerArLink").href = arUrl;
    $("viewerArLink").style.display = "inline-flex";
  }}
}}

function makeSpecTag(text, cls) {{
  const s = document.createElement("span");
  s.className = cls ? `spec-tag ${{cls}}` : "spec-tag";
  s.textContent = text;
  return s;
}}

function setActiveInspector(sc) {{
  if (!sc) return;
  const infoParts = [];
  if (sc.triangles) infoParts.push(`${{Number(sc.triangles).toLocaleString()}} triangles`);
  if (sc.registered && sc.frames) infoParts.push(`${{sc.registered}}/${{sc.frames}} registered cameras`);
  if (sc.walkable_area_m2) infoParts.push(`${{sc.walkable_area_m2}} m² walkable floor`);
  if (Array.isArray(sc.size_m)) infoParts.push(`${{sc.size_m.join(" × ")}} m`);
  $("activeSceneSummary").textContent = `${{sc.display_name}} — ${{infoParts.join(" · ")}}`;

  const chips = $("activePoiChips");
  chips.innerHTML = "";
  for (const poi of (sc.pois || [])) {{
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "poi-chip";
    btn.textContent = `Navigate → ${{poi.name}}`;
    btn.onclick = () => {{
      const u = `${{sc.studio_viewer_url}}&poi=${{encodeURIComponent(poi.id)}}`;
      loadSceneInFrame(u, `${{sc.display_name}} · Route to ${{poi.name}}`, "POI Route", sc.ar_url);
    }};
    chips.appendChild(btn);
  }}

  const mapEl = $("activeFloorMap");
  if (sc.floor_map_url) {{
    mapEl.src = sc.floor_map_url;
    mapEl.style.display = "block";
  }} else {{
    mapEl.style.display = "none";
  }}

  const qRow = $("activeQuickActions");
  qRow.innerHTML = "";
  const actions = [
    ["Walk Nav Mode", `${{sc.studio_viewer_url}}&mode=walk`, "primary", "Walk Nav"],
    ["Full Indoor Map", `${{sc.studio_viewer_url}}&mode=map`, "", "Indoor Map"],
  ];
  if (sc.splat_viewer_url) actions.push(["3D Gaussian Splat", sc.splat_viewer_url, "", "3DGS Splat"]);
  for (const [label, url, cls, badge] of actions) {{
    const b = document.createElement("button");
    b.type = "button";
    b.className = `btn-compact ${{cls}}`.trim();
    b.textContent = label;
    b.onclick = () => loadSceneInFrame(url, `${{sc.display_name}} · ${{label}}`, badge, sc.ar_url);
    qRow.appendChild(b);
  }}
}}

function renderScenes() {{
  const list = $("projList");
  list.innerHTML = "";
  const q = ($("projFilter").value || "").trim().toLowerCase();
  const filtered = q
    ? publishedScenes.filter((s) => {{
        const hay = [s.scene_id, s.display_name, ...(s.pois || []).map((p) => p.name)].join(" ").toLowerCase();
        return hay.includes(q);
      }})
    : publishedScenes;

  $("projCountBadge").textContent = `${{filtered.length}} scene${{filtered.length === 1 ? "" : "s"}}`;
  if (!filtered.length) {{
    list.innerHTML = '<div class="section-sub">No published scenes match your filter.</div>';
    return;
  }}

  for (const sc of filtered) {{
    const card = document.createElement("article");
    card.className = "proj-item";

    const top = document.createElement("div");
    top.className = "proj-top";
    const idBlock = document.createElement("div");
    idBlock.className = "proj-id-block";
    idBlock.innerHTML = `
      <div class="proj-thumb" aria-hidden="true">
        <svg class="icon" viewBox="0 0 24 24"><path d="M12 2L20 6.5V17.5L12 22L4 17.5V6.5L12 2Z"/><path d="M12 12L20 6.5M12 12L4 6.5M12 12V22"/></svg>
      </div>
      <div class="proj-title-wrap">
        <div class="proj-name">${{sc.display_name}}</div>
        <div class="proj-subline">${{sc.scene_id}} · ${{(sc.formats || []).join(" + ")}}</div>
      </div>`;
    const badge = document.createElement("span");
    badge.className = "kind-badge";
    badge.textContent = sc.quality || "Published";
    top.appendChild(idBlock);
    top.appendChild(badge);
    card.appendChild(top);

    const meta = document.createElement("div");
    meta.className = "proj-meta";
    if (sc.triangles) meta.appendChild(makeSpecTag(`${{Number(sc.triangles).toLocaleString()}} tris`));
    if (sc.registered && sc.frames) meta.appendChild(makeSpecTag(`${{sc.registered}}/${{sc.frames}} cams`));
    if (sc.has_navigation) meta.appendChild(makeSpecTag(`NavMesh ${{sc.walkable_area_m2 || ""}} m²`.trim(), "nav-ok"));
    if (sc.poi_count) meta.appendChild(makeSpecTag(`${{sc.poi_count}} POI${{sc.poi_count === 1 ? "" : "s"}}`));
    if (sc.total_mb) meta.appendChild(makeSpecTag(`${{sc.total_mb}} MB`));
    card.appendChild(meta);

    const actions = document.createElement("div");
    actions.className = "proj-actions";
    const openBtn = document.createElement("button");
    openBtn.type = "button";
    openBtn.className = "primary btn-compact";
    openBtn.textContent = "Open Studio";
    openBtn.onclick = () => {{
      setActiveInspector(sc);
      loadSceneInFrame(sc.studio_viewer_url, `${{sc.display_name}} · SYMBIONEX-R Studio`, "Studio / NavMesh", sc.ar_url);
    }};
    actions.appendChild(openBtn);

    if (sc.model_viewer_url) {{
      const b = document.createElement("button");
      b.type = "button";
      b.className = "btn-compact";
      b.textContent = sc.splat_viewer_url ? "View Mesh" : `View ${{sc.mesh_format || "GLB"}}`;
      b.onclick = () => {{
        setActiveInspector(sc);
        loadSceneInFrame(sc.model_viewer_url, `${{sc.display_name}} · ${{sc.model_file}}`, "3D Mesh", sc.ar_url);
      }};
      actions.appendChild(b);
    }}
    if (sc.splat_viewer_url) {{
      const b = document.createElement("button");
      b.type = "button";
      b.className = "btn-compact";
      b.textContent = "View Splat";
      b.onclick = () => {{
        setActiveInspector(sc);
        loadSceneInFrame(sc.splat_viewer_url, `${{sc.display_name}} · Gaussian Splat`, "3DGS Splat", sc.ar_url);
      }};
      actions.appendChild(b);
    }}
    if (sc.ar_url) {{
      const a = document.createElement("a");
      a.className = "btn ghost btn-compact";
      a.href = sc.ar_url;
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = "Mobile AR ↗";
      actions.appendChild(a);
    }}
    card.appendChild(actions);
    list.appendChild(card);
  }}
}}

async function boot() {{
  try {{
    const resp = await fetch("/scenes.json", {{ cache: "no-store" }});
    const data = await resp.json();
    publishedScenes = data.scenes || [];
    renderScenes();
    if (publishedScenes.length) {{
      const first = publishedScenes[0];
      setActiveInspector(first);
      loadSceneInFrame(first.studio_viewer_url, `${{first.display_name}} · SYMBIONEX-R Studio`, "Studio / NavMesh", first.ar_url);
    }}
  }} catch (err) {{
    $("projList").innerHTML = `<div class="err-text" style="display:block;">Failed to load scenes.json: ${{err.message}}</div>`;
  }}
}}

$("projFilter").oninput = renderScenes;
boot();
</script>
</body>
</html>
"""


def _pretty_scene_title(scene_id: str) -> str:
    if scene_id == EXAMPLE_SCENE_ID:
        return "Example Scene"
    if scene_id.startswith("college_cit"):
        return "CIT Campus — Reconstructed Corridor & Hall"
    return scene_id


def export_static_bundle(
    scene_ids: list[str],
    out_dir: Path,
    projects_root: Path | None = None,
    root: Path = ROOT,
    web_optimize: bool = True,
) -> dict[str, Any]:
    """Builds a self-contained static public deployment folder for one or more authorized scenes."""
    if not scene_ids:
        raise ValueError("Provide at least one scene ID to export.")

    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    proj_root = projects_root or (root / "projects")

    # 1. Copy viewer/ (excluding vendor_src build dependencies & caches)
    dst_viewer = out_dir / "viewer"
    if dst_viewer.exists():
        shutil.rmtree(dst_viewer)
    shutil.copytree(
        root / "viewer",
        dst_viewer,
        ignore=shutil.ignore_patterns("vendor_src", "__pycache__", "*.pyc"),
    )

    # 2. Copy shared web design assets (CSS, self-hosted fonts, logo) without local upload index.html
    dst_web = out_dir / "web"
    if dst_web.exists():
        shutil.rmtree(dst_web)
    dst_web.mkdir(parents=True, exist_ok=True)
    if (root / "web" / "styles.css").is_file():
        shutil.copy2(root / "web" / "styles.css", dst_web / "styles.css")
    for sub in ("assets", "fonts"):
        src_sub = root / "web" / sub
        if src_sub.is_dir():
            shutil.copytree(src_sub, dst_web / sub)

    # 3. Copy branding/ and open-source licenses/
    if (root / "branding").is_dir():
        dst_brand = out_dir / "branding"
        if dst_brand.exists():
            shutil.rmtree(dst_brand)
        shutil.copytree(root / "branding", dst_brand)

    dst_lic = out_dir / "licenses"
    if dst_lic.exists():
        shutil.rmtree(dst_lic)
    dst_lic.mkdir(parents=True, exist_ok=True)
    for fname in ("LICENSE", "THIRD_PARTY_LICENSES.md", "NOTICE.md", "AUTHORS.md"):
        src_f = root / fname
        if src_f.is_file():
            shutil.copy2(src_f, dst_lic / fname)

    # Clean stale projects/ or examples/ inside out_dir so unpublished scenes are never left behind
    for sub in ("projects", "examples"):
        stale = out_dir / sub
        if stale.exists():
            shutil.rmtree(stale)

    # 4. Export each authorized scene cleanly
    exported_scenes: list[dict[str, Any]] = []
    for raw_sid in scene_ids:
        sid, scene_out, scene_nav = resolve_scene_dirs(raw_sid, proj_root, root)
        if not (scene_nav / "navmesh.bin").is_file():
            raise FileNotFoundError(f"Generate navigation assets first for '{sid}' before exporting static site.")

        rel_base = Path("examples") / "creatine-jar" if sid == EXAMPLE_SCENE_ID else Path("projects") / sid
        dst_scene = out_dir / rel_base
        dst_out = dst_scene / "output"
        dst_nav = dst_scene / "navigation"
        dst_out.mkdir(parents=True, exist_ok=True)

        # Navigation folder (NavMesh, metadata, map, POIs, obstacles, regions, calibration, AR markers)
        shutil.copytree(scene_nav, dst_nav)
        has_real_ar_markers = (dst_nav / "ar_markers.json").is_file()
        if not has_real_ar_markers:
            (dst_nav / "ar_markers.json").write_text(json.dumps({"version": 1, "markers": []}, indent=2), encoding="utf-8")

        # Sanitize and copy scene output without modifying source files
        src_obj = scene_out / "model.obj"
        mesh_rel_name: str | None = None
        mesh_format: str | None = None
        glb_stats: dict[str, Any] | None = None

        if src_obj.is_file() and web_optimize:
            dst_glb = dst_out / "model.glb"
            glb_stats = convert_obj_to_glb(src_obj, dst_glb)
            mesh_rel_name = "model.glb"
            mesh_format = "GLB"
        elif src_obj.is_file():
            shutil.copy2(src_obj, dst_out / "model.obj")
            if (scene_out / "model.mtl").is_file():
                shutil.copy2(scene_out / "model.mtl", dst_out / "model.mtl")
            for tex in scene_out.iterdir():
                if tex.is_file() and tex.suffix.lower() in SAFE_META_IMAGES:
                    shutil.copy2(tex, dst_out / tex.name)
            mesh_rel_name = "model.obj"
            mesh_format = "OBJ"

        splat_rel_name: str | None = None
        if (scene_out / "splat.ply").is_file():
            shutil.copy2(scene_out / "splat.ply", dst_out / "splat.ply")
            splat_rel_name = "splat.ply"
            if (scene_out / "splat_frame.json").is_file():
                shutil.copy2(scene_out / "splat_frame.json", dst_out / "splat_frame.json")

        if (scene_out / "geometry").is_dir():
            shutil.copytree(scene_out / "geometry", dst_out / "geometry")

        info_data: dict[str, Any] = {}
        if (scene_out / "info.json").is_file():
            info_data = _sanitize_info_json(json.loads((scene_out / "info.json").read_text(encoding="utf-8")))
            (dst_out / "info.json").write_text(json.dumps(info_data, indent=2), encoding="utf-8")

        # Update copied navigation_metadata.json source reference if converted to model.glb
        meta_file = dst_nav / "navigation_metadata.json"
        nav_meta: dict[str, Any] = {}
        if meta_file.is_file():
            nav_meta = json.loads(meta_file.read_text(encoding="utf-8"))
            if mesh_rel_name == "model.glb":
                nav_meta["exported_web_mesh"] = "output/model.glb"
                nav_meta["glb_verification"] = glb_stats
                meta_file.write_text(json.dumps(nav_meta, indent=2), encoding="utf-8")

        pois_list = []
        if (dst_nav / "pois.json").is_file():
            pois_list = json.loads((dst_nav / "pois.json").read_text(encoding="utf-8")).get("pois", [])

        primary_file = splat_rel_name or mesh_rel_name
        if not primary_file:
            raise FileNotFoundError(f"Scene '{sid}' has no deployable mesh or splat model.")

        rel_model_url = "/" + (rel_base / "output" / (mesh_rel_name or primary_file)).as_posix()
        rel_splat_url = "/" + (rel_base / "output" / splat_rel_name).as_posix() if splat_rel_name else None
        rel_primary_url = rel_splat_url or rel_model_url
        studio_url = f"/viewer/index.html?model={rel_primary_url}&scene={sid}&static=1"
        mesh_url = f"/viewer/index.html?model={rel_model_url}&scene={sid}&static=1"
        splat_url = f"/viewer/index.html?model={rel_splat_url}&scene={sid}&static=1" if rel_splat_url else None
        ar_url = f"/viewer/ar.html?scene={sid}&static=1"
        floor_map_url = "/" + (rel_base / "navigation" / "floor_map.png").as_posix() if (dst_nav / "floor_map.png").is_file() else None

        scene_bytes = sum(f.stat().st_size for f in dst_scene.rglob("*") if f.is_file())
        formats = []
        if mesh_format:
            formats.append(mesh_format)
        if splat_rel_name:
            formats.append("3DGS")
        formats.append("NavMesh")

        exported_scenes.append({
            "scene_id": sid,
            "display_name": _pretty_scene_title(sid),
            "quality": str((info_data.get("options") or {}).get("quality") or "normal").title(),
            "triangles": info_data.get("triangles") or (glb_stats["triangles"] if glb_stats else None),
            "registered": info_data.get("registered"),
            "frames": info_data.get("frames"),
            "size_m": info_data.get("size_m"),
            "walkable_area_m2": (nav_meta.get("navmesh") or {}).get("walkable_area_m2"),
            "walkable_regions": (nav_meta.get("navmesh") or {}).get("walkable_regions_count"),
            "poi_count": len(pois_list),
            "pois": [{"id": p.get("id"), "name": p.get("name"), "category": p.get("category")} for p in pois_list],
            "has_mesh": mesh_rel_name is not None,
            "mesh_format": mesh_format,
            "model_file": mesh_rel_name,
            "has_splat": splat_rel_name is not None,
            "has_navigation": True,
            "has_ar_markers": has_real_ar_markers,
            "formats": formats,
            "studio_viewer_url": studio_url,
            "model_viewer_url": mesh_url if mesh_rel_name else None,
            "splat_viewer_url": splat_url,
            "ar_url": ar_url,
            "floor_map_url": floor_map_url,
            "total_bytes": scene_bytes,
            "total_mb": round(scene_bytes / (1024 * 1024), 2),
            "glb_optimization": glb_stats,
        })

    # 5. Compute deployment asset inventory & size audit
    asset_rows = []
    for f in sorted(out_dir.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(out_dir).as_posix()
        sz = f.stat().st_size
        asset_rows.append({
            "path": rel,
            "type": f.suffix.lower().lstrip(".") or f.name,
            "bytes": sz,
            "mb": round(sz / (1024 * 1024), 3),
        })

    total_bytes = sum(r["bytes"] for r in asset_rows)
    largest_assets = sorted(asset_rows, key=lambda r: r["bytes"], reverse=True)[:15]
    manifest = {
        "product": "SYMBIONEX-R",
        "team": "TECH AVERIX",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "web_optimized": web_optimize,
        "scene_count": len(exported_scenes),
        "scenes": exported_scenes,
        "file_count": len(asset_rows),
        "total_bytes": total_bytes,
        "total_size_mb": round(total_bytes / (1024 * 1024), 2),
        "largest_assets": largest_assets,
        "limits_check": {
            "max_single_file_bytes": largest_assets[0]["bytes"] if largest_assets else 0,
            "under_github_50mib_warning": all(r["bytes"] < GITHUB_WARN_BYTES for r in asset_rows),
            "under_github_100mib_hard": all(r["bytes"] < GITHUB_HARD_BYTES for r in asset_rows),
            "under_vercel_hobby_cli_100mb": total_bytes < VERCEL_CLI_HOBBY_BYTES,
        },
    }

    (out_dir / "scenes.json").write_text(
        json.dumps({"generated_at": manifest["generated_at"], "scenes": exported_scenes}, indent=2),
        encoding="utf-8",
    )
    (out_dir / "vercel.json").write_text(json.dumps(_render_vercel_json(), indent=2), encoding="utf-8")
    (out_dir / "index.html").write_text(_render_public_dashboard(manifest), encoding="utf-8")
    if len(exported_scenes) == 1:
        only = exported_scenes[0]
        (out_dir / "static_manifest.json").write_text(
            json.dumps({"scene_id": only["scene_id"], "viewer_url": only["studio_viewer_url"], "ar_url": only["ar_url"]}, indent=2),
            encoding="utf-8",
        )
    (out_dir / "ASSET_MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def export_static_site(scene_id: str, out_dir: Path, projects_root: Path | None = None, root: Path = ROOT, web_optimize: bool = True) -> Path:
    export_static_bundle([scene_id], out_dir, projects_root=projects_root, root=root, web_optimize=web_optimize)
    return out_dir.resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export a self-contained static SYMBIONEX-R web deployment bundle.")
    parser.add_argument("legacy", nargs="*", help="Legacy positional usage: <scene_id> [output_dir]")
    parser.add_argument("--scenes", nargs="+", help="One or more authorized scene IDs to publish.")
    parser.add_argument("--out", default=str(ROOT / "dist_public"), help="Target self-contained output directory.")
    parser.add_argument("--raw", action="store_true", help="Copy raw model.obj/.mtl/textures instead of converting to GLB.")
    args = parser.parse_args(argv)

    if args.scenes:
        scene_ids = args.scenes
        out_dir = Path(args.out)
    elif args.legacy:
        scene_ids = [args.legacy[0]]
        out_dir = Path(args.legacy[1]) if len(args.legacy) > 1 else Path(args.out)
    else:
        parser.print_help()
        return 1

    manifest = export_static_bundle(scene_ids, out_dir, web_optimize=not args.raw)
    print(f"Exported {manifest['scene_count']} scene(s) to {out_dir.resolve()} ({manifest['total_size_mb']} MB, {manifest['file_count']} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
