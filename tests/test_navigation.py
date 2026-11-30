"""Comprehensive tests for SYMBIONEX-R navigation, coordinates, floor detection, POIs, maps, and HTTP APIs."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
import io
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import web_app  # noqa: E402
from navigation import coords, floor, geometry, navmesh, obstacles, pois, routes, storage  # noqa: E402


def _make_two_room_obj(path: Path) -> None:
    """Builds a synthetic two-room indoor mesh with a separating wall, doorway, and a table."""
    tris = []

    def add_box(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float, flip_top: bool = False) -> None:
        # Top face (+Y)
        if not flip_top:
            tris.append(((x0, y1, z0), (x0, y1, z1), (x1, y1, z1)))
            tris.append(((x0, y1, z0), (x1, y1, z1), (x1, y1, z0)))
        # Bottom face (-Y)
        tris.append(((x0, y0, z0), (x1, y0, z1), (x0, y0, z1)))
        tris.append(((x0, y0, z0), (x1, y0, z0), (x1, y0, z1)))
        # Vertical walls
        tris.append(((x0, y0, z0), (x0, y1, z0), (x1, y1, z0)))
        tris.append(((x0, y0, z0), (x1, y1, z0), (x1, y0, z0)))
        tris.append(((x0, y0, z1), (x1, y1, z1), (x0, y1, z1)))
        tris.append(((x0, y0, z1), (x1, y0, z1), (x1, y1, z1)))
        tris.append(((x0, y0, z0), (x0, y0, z1), (x0, y1, z1)))
        tris.append(((x0, y0, z0), (x0, y1, z1), (x0, y1, z0)))
        tris.append(((x1, y0, z0), (x1, y1, z1), (x1, y0, z1)))
        tris.append(((x1, y0, z0), (x1, y1, z0), (x1, y1, z1)))

    # Main floor (8m x 6m) at y=0
    tris.append(((-4.0, 0.0, -3.0), (-4.0, 0.0, 3.0), (4.0, 0.0, 3.0)))
    tris.append(((-4.0, 0.0, -3.0), (4.0, 0.0, 3.0), (4.0, 0.0, -3.0)))

    # Ceiling slab at y=2.8 (downward normal inside room, plus noisy upward cap above)
    tris.append(((-4.0, 2.8, -3.0), (4.0, 2.8, 3.0), (-4.0, 2.8, 3.0)))
    tris.append(((-4.0, 2.8, -3.0), (4.0, 2.8, -3.0), (4.0, 2.8, 3.0)))
    tris.append(((-4.0, 2.9, -3.0), (-4.0, 2.9, 3.0), (4.0, 2.9, 3.0)))
    tris.append(((-4.0, 2.9, -3.0), (4.0, 2.9, 3.0), (4.0, 2.9, -3.0)))

    # Dividing wall at x=0 with doorway opening at z in [1.2, 2.6]
    add_box(-0.12, 0.0, -3.0, 0.12, 2.8, 1.2)
    add_box(-0.12, 0.0, 2.6, 0.12, 2.8, 3.0)

    # Large table on floor in room 1 (x in [-2.6, -1.0], z in [-1.0, 0.6], height 0.78m)
    add_box(-2.6, 0.0, -1.0, -1.0, 0.78, 0.6)

    # Sealed unreachable alcove on far side (x in [5.5, 7.5], completely separated)
    tris.append(((5.5, 0.0, -1.0), (5.5, 0.0, 1.0), (7.5, 0.0, 1.0)))
    tris.append(((5.5, 0.0, -1.0), (7.5, 0.0, 1.0), (7.5, 0.0, -1.0)))

    lines = ["mtllib model.mtl", "usemtl m0"]
    v_idx = 1
    for a, b, c in tris:
        for pt in (a, b, c):
            lines.append(f"v {pt[0]:.4f} {pt[1]:.4f} {pt[2]:.4f}")
        lines.append(f"f {v_idx} {v_idx+1} {v_idx+2}")
        v_idx += 3
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class NavigationPipelineTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.proj = self.root / "projects" / "demo_room"
        self.out = self.proj / "output"
        self.nav = self.proj / "navigation"
        self.out.mkdir(parents=True)
        _make_two_room_obj(self.out / "model.obj")
        (self.out / "model.mtl").write_text("newmtl m0\nKd 0.8 0.8 0.8\n", encoding="utf-8")
        (self.out / "info.json").write_text(json.dumps({"options": {"camera_height_m": 1.5}}), encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_coords_bidirectional_consistency(self):
        cal = coords.ScaleCalibration(factor=1.5)
        raw = (2.0, 0.0, -4.0)
        met = cal.to_metric(raw)
        self.assertEqual(met, (3.0, 0.0, -6.0))
        self.assertEqual(cal.to_raw(met), raw)

        proj = coords.MapProjection(origin_x=-5.0, origin_z=-5.0, resolution_m=0.05, width=200, height=200)
        col, row = proj.world_to_grid(1.25, -2.5)
        wx, wz = proj.grid_to_world(col, row)
        self.assertAlmostEqual(wx, 1.25, places=6)
        self.assertAlmostEqual(wz, -2.5, places=6)

    def test_navmesh_floor_wall_table_and_unreachable_rejection(self):
        meta = navmesh.build_navigation_assets(self.out, self.nav, force=True)
        self.assertEqual(meta["status"], "ready")
        self.assertAlmostEqual(meta["floor"]["floor_y"], 0.0, delta=0.15)
        self.assertAlmostEqual(meta["floor"]["ceiling_y"], 2.8, delta=0.25)

        # Verify table top (y=0.78) and ceiling roof (y=2.9) were NOT marked walkable
        fr = json.loads((self.nav / "floor_regions.json").read_text(encoding="utf-8"))
        for reg in fr["regions"]:
            if reg["walkable"]:
                self.assertLess(reg["median_y"], 0.35)

        # Cache hit on second run with identical inputs
        cached = navmesh.build_navigation_assets(self.out, self.nav, force=False)
        self.assertTrue(cached["cache_hit"])

        # Wall avoidance: route from (-2.5, 0, -2.0) to (2.5, 0, -2.0) MUST detour through doorway (z >= 1.2)
        res = routes.compute_route(self.nav, (-2.5, 0.0, -2.0), (2.5, 0.0, -2.0), "Room B Desk")
        self.assertTrue(res["success"], res)
        self.assertGreater(res["distance_m"], 7.5)  # Straight-line across wall would be 5.0m; doorway detour > 7.5m
        self.assertTrue(any(wp["z"] >= 1.0 for wp in res["waypoints"]), f"Did not route through doorway: {res['waypoints']}")
        self.assertGreaterEqual(len(res["instructions"]), 2)

        # Unreachable sealed alcove at (6.5, 0, 0) must fail cleanly
        bad = routes.compute_route(self.nav, (-2.5, 0.0, -2.0), (6.5, 0.0, 0.0), "Sealed Alcove")
        self.assertFalse(bad["success"])

    def test_poi_persistence_and_http_endpoints(self):
        mgr = web_app.JobManager(uploads_root=self.root / "up", projects_root=self.root / "projects", root=self.root)
        srv = web_app.create_server("127.0.0.1", 0, manager=mgr, web_dir=web_app.WEB_DIR, root_dir=self.root)
        port = srv.server_port
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            def req(path, method="GET", body=None):
                r = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(body).encode() if body is not None else None,
                    method=method,
                    headers={"Content-Type": "application/json"} if body is not None else {},
                )
                try:
                    with urllib.request.urlopen(r, timeout=30) as resp:
                        return resp.status, resp.read()
                except urllib.error.HTTPError as e:
                    return e.code, e.read()

            # Auto-generate navigation assets
            st, raw = req("/api/scenes/demo_room/navigation?auto=1")
            self.assertEqual(st, 200)
            bundle = json.loads(raw)
            self.assertTrue(bundle["navigation_ready"])

            # Create POI
            st, raw = req("/api/scenes/demo_room/pois", "POST", {
                "name": "Reception Desk",
                "category": "Reception",
                "description": "Main front counter",
                "aliases": ["front desk", "lobby"],
                "anchor": [2.2, 0.9, -1.5],
                "approach": [2.0, 0.0, -1.5],
            })
            self.assertEqual(st, 201)
            poi = json.loads(raw)["poi"]

            # Update POI
            st, raw = req(f"/api/scenes/demo_room/pois/{poi['id']}", "PUT", {"name": "Main Reception"})
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(raw)["poi"]["name"], "Main Reception")

            # Route API
            st, raw = req("/api/scenes/demo_room/route", "POST", {
                "start": [-2.5, 0.0, -2.0],
                "end": [2.0, 0.0, -1.5],
                "destination_name": "Main Reception",
            })
            self.assertEqual(st, 200)
            route = json.loads(raw)
            self.assertTrue(route["success"])

            # Export navigation zip
            st, zbytes = req("/api/scenes/demo_room/navigation/export.zip")
            self.assertEqual(st, 200)
            with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
                names = set(zf.namelist())
                self.assertIn("navmesh.bin", names)
                self.assertIn("floor_map.png", names)
                self.assertIn("pois.json", names)

            # Delete POI
            st, _ = req(f"/api/scenes/demo_room/pois/{poi['id']}", "DELETE")
            self.assertEqual(st, 200)

            # Path traversal rejected
            st, _ = req("/api/scenes/..%2F..%2Fetc/navigation")
            self.assertIn(st, (400, 404))
            st2, _ = req("/api/scenes/..bad/navigation")
            self.assertEqual(st2, 400)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
