"""Tests for SYMBIONEX-R performance optimizations: caching, keyframe selection, controller, quality gate, and progressive jobs."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import web_app  # noqa: E402
from core import cache, controller, frames, pipeline, quality_gate, tools  # noqa: E402


class OptimizationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_recommended_threads_respects_mode(self):
        ded = tools.recommended_threads("dedicated")
        resp = tools.recommended_threads("responsive")
        self.assertGreaterEqual(ded, resp)
        r_ded = tools.Runner(lambda _m: None, resource_mode="dedicated")
        r_resp = tools.Runner(lambda _m: None, resource_mode="responsive")
        self.assertGreaterEqual(r_ded.threads, r_resp.threads)

    def test_cache_store_hit_and_invalidation(self):
        vid = self.dir / "sample.mp4"
        vid.write_bytes(b"header" + b"\x01\x02" * 5000)
        fp1 = cache.input_fingerprint(vid)
        k1 = cache.stage_key(fp1, "frames", {"quality": "ultra"})
        k2 = cache.stage_key(fp1, "frames", {"quality": "high"})
        self.assertNotEqual(k1, k2)

        src = self.dir / "frames_src"
        src.mkdir()
        (src / "frame_00001.jpg").write_bytes(b"jpgdata")

        croot = cache.cache_root(self.dir)
        cache.save_stage(croot, k1, {"frames": src}, meta={"kept": 1})
        self.assertIsNotNone(cache.has_valid(croot, k1, ("frames/frame_00001.jpg",)))
        self.assertIsNone(cache.has_valid(croot, k2, ("frames/frame_00001.jpg",)))

    def test_intelligent_keyframes_skips_static_pause_keeps_motion(self):
        rng = np.random.default_rng(10)
        base = rng.random((40, 40), dtype=np.float32) * 0.4
        thumbs = []
        scores = []
        # 20 nearly stationary frames, then 20 strong motion frames
        for i in range(40):
            if i < 20:
                thumbs.append(base + rng.normal(0, 0.002, (40, 40)).astype(np.float32))
                scores.append(100.0 + (50.0 if i == 10 else 0.0))
            else:
                shift = np.roll(base, shift=i - 19, axis=1)
                thumbs.append(shift + rng.normal(0, 0.08, (40, 40)).astype(np.float32))
                scores.append(120.0 + i)

        sel, rep = frames.select_intelligent_keyframes(scores, thumbs, target=20, fps=6.0)
        static_kept = [idx for idx in sel if idx < 20]
        moving_kept = [idx for idx in sel if idx >= 20]
        self.assertLessEqual(len(static_kept), 4)
        self.assertGreater(len(moving_kept), len(static_kept))
        self.assertGreater(rep["rejected_count"], 10)

    def test_controller_eta_no_fake_countdown_without_history(self):
        empty = controller.estimate_stage_etas(
            history=[], quality="ultra", selected_frames=None,
            stage_timings={}, active_stage="frames", stage_progress=0.0, mesh=True, splat=True,
        )
        self.assertFalse(empty["available"])
        self.assertIsNone(empty["mesh_eta_s"])

        hist = [{"quality": "ultra", "frames": 50, "timings_s": {"frames": 2.0, "sfm": 15.0, "mvs": 100.0, "splat": 120.0}}]
        with_hist = controller.estimate_stage_etas(
            history=hist, quality="ultra", selected_frames=100,
            stage_timings={"frames": 4.0}, active_stage="sfm", stage_progress=0.5, mesh=True, splat=True,
        )
        self.assertTrue(with_hist["available"])
        self.assertGreater(with_hist["mesh_eta_s"], 150.0)
        self.assertGreater(with_hist["hybrid_eta_s"], with_hist["mesh_eta_s"])

    def test_quality_gate_rejects_missing_navmesh(self):
        ok = quality_gate.evaluate_reconstruction(
            registered=40, total_frames=45, sparse_components=1, triangles=85000,
            nav_meta={"status": "ready", "navmesh": {"walkable_area_m2": 18.5, "walkable_regions_count": 1}},
        )
        self.assertTrue(ok.passed)

        bad = quality_gate.evaluate_reconstruction(
            registered=40, total_frames=45, sparse_components=1, triangles=85000,
            nav_meta={"status": "incomplete", "navmesh": {"walkable_area_m2": 0.0, "walkable_regions_count": 0}},
        )
        self.assertFalse(bad.passed)

    def test_progressive_job_exposes_telemetry_and_partial_mesh(self):
        root = self.dir
        uploads = root / "uploads"
        projects = root / "projects"
        projects.mkdir()
        gate_ev = threading.Event()

        def prog_run(opts: pipeline.Options, runner, report, on_stage=None):
            proj = projects / "prog_scan"
            out = proj / "output"
            out.mkdir(parents=True, exist_ok=True)
            obj = out / "model.obj"
            obj.write_text("v 0 0 0\nv 1 0 0\nv 0 0 1\nf 1 2 3\n", encoding="utf-8")
            if on_stage:
                on_stage("mesh_ready", {
                    "folder": proj, "model": obj, "triangles": 1,
                    "frames": 12, "registered": 12, "navigation_ready": True,
                    "timings_s": {"frames": 0.5, "sfm": 2.0, "mvs": 5.0},
                })
            gate_ev.wait(timeout=5)
            ply = out / "splat.ply"
            ply.write_bytes(b"ply\nformat binary_little_endian 1.0\nend_header\n")
            info = {"frames": 12, "registered": 12, "triangles": 1, "minutes": 0.1}
            (out / "info.json").write_text(json.dumps(info), encoding="utf-8")
            return pipeline.Result(proj, obj, ply, info)

        mgr = web_app.JobManager(uploads_root=uploads, projects_root=projects, root=root, run_fn=prog_run)
        srv = web_app.create_server("127.0.0.1", 0, manager=mgr, root_dir=web_app.ROOT)
        port = srv.server_port
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/jobs", data=b"", method="POST")) as r:
                jid = json.loads(r.read())["id"]
            with urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:{port}/api/jobs/{jid}/files?name=clip.mp4", data=b"0" * 128, method="POST"
            )) as r:
                self.assertEqual(r.status, 200)
            with urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:{port}/api/jobs/{jid}/start",
                data=json.dumps({"quality": "ultra", "mesh": True, "splat": True}).encode(),
                headers={"Content-Type": "application/json"}, method="POST"
            )) as r:
                self.assertEqual(r.status, 202)

            # Wait briefly until progressive mesh_ready appears while status is still running
            mid = {}
            for _ in range(40):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/jobs/{jid}") as r:
                    mid = json.loads(r.read())
                if mid.get("progressive", {}).get("mesh_ready"):
                    break
                time.sleep(0.05)
            self.assertEqual(mid["status"], "running")
            self.assertTrue(mid["progressive"]["mesh_ready"])
            self.assertEqual(mid["progressive"]["splat_stage"], "running")
            self.assertIsNotNone(mid["progressive"]["partial_viewer_url"])
        finally:
            gate_ev.set()
            srv.shutdown()
            srv.server_close()

    def test_cache_fingerprint_ignores_mtime_for_identical_file_bytes(self):
        import os
        p1 = self.dir / "upload_a.mp4"
        p2 = self.dir / "subdir" / "upload_b.mp4"
        p2.parent.mkdir()
        payload = b"ftypmp42" + b"\xab\xcd" * 16384
        p1.write_bytes(payload)
        p2.write_bytes(payload)
        os.utime(p2, (1_700_000_000, 1_700_000_123))
        self.assertEqual(cache.input_fingerprint(p1), cache.input_fingerprint(p2))

    def test_tile_planner_avoids_excessive_splitting(self):
        from core import tiles
        rng = np.random.default_rng(7)
        pts_xz = rng.uniform(-10.0, 10.0, size=(300, 2))
        pids = np.arange(300)
        # 63 overlapping corridor viewpoints where each sees 95% of points
        images = [tiles.ImageRecord(i + 1, b"", np.arange(0, 280)) for i in range(63)]
        res, splats, cap, plan_tiles = tiles.select_tile_plan(
            pts_xz, pids, images,
            budget_gb=2.76, width=2560, height=1440,
            resolution=1600, max_splats=tiles.TILE_SPLATS, max_preferred_tiles=2,
        )
        self.assertEqual(len(plan_tiles), 1)
        self.assertLessEqual(res, 1280)
        self.assertGreaterEqual(cap, 63)

    def test_serialize_job_skips_temporary_tile_directories(self):
        proj = self.dir / "projects" / "scan_tiles"
        tiles_out = proj / "output" / "_tiles" / "tile_0"
        tiles_out.mkdir(parents=True)
        (tiles_out / "splat.ply").write_bytes(b"temp")
        (proj / "output" / "model.obj").write_text("v 0 0 0\n", encoding="utf-8")

        mgr = web_app.JobManager(uploads_root=self.dir / "up", projects_root=self.dir / "projects", root=self.dir)
        job = web_app.Job(id="j1", kind="video", upload_dir=self.dir / "up" / "j1", status="done", project_folder=proj)
        payload = mgr.serialize_job(job)
        names = [f["name"] for f in payload["result"]["output_files"]]
        self.assertEqual(names, ["model.obj"])

        job.status = "running"
        running_payload = mgr.serialize_job(job)
        self.assertIsNone(running_payload["result"])


if __name__ == "__main__":
    unittest.main()
