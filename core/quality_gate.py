"""Strict geometric, camera registration, and navigation quality acceptance gates."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from . import sfm


@dataclass(frozen=True)
class QualityGateReport:
    passed: bool
    camera_registered: int
    camera_total: int
    registration_ratio: float
    sparse_components: int
    triangles: int
    walkable_area_m2: float | None
    walkable_regions: int | None
    warnings: tuple[str, ...]
    reasons: tuple[str, ...]

    def to_dict(self) -> dict:
        return asdict(self)


def evaluate_sfm(sparse_dir: Path, total_frames: int) -> tuple[bool, dict]:
    """Evaluates COLMAP sparse model quality: registration share & disconnected components."""
    models = [d for d in sparse_dir.iterdir() if d.is_dir() and sfm.registered_images(d) > 0] if sparse_dir.is_dir() else []
    best = max(models, key=sfm.registered_images, default=None)
    best_reg = sfm.registered_images(best) if best else 0
    ratio = best_reg / max(1, total_frames)
    passed = best is not None and ratio >= 0.70 and len(models) <= 1 and best_reg >= max(8, total_frames // 4)
    return passed, {
        "best_registered": best_reg,
        "total_frames": total_frames,
        "registration_ratio": round(ratio, 3),
        "sparse_components": len(models),
    }


def evaluate_reconstruction(
    registered: int,
    total_frames: int,
    sparse_components: int,
    triangles: int,
    nav_meta: dict | None = None,
) -> QualityGateReport:
    warnings: list[str] = []
    reasons: list[str] = []
    ratio = registered / max(1, total_frames)

    if registered < max(8, total_frames // 4):
        reasons.append(f"Too few cameras registered ({registered}/{total_frames}).")
    elif ratio < 0.60:
        warnings.append(f"Low registration share ({ratio:.0%}).")

    if sparse_components > 1:
        warnings.append(f"Sparse model split into {sparse_components} disconnected camera components.")

    if triangles > 0 and triangles < 2000:
        reasons.append(f"Mesh too coarse or incomplete ({triangles} triangles).")

    walk_area = None
    walk_regs = None
    if nav_meta:
        nm = nav_meta.get("navmesh") or {}
        walk_area = nm.get("walkable_area_m2")
        walk_regs = nm.get("walkable_regions_count")
        if nav_meta.get("status") != "ready" or not walk_area or walk_area <= 0.25:
            reasons.append("Generated mesh did not produce a valid navigable floor region.")
        elif walk_regs and walk_regs > 1:
            warnings.append(f"Walkable NavMesh contains {walk_regs} disconnected floor regions.")

    return QualityGateReport(
        passed=len(reasons) == 0,
        camera_registered=registered,
        camera_total=total_frames,
        registration_ratio=round(ratio, 3),
        sparse_components=sparse_components,
        triangles=triangles,
        walkable_area_m2=walk_area,
        walkable_regions=walk_regs,
        warnings=tuple(warnings),
        reasons=tuple(reasons),
    )
