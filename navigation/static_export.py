"""Builds a self-contained static public deployment bundle for SYMBIONEX-R (no Python, COLMAP, OpenMVS, or GPU needed).

Supports single-scene or multi-scene exports with lossless/quantized binary GLB meshes and Spark SPZ splats:
    python -m navigation.static_export <scene_id> [output_dir]
    python -m navigation.static_export --scenes <id1> [<id2> ...] --out deploy/vercel [--raw] [--max-tex 2048]
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import io
import json
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from core.tools import ROOT
from navigation.storage import EXAMPLE_SCENE_ID, resolve_scene_dirs

GITHUB_WARN_BYTES = 50 * 1024 * 1024
GITHUB_HARD_BYTES = 100 * 1024 * 1024
VERCEL_CLI_HOBBY_BYTES = 100 * 1000 * 1000

SAFE_META_IMAGES = (".png", ".jpg", ".jpeg", ".webp")

_SCENE_TITLE_MAP = {
    "college_cit_20261130-182125": "CIT Campus — Main Corridor & Register Office",
    "test_1_20261130-174247": "CIT Block Corridor — Room 418 & Lift (Hybrid Mesh + Splat)",
    "AR_Navigation_TECH_AVERIX_20261130-165644": "TECH AVERIX AR Capture Showcase (3D Gaussian Splat)",
    "WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261130-164116": "Indoor Hall & Passage — Ultra-Fast Splat + Mesh",
    "WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261130-114333": "Indoor Walkway & Kit Zone (POIs + AR Markers)",
    "WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261129-174529": "Indoor Walkway Scan — Balanced Mesh + POIs",
    "WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261129-214829": "Large Hall & Corridor — Max Quality Mesh + Splat",
    "WhatsApp_Video_2026-11-29_at_6_43_04_PM_20261129-184403": "Indoor Hall Reconstruction — Balanced Mesh",
    "WhatsApp_Video_2026-11-29_at_3_05_58_PM_20261129-175611": "Long Indoor Wing — Fast Mesh + NavMesh (90.1 m²)",
    "WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261130-002355": "Corridor Multi-Material Scan — High Detail Mesh + Splat",
    "WhatsApp_Video_2026-11-26_at_10_52_43_PM_20261129-225810": "Corridor Hybrid Scan — Mesh + Splat",
    "20261129-150649-1ce1fd_20261129-150650": "Multi-View Photo Batch Reconstruction (Path 1 & 2)",
}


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


def _prepare_texture_bytes(tex_path: Path, max_tex_dim: int | None) -> tuple[bytes, str]:
    """Loads texture image, optionally resizing large >2K maps for fast web GPU memory usage."""
    suffix = tex_path.suffix.lower()
    mime = "image/png" if suffix == ".png" else ("image/webp" if suffix == ".webp" else "image/jpeg")
    if not max_tex_dim:
        return tex_path.read_bytes(), mime
    try:
        with Image.open(tex_path) as im:
            w, h = im.size
            if max(w, h) <= max_tex_dim:
                return tex_path.read_bytes(), mime
            scale = max_tex_dim / float(max(w, h))
            resized = im.resize((max(64, int(round(w * scale))), max(64, int(round(h * scale)))), Image.Resampling.LANCZOS)
            if resized.mode not in ("RGB", "RGBA"):
                resized = resized.convert("RGB")
            buf = io.BytesIO()
            if mime == "image/png":
                resized.save(buf, format="PNG", optimize=True)
            else:
                if resized.mode == "RGBA":
                    resized = resized.convert("RGB")
                resized.save(buf, format="JPEG", quality=86, optimize=True)
                mime = "image/jpeg"
            return buf.getvalue(), mime
    except OSError:
        return tex_path.read_bytes(), mime


def convert_obj_to_glb(
    obj_path: Path,
    glb_path: Path,
    quantize: bool = True,
    max_tex_dim: int | None = 2048,
) -> dict[str, Any]:
    """Converts an OpenMVS/textured Wavefront OBJ + MTL into a binary glTF 2.0 (.glb).

    Uses KHR_mesh_quantization (sub-millimetre INT16 normalized positions) and web-scaled textures
    when enabled, preserving 100% of triangles without modifying source files.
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

    v_min_global = v_arr.min(axis=0)
    v_max_global = v_arr.max(axis=0)
    center = 0.5 * (v_min_global + v_max_global)
    half_extent = np.maximum(0.5 * (v_max_global - v_min_global), 1e-6)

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

    def _append_view(raw_bytes: bytes, target: int | None = None, stride: int | None = None) -> int:
        nonlocal byte_cursor
        padded = _pad4(raw_bytes)
        idx = len(buffer_views)
        view: dict[str, Any] = {"buffer": 0, "byteOffset": byte_cursor, "byteLength": len(raw_bytes)}
        if target is not None:
            view["target"] = target
        if stride is not None:
            view["byteStride"] = stride
        buffer_views.append(view)
        bin_chunks.append(padded)
        byte_cursor += len(padded)
        return idx

    for mat_name, (fv_list, fvt_list) in mat_faces.items():
        if not fv_list:
            continue
        fv_idx = np.asarray(fv_list, dtype=np.int64)
        pos_raw = np.ascontiguousarray(v_arr[fv_idx], dtype=np.float32)
        total_tris += len(pos_raw) // 3

        if quantize:
            norm_pos = np.clip(np.round(((pos_raw - center) / half_extent) * 32767.0), -32767, 32767).astype("<i2")
            pos_padded = np.zeros((len(norm_pos), 4), dtype="<i2")
            pos_padded[:, :3] = norm_pos
            pos_bv = _append_view(pos_padded.tobytes(), target=34962, stride=8)
            pos_acc = len(accessors)
            accessors.append({
                "bufferView": pos_bv,
                "componentType": 5122,
                "normalized": True,
                "count": int(len(norm_pos)),
                "type": "VEC3",
                "min": [int(x) for x in norm_pos.min(axis=0)],
                "max": [int(x) for x in norm_pos.max(axis=0)],
            })
        else:
            pos_f32 = np.ascontiguousarray(pos_raw, dtype="<f4")
            pos_bv = _append_view(pos_f32.tobytes(), target=34962)
            pos_acc = len(accessors)
            accessors.append({
                "bufferView": pos_bv,
                "componentType": 5126,
                "count": int(len(pos_f32)),
                "type": "VEC3",
                "min": [float(x) for x in pos_f32.min(axis=0)],
                "max": [float(x) for x in pos_f32.max(axis=0)],
            })

        attrs: dict[str, int] = {"POSITION": pos_acc}
        fvt_idx = np.asarray(fvt_list, dtype=np.int64)
        has_uv = vt_arr is not None and len(fvt_idx) == len(pos_raw) and bool(np.all(fvt_idx >= 0))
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
                img_bytes, mime = _prepare_texture_bytes(tex_path, max_tex_dim)
                img_bv = _append_view(img_bytes)
                img_idx = len(images)
                images.append({"bufferView": img_bv, "mimeType": mime})
                tex_idx = len(textures)
                textures.append({"sampler": 0, "source": img_idx})
                tex_cache[tex_path] = tex_idx
            mat_def["pbrMetallicRoughness"]["baseColorTexture"] = {"index": tex_cache[tex_path]}
        materials.append(mat_def)
        primitives.append({"attributes": attrs, "material": mat_idx, "mode": 4})

    node_def: dict[str, Any] = {"mesh": 0, "name": "ReconstructedMesh"}
    if quantize:
        node_def["translation"] = [float(x) for x in center]
        node_def["scale"] = [float(x) for x in half_extent]

    gltf_doc: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "SYMBIONEX-R Static Deployment Exporter"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [node_def],
        "meshes": [{"name": "ReconstructedMesh", "primitives": primitives}],
        "materials": materials,
        "bufferViews": buffer_views,
        "accessors": accessors,
        "buffers": [{"byteLength": byte_cursor}],
    }
    if quantize:
        gltf_doc["extensionsUsed"] = ["KHR_mesh_quantization"]
        gltf_doc["extensionsRequired"] = ["KHR_mesh_quantization"]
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

    return {
        "triangles": total_tris,
        "vertices": int(len(v_arr)),
        "quantized": quantize,
        "max_tex_dim": max_tex_dim,
        "glb_bytes": glb_path.stat().st_size,
        "source_obj_bytes": obj_path.stat().st_size,
        "bounds_min": [float(x) for x in v_min_global],
        "bounds_max": [float(x) for x in v_max_global],
    }


