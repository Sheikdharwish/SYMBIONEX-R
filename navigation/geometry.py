"""Read-only parser and computational geometry extractor for reconstructed OBJ meshes.

Never alters the source model.obj; computes triangle attributes and builds an independent
computational navigation mesh with non-floor ceiling-top caps stripped while preserving walls,
ceilings (for overhead clearance), doorways, and all furniture/obstacles.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class MeshData:
    """In-memory read-only triangle soup in calibrated metric Y-up coordinates."""

    vertices: np.ndarray     # (N, 3) float64
    faces: np.ndarray        # (M, 3) int32
    normals: np.ndarray      # (M, 3) float64 unit normals
    areas: np.ndarray        # (M,) float64
    centroids: np.ndarray    # (M, 3) float64
    source_path: Path
    scale_factor: float

    @property
    def bounds_min(self) -> tuple[float, float, float]:
        mn = self.vertices.min(axis=0)
        return (float(mn[0]), float(mn[1]), float(mn[2]))

    @property
    def bounds_max(self) -> tuple[float, float, float]:
        mx = self.vertices.max(axis=0)
        return (float(mx[0]), float(mx[1]), float(mx[2]))


def source_signature(obj_path: Path, splat_frame_path: Path | None = None) -> str:
    """Fast deterministic fingerprint of the reconstruction inputs (stat-based + header hash)."""
    h = hashlib.sha256()
    for p in (obj_path, splat_frame_path):
        if p is not None and p.exists():
            st = p.stat()
            h.update(f"{p.name}:{st.st_size}:{st.st_mtime_ns};".encode("utf-8"))
            with p.open("rb") as fh:
                h.update(fh.read(65536))
    return h.hexdigest()[:24]


def load_obj_mesh(obj_path: Path, scale_factor: float = 1.0) -> MeshData:
    """Reads vertices and triangular faces (fan-triangulating quads/n-gons if present) read-only."""
    if not obj_path.is_file():
        raise FileNotFoundError(f"Reconstructed mesh not found: {obj_path}")

    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int]] = []
    with obj_path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line or line[0] in ("#", "u", "m", "o", "g", "s"):
                continue
            if line.startswith("v "):
                parts = line.split()
                if len(parts) >= 4:
                    verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
            elif line.startswith("f "):
                parts = line.split()[1:]
                if len(parts) < 3:
                    continue
                n_v = len(verts)
                idxs: list[int] = []
                for tok in parts:
                    vi = int(tok.split("/")[0])
                    idxs.append(vi - 1 if vi > 0 else n_v + vi)
                v0 = idxs[0]
                for k in range(1, len(idxs) - 1):
                    faces.append((v0, idxs[k], idxs[k + 1]))

    if not verts or not faces:
        raise ValueError(f"Mesh '{obj_path.name}' contains no valid triangles.")

    v_arr = np.asarray(verts, dtype=np.float64) * float(scale_factor)
    f_arr = np.asarray(faces, dtype=np.int32)

    tri = v_arr[f_arr]
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    double_area = np.linalg.norm(cross, axis=1)
    keep = double_area > 1e-10
    f_arr = f_arr[keep]
    cross = cross[keep]
    double_area = double_area[keep]

    if len(f_arr) == 0:
        raise ValueError(f"Mesh '{obj_path.name}' has only degenerate triangles.")

    normals = cross / double_area[:, None]
    areas = 0.5 * double_area
    centroids = tri[keep].mean(axis=1)
    return MeshData(
        vertices=v_arr,
        faces=f_arr,
        normals=normals,
        areas=areas,
        centroids=centroids,
        source_path=obj_path,
        scale_factor=float(scale_factor),
    )


def load_camera_views(splat_frame_path: Path | None, scale_factor: float = 1.0) -> np.ndarray:
    """Returns (K, 3) world-space metric camera positions from splat_frame.json if available."""
    if splat_frame_path is None or not splat_frame_path.is_file():
        return np.empty((0, 3), dtype=np.float64)
    try:
        data = json.loads(splat_frame_path.read_text(encoding="utf-8"))
        views = data.get("views") or []
        if not views:
            return np.empty((0, 3), dtype=np.float64)
        pts = np.asarray([v["position"] for v in views], dtype=np.float64) * float(scale_factor)
        return pts.reshape(-1, 3)
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return np.empty((0, 3), dtype=np.float64)


def compact_submesh(vertices: np.ndarray, faces: np.ndarray, face_mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Returns tightly packed (vertices_f32, faces_u32) for selected triangles."""
    sel_faces = faces[face_mask]
    if len(sel_faces) == 0:
        return np.empty((0, 3), dtype=np.float32), np.empty((0, 3), dtype=np.uint32)
    unique_v, inverse = np.unique(sel_faces.ravel(), return_inverse=True)
    sub_v = np.ascontiguousarray(vertices[unique_v], dtype=np.float32)
    sub_f = np.ascontiguousarray(inverse.reshape(-1, 3), dtype=np.uint32)
    return sub_v, sub_f
