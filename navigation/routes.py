"""Obstacle-aware route calculation and turn-by-turn instruction generation."""
from __future__ import annotations

import math
from pathlib import Path

from .navmesh import query_route_cli

DEFAULT_WALK_SPEED_MPS = 1.25


def generate_turn_instructions(waypoints: list[dict], destination_name: str = "Destination") -> list[dict]:
    """Derives geometric turn-by-turn walking instructions directly from Detour route waypoints."""
    if len(waypoints) < 2:
        return []

    # Collapse nearly-collinear micro-steps (< 0.15m) so instructions stay readable.
    pts = [waypoints[0]]
    for wp in waypoints[1:-1]:
        prev = pts[-1]
        if math.hypot(wp["x"] - prev["x"], wp["z"] - prev["z"]) >= 0.15:
            pts.append(wp)
    pts.append(waypoints[-1])

    instructions: list[dict] = []
    cum_dist = 0.0
    for i in range(len(pts) - 1):
        a = pts[i]
        b = pts[i + 1]
        dx = b["x"] - a["x"]
        dy = b["y"] - a["y"]
        dz = b["z"] - a["z"]
        seg_len = math.hypot(dx, dy, dz)
        if seg_len < 1e-4:
            continue

        if i == 0:
            maneuver = "start"
            text = f"Head straight for {seg_len:.1f} m"
        else:
            p0 = pts[i - 1]
            vx0, vz0 = a["x"] - p0["x"], a["z"] - p0["z"]
            vx1, vz1 = dx, dz
            len0 = math.hypot(vx0, vz0)
            len1 = math.hypot(vx1, vz1)
            if len0 > 1e-5 and len1 > 1e-5:
                dot = (vx0 * vx1 + vz0 * vz1) / (len0 * len1)
                # Right-handed Y-up: cross_y = vz0 * vx1 - vx0 * vz1 (+ is left turn, - is right turn)
                cross_y = vz0 * vx1 - vx0 * vz1
                angle_deg = math.degrees(math.atan2(cross_y, max(-1.0, min(1.0, dot))))
            else:
                angle_deg = 0.0

            abs_a = abs(angle_deg)
            if abs_a < 22.0:
                maneuver = "straight"
                text = f"Continue straight for {seg_len:.1f} m"
            elif abs_a < 58.0:
                maneuver = "bear_left" if angle_deg > 0 else "bear_right"
                side = "left" if angle_deg > 0 else "right"
                text = f"Bear {side}, then walk {seg_len:.1f} m"
            elif abs_a < 128.0:
                maneuver = "turn_left" if angle_deg > 0 else "turn_right"
                side = "left" if angle_deg > 0 else "right"
                text = f"Turn {side} and walk {seg_len:.1f} m"
            else:
                maneuver = "sharp_left" if angle_deg > 0 else "sharp_right"
                side = "left" if angle_deg > 0 else "right"
                text = f"Make a sharp {side} turn and walk {seg_len:.1f} m"

        instructions.append({
            "step": len(instructions) + 1,
            "maneuver": maneuver,
            "text": text,
            "distance_m": round(seg_len, 2),
            "at_distance_m": round(cum_dist, 2),
            "position": [round(a["x"], 4), round(a["y"], 4), round(a["z"], 4)],
            "next_position": [round(b["x"], 4), round(b["y"], 4), round(b["z"], 4)],
        })
        cum_dist += seg_len

    end_pt = pts[-1]
    instructions.append({
        "step": len(instructions) + 1,
        "maneuver": "arrive",
        "text": f"Arrive at {destination_name}",
        "distance_m": 0.0,
        "at_distance_m": round(cum_dist, 2),
        "position": [round(end_pt["x"], 4), round(end_pt["y"], 4), round(end_pt["z"], 4)],
        "next_position": [round(end_pt["x"], 4), round(end_pt["y"], 4), round(end_pt["z"], 4)],
    })
    return instructions


def compute_route(
    nav_dir: Path,
    start: tuple[float, float, float],
    end: tuple[float, float, float],
    destination_name: str = "Destination",
    walking_speed_mps: float = DEFAULT_WALK_SPEED_MPS,
) -> dict:
    """Computes an obstacle-aware walkable route from navmesh.bin and returns waypoints + turn guidance."""
    nav_bin = nav_dir / "navmesh.bin"
    res = query_route_cli(nav_bin, start, end)
    if not res.get("success"):
        return {
            "success": False,
            "reason": res.get("reason", "no_walkable_route"),
            "error": _human_route_error(res),
            "latency_ms": res.get("latency_ms"),
        }

    waypoints = res["waypoints"]
    dist_m = float(res["distance_m"])
    speed = max(0.3, min(3.5, float(walking_speed_mps)))
    eta_s = dist_m / speed
    instructions = generate_turn_instructions(waypoints, destination_name=destination_name)

    return {
        "success": True,
        "waypoints": waypoints,
        "distance_m": round(dist_m, 2),
        "estimated_time_s": round(eta_s, 1),
        "assumed_walking_speed_mps": speed,
        "instructions": instructions,
        "start_snapped": res.get("start_snapped"),
        "end_snapped": res.get("end_snapped"),
        "latency_ms": res.get("latency_ms"),
    }


def _human_route_error(res: dict) -> str:
    reason = res.get("reason", "")
    if reason == "start_outside_navmesh":
        return "No walkable route found: starting position is outside the navigable floor mesh."
    if reason == "destination_outside_navmesh":
        return "No walkable route found: destination is outside the navigable floor mesh. Choose a reachable approach point."
    if reason == "unreachable_disconnected_region":
        return "No walkable route found: destination is separated from your location by walls, obstacles, or an unbridged gap."
    return "No walkable route found between the current location and destination."