def convert_ply_to_spz(ply_path: Path, spz_path: Path, root: Path = ROOT) -> bool:
    """Compresses a Gaussian Splat .ply to Spark native .spz (~10x smaller) using vendored Spark WASM."""
    spark_mod = root / "viewer" / "vendor_src" / "node_modules" / "@sparkjsdev" / "spark" / "dist" / "spark.module.js"
    node_bin = shutil.which("node")
    if not spark_mod.is_file() or not node_bin:
        return False

    spz_path.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "import fs from 'node:fs';\n"
        "import { pathToFileURL } from 'node:url';\n"
        f"const mod = await import({json.dumps(spark_mod.as_uri())});\n"
        "await new Promise(r => setTimeout(r, 250));\n"
        "const plyBytes = new Uint8Array(fs.readFileSync(process.argv[2]));\n"
        "const res = await mod.transcodeSpz({ inputs: [{ fileBytes: plyBytes, pathOrUrl: 'splat.ply' }] });\n"
        "fs.writeFileSync(process.argv[3], res.fileBytes);\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as tf:
        tf.write(script)
        script_path = Path(tf.name)
    try:
        proc = subprocess.run(
            [node_bin, str(script_path), str(ply_path), str(spz_path)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        return proc.returncode == 0 and spz_path.is_file() and spz_path.stat().st_size > 0
    finally:
        try:
            script_path.unlink(missing_ok=True)
        except OSError:
            pass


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
                    {"key": "Content-Security-Policy", "value": "frame-ancestors 'self'"},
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
<meta name="description" content="SYMBIONEX-R by TECH AVERIX — Interactive 3D digital twin explorer with Three.js Mesh, Spark 3D Gaussian Splats, Recast WebAssembly pathfinding, POI search, and indoor navigation.">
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
  .floormap-thumb {{ width: 100%; max-height: 155px; object-fit: contain; background: #0c0d10; border: 1px solid var(--border-subtle); border-radius: 6px; padding: 4px; }}
  .cli-box {{ font: 11.5px/1.45 var(--font-mono); background: #0b0d10; border: 1px solid var(--border-subtle); border-radius: 6px; padding: 9px 10px; color: var(--text-secondary); overflow-x: auto; }}
  .viewer-frame {{ background: #0b0d10; }}
  .viewer-status-overlay {{ position: absolute; inset: 0; display: none; flex-direction: column; align-items: center; justify-content: center; gap: 10px; background: rgba(11, 13, 16, 0.88); color: var(--text-secondary); padding: 20px; text-align: center; z-index: 4; }}
  .viewer-status-overlay.show {{ display: flex; }}
  .filter-pills {{ display: flex; gap: 6px; flex-wrap: wrap; }}
  .filter-pill {{ padding: 4px 10px; font-size: 11.5px; border-radius: 999px; border: 1px solid var(--border-default); background: var(--bg-surface-2); color: var(--text-secondary); cursor: pointer; }}
  .filter-pill.active {{ border-color: var(--gold); color: var(--gold); background: rgba(214, 181, 116, 0.12); }}
  .pub-footer {{ margin-top: 10px; padding-top: 12px; border-top: 1px solid var(--border-subtle); display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px; font-size: 11.5px; color: var(--text-muted); }}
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
      <div class="meta-pill">{scene_count_text} · {total_mb:.1f} MB</div>
      <div class="status-pill ok" aria-live="polite">Browser WASM Active (Recast · Three.js · Spark · Fuse.js)</div>
    </div>
  </header>

  <main class="workstation-grid">
    <!-- Left Rail: Cloud Runtime Capabilities, Active Scene Inspector & Local Workstation Guide -->
    <aside class="config-rail" aria-label="Public runtime controls and architecture">
      <section class="panel" aria-labelledby="headingCloud">
        <div class="panel-head">
          <h2 id="headingCloud" class="section-title">
            <span class="section-index">01</span>
            <span>Public Spatial Runtime</span>
          </h2>
        </div>
        <p class="section-sub">Explore all team-captured 3D digital twins (Textured Meshes, Gaussian Splats &amp; Indoor NavMeshes) directly in your browser.</p>

        <div class="cap-list">
          <div class="cap-row"><span>Textured GLB + Gaussian Splat Viewer</span><span class="cap-state-live">ACTIVE</span></div>
          <div class="cap-row"><span>Recast &amp; Detour WASM Pathfinding</span><span class="cap-state-live">ACTIVE</span></div>
          <div class="cap-row"><span>Fuse.js POI Search &amp; Floor Map</span><span class="cap-state-live">ACTIVE</span></div>
          <div class="cap-row"><span>Collision-Aware Walk Nav (WASD)</span><span class="cap-state-live">ACTIVE</span></div>
          <div class="cap-row"><span>Mobile AR Companion (Static)</span><span class="cap-state-live">ACTIVE</span></div>
          <div class="cap-row"><span>New Video CUDA Reconstruction</span><span class="cap-state-local">LOCAL GPU</span></div>
        </div>

        <div class="cloud-note">
          <strong>Architecture Note:</strong> Generating brand-new 3D reconstructions from raw smartphone videos runs FFmpeg, COLMAP CUDA, OpenMVS, and Brush on a local RTX GPU workstation (<code>python web_app.py</code>) or dedicated GPU worker backend. This Vercel deployment serves our reconstructed digital twins with browser-native 3D rendering and WebAssembly spatial navigation. Visitor POI edits persist locally in your browser <code>localStorage</code>.
        </div>
      </section>

      <section class="panel" aria-labelledby="headingInspector">
        <div class="panel-head">
          <h2 id="headingInspector" class="section-title">
            <span class="section-index">02</span>
            <span>Active Scene Inspector</span>
          </h2>
        </div>
        <div id="activeSceneSummary" class="section-sub">Click any model card in the Spatial Library to switch views, inspect POIs, or launch navigation.</div>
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
        <p class="section-sub">Clone the source repository on Windows with an NVIDIA GPU to upload videos/photos and run Ultra-Fast 3D reconstruction:</p>
        <div class="cli-box">git clone https://github.com/Sheikdharwish/SYMBIONEX-R.git<br>python setup_tools.py<br>python web_app.py --port 8766</div>
        <div class="row">
          <a class="btn btn-compact" href="https://github.com/Sheikdharwish/SYMBIONEX-R" target="_blank" rel="noopener">GitHub Repository ↗</a>
          <a class="btn btn-compact" href="/licenses/THIRD_PARTY_LICENSES.md" target="_blank" rel="noopener">Open-Source Licences</a>
        </div>
      </section>
    </aside>

    <!-- Right Workspace: Dominant Spatial Preview + Full Published Spatial Library -->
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
              <h3>Select a 3D model below or loading initial scene…</h3>
              <p>If your browser blocks embedded WebGL frames, click <strong>Open Fullscreen ↗</strong> above to open directly.</p>
            </div>
          </div>
          <div id="viewerFallback" class="viewer-status-overlay">
            <div id="viewerFallbackText">Loading 3D environment in viewport…</div>
            <a id="viewerFallbackBtn" class="btn primary btn-compact" href="{hero_url}" target="_blank" rel="noopener">Open Studio in Dedicated Tab ↗</a>
          </div>
          <iframe id="viewerFrame" class="viewer-frame" title="SYMBIONEX-R 3D Spatial Navigation Studio" allow="fullscreen; xr-spatial-tracking; accelerometer; gyroscope"></iframe>
        </div>
      </section>

      <section class="library-panel" aria-labelledby="headingLibrary">
        <div class="library-toolbar">
          <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
            <h2 id="headingLibrary" class="section-title">
              <span class="section-index">04</span>
              <span>Spatial Library</span>
            </h2>
            <span id="projCountBadge" class="meta-pill">Loading…</span>
            <div class="filter-pills" id="filterPills">
              <button type="button" class="filter-pill active" data-filter="all">All Scenes</button>
              <button type="button" class="filter-pill" data-filter="splat">Has 3D Splat</button>
              <button type="button" class="filter-pill" data-filter="pois">Has POIs</button>
              <button type="button" class="filter-pill" data-filter="nav">NavMesh Ready</button>
            </div>
          </div>
          <div class="library-tools-right">
            <div class="search-wrap">
              <svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
              <input id="projFilter" class="search-input" type="search" placeholder="Filter reconstructed scenes or POIs…" aria-label="Filter reconstructed scenes or POIs">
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
let activeFilter = "all";
let loadWatchTimer = null;

function loadSceneInFrame(url, title, badgeLabel, arUrl) {{
  if (!url) return;
  $("viewerEmpty").style.display = "none";
  const frame = $("viewerFrame");
  const fb = $("viewerFallback");
  fb.classList.remove("show");
  $("viewerFallbackBtn").href = url;
  if (loadWatchTimer) clearTimeout(loadWatchTimer);

  frame.style.display = "block";
  frame.onload = () => {{
    try {{
      const w = frame.contentWindow;
      const checkReady = () => {{
        try {{
          if (w && w.__viewerReady) {{
            fb.classList.remove("show");
            if (loadWatchTimer) clearTimeout(loadWatchTimer);
            return;
          }}
        }} catch {{}}
        setTimeout(checkReady, 350);
      }};
      checkReady();
    }} catch {{}}
  }};
  loadWatchTimer = setTimeout(() => {{
    try {{
      if (!frame.contentWindow || !frame.contentWindow.__viewerReady) {{
        $("viewerFallbackText").textContent = "Still downloading or your browser blocked the embedded WebGL frame — open directly in a full tab if needed:";
        fb.classList.add("show");
      }}
    }} catch {{
      $("viewerFallbackText").textContent = "Open this 3D model directly in a full browser tab:";
      fb.classList.add("show");
    }}
  }}, 12000);

  frame.src = url;
  $("viewerTitle").textContent = title || "Spatial Preview";
  $("viewerModeBadge").textContent = badgeLabel || "Studio / NavMesh";
  $("viewerExternal").href = url;
  $("viewerExternal").style.display = "inline-flex";
  if (arUrl) {{
    $("viewerArLink").href = arUrl;
    $("viewerArLink").style.display = "inline-flex";
  }} else {{
    $("viewerArLink").style.display = "none";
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
  if (sc.registered && sc.frames) infoParts.push(`${{sc.registered}}/${{sc.frames}} cameras`);
  if (sc.walkable_area_m2) infoParts.push(`${{sc.walkable_area_m2}} m² walkable`);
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
  const actions = [];
  if (sc.has_navigation) {{
    actions.push(["Walk Nav Mode", `${{sc.studio_viewer_url}}&mode=walk`, "primary", "Walk Nav"]);
    actions.push(["Full Indoor Map", `${{sc.studio_viewer_url}}&mode=map`, "", "Indoor Map"]);
  }}
  if (sc.splat_viewer_url) actions.push(["View Splat", sc.splat_viewer_url, "", "3DGS Splat"]);
  if (sc.model_viewer_url) actions.push(["View Mesh", sc.model_viewer_url, "", "3D Mesh"]);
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
  const filtered = publishedScenes.filter((s) => {{
    if (activeFilter === "splat" && !s.has_splat) return false;
    if (activeFilter === "pois" && !(s.poi_count > 0)) return false;
    if (activeFilter === "nav" && !s.has_navigation) return false;
    if (!q) return true;
    const hay = [s.scene_id, s.display_name, ...(s.pois || []).map((p) => p.name)].join(" ").toLowerCase();
    return hay.includes(q);
  }});

  $("projCountBadge").textContent = `${{filtered.length}} / ${{publishedScenes.length}} scene${{publishedScenes.length === 1 ? "" : "s"}}`;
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
        <div class="proj-name" title="${{sc.display_name}}">${{sc.display_name}}</div>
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
      loadSceneInFrame(sc.studio_viewer_url, `${{sc.display_name}} · SYMBIONEX-R Studio`, sc.has_navigation ? "Studio / NavMesh" : "Studio / 3D", sc.ar_url);
    }};
    actions.appendChild(openBtn);

    if (sc.model_viewer_url) {{
      const b = document.createElement("button");
      b.type = "button";
      b.className = "btn-compact";
      b.textContent = "View Mesh";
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
    if (sc.geometry_viewer_url) {{
      const b = document.createElement("button");
      b.type = "button";
      b.className = "btn-compact";
      b.textContent = "Geometry OBJ";
      b.onclick = () => {{
        setActiveInspector(sc);
        loadSceneInFrame(sc.geometry_viewer_url, `${{sc.display_name}} · Geometry`, "Geometry", sc.ar_url);
      }};
      actions.appendChild(b);
    }}
    if (sc.has_navigation && sc.ar_url) {{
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
      // Auto-load a crisp, fast-loading scene first so mobile & Edge browsers render immediately
      const fastDefault = publishedScenes.find((s) => s.has_splat && s.has_navigation && s.total_mb <= 25) || publishedScenes[0];
      setActiveInspector(fastDefault);
      loadSceneInFrame(fastDefault.studio_viewer_url, `${{fastDefault.display_name}} · SYMBIONEX-R Studio`, fastDefault.has_navigation ? "Studio / NavMesh" : "Studio / 3D", fastDefault.ar_url);
    }}
  }} catch (err) {{
    $("projList").innerHTML = `<div class="err-text" style="display:block;">Failed to load scenes.json: ${{err.message}}</div>`;
  }}
}}

document.querySelectorAll("#filterPills button").forEach((btn) => {{
  btn.onclick = () => {{
    activeFilter = btn.dataset.filter || "all";
    document.querySelectorAll("#filterPills button").forEach((b) => b.classList.toggle("active", b === btn));
    renderScenes();
  }};
}});
$("projFilter").oninput = renderScenes;
boot();
</script>
</body>
</html>
"""


def _pretty_scene_title(scene_id: str) -> str:
    if scene_id in _SCENE_TITLE_MAP:
        return _SCENE_TITLE_MAP[scene_id]
    if scene_id == EXAMPLE_SCENE_ID:
        return "Example Scene"
    return scene_id


def export_static_bundle(
    scene_ids: list[str],
    out_dir: Path,
    projects_root: Path | None = None,
    root: Path = ROOT,
    web_optimize: bool = True,
    max_tex_dim: int | None = 2048,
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

    # 2. Copy shared web design assets (CSS, self-hosted fonts, logo)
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

    for sub in ("projects", "examples"):
        stale = out_dir / sub
        if stale.exists():
            shutil.rmtree(stale)

    # 4. Export each authorized scene cleanly
    exported_scenes: list[dict[str, Any]] = []
    for raw_sid in scene_ids:
        sid, scene_out, scene_nav = resolve_scene_dirs(raw_sid, proj_root, root)
        rel_base = Path("examples") / "creatine-jar" if sid == EXAMPLE_SCENE_ID else Path("projects") / sid
        dst_scene = out_dir / rel_base
        dst_out = dst_scene / "output"
        dst_nav = dst_scene / "navigation"
        dst_out.mkdir(parents=True, exist_ok=True)
        dst_nav.mkdir(parents=True, exist_ok=True)

        has_nav = (scene_nav / "navmesh.bin").is_file()
        has_real_ar_markers = False
        if scene_nav.is_dir():
            shutil.copytree(scene_nav, dst_nav, dirs_exist_ok=True)
            has_real_ar_markers = (dst_nav / "ar_markers.json").is_file()
        if not has_real_ar_markers:
            (dst_nav / "ar_markers.json").write_text(json.dumps({"version": 1, "markers": []}, indent=2), encoding="utf-8")
        if not (dst_nav / "pois.json").is_file():
            (dst_nav / "pois.json").write_text(json.dumps({"version": 1, "pois": []}, indent=2), encoding="utf-8")
        if not (dst_nav / "scale_calibration.json").is_file():
            (dst_nav / "scale_calibration.json").write_text(json.dumps({"factor": 1.0}, indent=2), encoding="utf-8")
        if not (dst_nav / "navigation_metadata.json").is_file():
            (dst_nav / "navigation_metadata.json").write_text(
                json.dumps({"schema_version": 1, "status": "not_generated", "has_splat": (scene_out / "splat.ply").is_file()}, indent=2),
                encoding="utf-8",
            )
        if not (dst_nav / "obstacles.json").is_file():
            (dst_nav / "obstacles.json").write_text(json.dumps({"obstacles": []}, indent=2), encoding="utf-8")
        if not (dst_nav / "floor_regions.json").is_file():
            (dst_nav / "floor_regions.json").write_text(json.dumps({"regions": []}, indent=2), encoding="utf-8")

        src_obj = scene_out / "model.obj"
        mesh_rel_name: str | None = None
        mesh_format: str | None = None
        glb_stats: dict[str, Any] | None = None

        if src_obj.is_file() and web_optimize:
            dst_glb = dst_out / "model.glb"
            glb_stats = convert_obj_to_glb(src_obj, dst_glb, quantize=True, max_tex_dim=max_tex_dim)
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
        src_ply = scene_out / "splat.ply"
        if src_ply.is_file():
            if web_optimize and convert_ply_to_spz(src_ply, dst_out / "splat.spz", root=root):
                splat_rel_name = "splat.spz"
            else:
                shutil.copy2(src_ply, dst_out / "splat.ply")
                splat_rel_name = "splat.ply"
            if (scene_out / "splat_frame.json").is_file():
                shutil.copy2(scene_out / "splat_frame.json", dst_out / "splat_frame.json")

        geom_rel_url: str | None = None
        if (scene_out / "geometry").is_dir() and (scene_out / "geometry" / "primitives.obj").is_file():
            shutil.copytree(scene_out / "geometry", dst_out / "geometry")
            geom_rel_url = f"/viewer/index.html?model=/{(rel_base / 'output' / 'geometry' / 'primitives.obj').as_posix()}&scene={sid}&static=1"

        info_data: dict[str, Any] = {}
        if (scene_out / "info.json").is_file():
            info_data = _sanitize_info_json(json.loads((scene_out / "info.json").read_text(encoding="utf-8")))
            (dst_out / "info.json").write_text(json.dumps(info_data, indent=2), encoding="utf-8")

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
        ar_url = f"/viewer/ar.html?scene={sid}&static=1" if has_nav else None
        floor_map_url = "/" + (rel_base / "navigation" / "floor_map.png").as_posix() if (dst_nav / "floor_map.png").is_file() else None

        scene_bytes = sum(f.stat().st_size for f in dst_scene.rglob("*") if f.is_file())
        formats = []
        if mesh_format:
            formats.append(mesh_format)
        if splat_rel_name:
            formats.append("SPZ 3DGS" if splat_rel_name.endswith(".spz") else "3DGS")
        if has_nav:
            formats.append("NavMesh")

        exported_scenes.append({
            "scene_id": sid,
            "display_name": _pretty_scene_title(sid),
            "quality": str((info_data.get("options") or {}).get("quality") or "normal").title(),
            "triangles": info_data.get("triangles") or (glb_stats["triangles"] if glb_stats else None),
            "registered": info_data.get("registered"),
            "frames": info_data.get("frames"),
            "size_m": info_data.get("size_m"),
            "walkable_area_m2": (nav_meta.get("navmesh") or {}).get("walkable_area_m2") if has_nav else None,
            "walkable_regions": (nav_meta.get("navmesh") or {}).get("walkable_regions_count") if has_nav else None,
            "poi_count": len(pois_list),
            "pois": [{"id": p.get("id"), "name": p.get("name"), "category": p.get("category")} for p in pois_list],
            "has_mesh": mesh_rel_name is not None,
            "mesh_format": mesh_format,
            "model_file": mesh_rel_name,
            "has_splat": splat_rel_name is not None,
            "splat_file": splat_rel_name,
            "has_navigation": has_nav,
            "has_ar_markers": has_real_ar_markers,
            "formats": formats,
            "studio_viewer_url": studio_url,
            "model_viewer_url": mesh_url if mesh_rel_name else None,
            "splat_viewer_url": splat_url,
            "geometry_viewer_url": geom_rel_url,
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
    largest_assets = sorted(asset_rows, key=lambda r: r["bytes"], reverse=True)[:20]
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
    parser.add_argument("--raw", action="store_true", help="Copy raw model.obj/.mtl/textures/ply instead of GLB/SPZ.")
    parser.add_argument("--max-tex", type=int, default=2048, help="Max texture dimension for GLB export (0 keeps full 8K).")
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

    manifest = export_static_bundle(
        scene_ids,
        out_dir,
        web_optimize=not args.raw,
        max_tex_dim=None if args.max_tex <= 0 else args.max_tex,
    )
    print(f"Exported {manifest['scene_count']} scene(s) to {out_dir.resolve()} ({manifest['total_size_mb']} MB, {manifest['file_count']} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
