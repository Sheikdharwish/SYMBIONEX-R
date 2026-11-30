"""Consistent spatial coordinate conversions between raw visual reconstruction space,
calibrated metric navigation space, 2D indoor map grid/pixels, and optional AR marker space.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class ScaleCalibration:
    """Optional real-world metric scale calibration applied on top of raw reconstruction units."""

    factor: float = 1.0
    measured_distance_m: float | None = None
    raw_distance: float | None = None
    point_a: tuple[float, float, float] | None = None
    point_b: tuple[float, float, float] | None = None
    note: str = ""

    def to_metric(self, xyz: Iterable[float]) -> tuple[float, float, float]:
        x, y, z = (float(v) for v in xyz)
        return (x * self.factor, y * self.factor, z * self.factor)

    def to_raw(self, xyz: Iterable[float]) -> tuple[float, float, float]:
        x, y, z = (float(v) for v in xyz)
        inv = 1.0 / self.factor if self.factor > 1e-9 else 1.0
        return (x * inv, y * inv, z * inv)

    def to_dict(self) -> dict:
        return {
            "factor": float(self.factor),
            "measured_distance_m": self.measured_distance_m,
            "raw_distance": self.raw_distance,
            "point_a": list(self.point_a) if self.point_a else None,
            "point_b": list(self.point_b) if self.point_b else None,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: dict | None) -> "ScaleCalibration":
        if not data:
            return cls()
        factor = float(data.get("factor", 1.0))
        if not (0.05 <= factor <= 50.0):
            raise ValueError("Calibration factor must be between 0.05 and 50.0.")
        pa = tuple(float(v) for v in data["point_a"]) if data.get("point_a") else None
        pb = tuple(float(v) for v in data["point_b"]) if data.get("point_b") else None
        return cls(
            factor=factor,
            measured_distance_m=float(data["measured_distance_m"]) if data.get("measured_distance_m") is not None else None,
            raw_distance=float(data["raw_distance"]) if data.get("raw_distance") is not None else None,
            point_a=pa,  # type: ignore[arg-type]
            point_b=pb,  # type: ignore[arg-type]
            note=str(data.get("note", "")),
        )


@dataclass(frozen=True)
class MapProjection:
    """Exact bidirectional mapping between metric XZ world coordinates and 2D occupancy grid/map pixels."""

    origin_x: float
    origin_z: float
    resolution_m: float
    width: int
    height: int

    def world_to_grid(self, x: float, z: float) -> tuple[float, float]:
        """Returns continuous (col, row) coordinates in the 2D map."""
        col = (float(x) - self.origin_x) / self.resolution_m
        row = (float(z) - self.origin_z) / self.resolution_m
        return col, row

    def grid_to_world(self, col: float, row: float) -> tuple[float, float]:
        """Returns world metric (x, z) corresponding to (col, row)."""
        x = self.origin_x + float(col) * self.resolution_m
        z = self.origin_z + float(row) * self.resolution_m
        return x, z

    def world_to_pixel(self, x: float, z: float, scale_px_per_cell: int = 1) -> tuple[float, float]:
        col, row = self.world_to_grid(x, z)
        return col * scale_px_per_cell, row * scale_px_per_cell

    def pixel_to_world(self, px: float, py: float, scale_px_per_cell: int = 1) -> tuple[float, float]:
        return self.grid_to_world(px / scale_px_per_cell, py / scale_px_per_cell)

    def to_dict(self) -> dict:
        return {
            "origin_x": round(self.origin_x, 6),
            "origin_z": round(self.origin_z, 6),
            "resolution_m": round(self.resolution_m, 6),
            "width": int(self.width),
            "height": int(self.height),
            "world_max_x": round(self.origin_x + self.width * self.resolution_m, 6),
            "world_max_z": round(self.origin_z + self.height * self.resolution_m, 6),
        }
