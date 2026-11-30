"""Persistent per-scene Point of Interest (POI) storage, validation, and import/export."""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import secrets
import threading
from pathlib import Path
from typing import Any

POI_CATEGORIES = (
    "Entrance",
    "Exit",
    "Classroom",
    "Meeting Room",
    "Workstation",
    "Desk",
    "Reception",
    "Equipment",
    "Restroom",
    "Emergency Exit",
    "Staircase",
    "Elevator",
    "Doorway",
    "Custom",
)

_LOCKS: dict[Path, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    key = path.resolve()
    with _LOCKS_GUARD:
        if key not in _LOCKS:
            _LOCKS[key] = threading.Lock()
        return _LOCKS[key]


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _clean_vec3(val: Any, field: str) -> list[float]:
    if not isinstance(val, (list, tuple)) or len(val) != 3:
        raise ValueError(f"'{field}' must be a 3-element [x, y, z] coordinate.")
    out: list[float] = []
    for v in val:
        f = float(v)
        if not math.isfinite(f):
            raise ValueError(f"'{field}' contains non-finite coordinate.")
        out.append(round(f, 5))
    return out


def _clean_aliases(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, str):
        items = [s.strip() for s in val.split(",")]
    elif isinstance(val, list):
        items = [str(s).strip() for s in val]
    else:
        raise ValueError("'aliases' must be a list of strings or comma-separated string.")
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item.lower() not in seen and len(out) < 24:
            seen.add(item.lower())
            out.append(item[:64])
    return out


def _clean_camera_view(val: Any) -> dict | None:
    if val is None:
        return None
    if not isinstance(val, dict):
        raise ValueError("'camera_view' must be an object with position and target.")
    return {
        "position": _clean_vec3(val.get("position"), "camera_view.position"),
        "target": _clean_vec3(val.get("target"), "camera_view.target"),
    }


def _validate_poi_fields(payload: dict, partial: bool = False) -> dict:
    cleaned: dict[str, Any] = {}
    if not partial or "name" in payload:
        name = str(payload.get("name", "")).strip()
        if not name:
            raise ValueError("POI name is required.")
        if len(name) > 120:
            raise ValueError("POI name must be 120 characters or fewer.")
        cleaned["name"] = name

    if not partial or "description" in payload:
        cleaned["description"] = str(payload.get("description", "")).strip()[:500]

    if not partial or "category" in payload:
        cat = str(payload.get("category", "Custom")).strip() or "Custom"
        if cat not in POI_CATEGORIES:
            cat = "Custom"
        cleaned["category"] = cat

    if not partial or "aliases" in payload:
        cleaned["aliases"] = _clean_aliases(payload.get("aliases"))

    if not partial or "anchor" in payload:
        cleaned["anchor"] = _clean_vec3(payload.get("anchor"), "anchor")

    if not partial or "approach" in payload:
        if "approach" in payload and payload["approach"] is not None:
            cleaned["approach"] = _clean_vec3(payload["approach"], "approach")
        elif not partial:
            cleaned["approach"] = list(cleaned["anchor"])

    if "camera_view" in payload:
        cleaned["camera_view"] = _clean_camera_view(payload.get("camera_view"))
    elif not partial:
        cleaned["camera_view"] = None

    if not partial or "floor_id" in payload:
        try:
            floor_id = int(payload.get("floor_id", 0))
        except (TypeError, ValueError):
            raise ValueError("'floor_id' must be an integer.")
        cleaned["floor_id"] = floor_id

    return cleaned


def _read_store(pois_path: Path) -> dict:
    if not pois_path.is_file():
        return {"version": 1, "pois": []}
    try:
        data = json.loads(pois_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("pois"), list):
            return {"version": 1, "pois": []}
        return {"version": int(data.get("version", 1)), "pois": data["pois"]}
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "pois": []}


def _write_store(pois_path: Path, store: dict) -> None:
    pois_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = pois_path.with_name(f"{pois_path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(store, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, pois_path)


def list_pois(nav_dir: Path) -> list[dict]:
    pois_path = nav_dir / "pois.json"
    with _lock_for(pois_path):
        return list(_read_store(pois_path)["pois"])


def create_poi(nav_dir: Path, payload: dict) -> dict:
    pois_path = nav_dir / "pois.json"
    fields = _validate_poi_fields(payload, partial=False)
    now = _utc_now()
    poi = {
        "id": f"poi_{secrets.token_hex(4)}",
        **fields,
        "created_at": now,
        "updated_at": now,
    }
    with _lock_for(pois_path):
        store = _read_store(pois_path)
        store["pois"].append(poi)
        _write_store(pois_path, store)
    return poi


def update_poi(nav_dir: Path, poi_id: str, payload: dict) -> dict:
    pois_path = nav_dir / "pois.json"
    updates = _validate_poi_fields(payload, partial=True)
    with _lock_for(pois_path):
        store = _read_store(pois_path)
        for idx, existing in enumerate(store["pois"]):
            if existing.get("id") == poi_id:
                updated = {**existing, **updates, "id": poi_id, "updated_at": _utc_now()}
                store["pois"][idx] = updated
                _write_store(pois_path, store)
                return updated
    raise KeyError(f"POI '{poi_id}' not found.")


def delete_poi(nav_dir: Path, poi_id: str) -> dict:
    pois_path = nav_dir / "pois.json"
    with _lock_for(pois_path):
        store = _read_store(pois_path)
        before = len(store["pois"])
        store["pois"] = [p for p in store["pois"] if p.get("id") != poi_id]
        if len(store["pois"]) == before:
            raise KeyError(f"POI '{poi_id}' not found.")
        _write_store(pois_path, store)
    return {"deleted": poi_id, "remaining": len(store["pois"])}


def import_pois(nav_dir: Path, payload: dict, replace: bool = False) -> dict:
    pois_path = nav_dir / "pois.json"
    items = payload.get("pois") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise ValueError("Import payload must be a JSON object with a 'pois' list.")
    now = _utc_now()
    validated: list[dict] = []
    for raw in items:
        if not isinstance(raw, dict):
            raise ValueError("Each POI entry must be a JSON object.")
        fields = _validate_poi_fields(raw, partial=False)
        raw_id = str(raw.get("id", "")).strip()
        pid = raw_id if raw_id.startswith("poi_") and len(raw_id) <= 32 else f"poi_{secrets.token_hex(4)}"
        validated.append({
            "id": pid,
            **fields,
            "created_at": str(raw.get("created_at") or now),
            "updated_at": now,
        })

    with _lock_for(pois_path):
        store = _read_store(pois_path)
        if replace:
            store["pois"] = validated
        else:
            existing_ids = {p.get("id") for p in store["pois"]}
            for item in validated:
                if item["id"] in existing_ids:
                    item["id"] = f"poi_{secrets.token_hex(4)}"
                existing_ids.add(item["id"])
                store["pois"].append(item)
        _write_store(pois_path, store)
    return {"imported": len(validated), "total": len(store["pois"]), "pois": store["pois"]}
