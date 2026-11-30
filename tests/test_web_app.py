"""Tests for the local web upload & 3D reconstruction server. Run: python -m unittest discover tests"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import web_app  # noqa: E402
from core import pipeline  # noqa: E402


class WebAppTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.uploads = self.root / "uploads"
        self.projects = self.root / "projects"
        self.projects.mkdir(parents=True)

        def fake_run(opts: pipeline.Options, runner, report):
            report(0.5, "Building mock mesh")
            runner.log(f"Running on {opts.video}")
            proj = self.projects / "mock_scan"
            out = proj / "output"
            out.mkdir(parents=True, exist_ok=True)
            obj = out / "model.obj"
            obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
            (out / "model.mtl").write_text("newmtl m\nKd 1 1 1\n", encoding="utf-8")
            ply = out / "splat.ply"
            ply.write_bytes(b"ply\nformat binary_little_endian 1.0\nend_header\n")
            info = {"frames": 10, "registered": 10, "triangles": 1, "size_m": [1.0, 1.0, 0.5], "minutes": 0.1}
            (out / "info.json").write_text(json.dumps(info), encoding="utf-8")
            report(1.0, "Done")
            return pipeline.Result(proj, obj if opts.mesh else None, ply if opts.splat else None, info)

        self.manager = web_app.JobManager(
            uploads_root=self.uploads,
            projects_root=self.projects,
            root=web_app.ROOT,
            run_fn=fake_run,
        )
        # Override _rel_url root by pointing manager.root to self.root for project outputs
        self.manager.root = self.root
        self.srv = web_app.create_server("127.0.0.1", 0, manager=self.manager, root_dir=web_app.ROOT)
        self.port = self.srv.server_port
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self._tmp.cleanup()

    def req(self, path: str, method: str = "GET", body: bytes | None = None, headers: dict | None = None):
        url = f"http://127.0.0.1:{self.port}{path}"
        req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_index_status_and_private_paths(self):
        status, html = self.req("/")
        self.assertEqual(status, 200)
        self.assertIn(b"VIDEO &amp; IMAGES", html)

        status, body = self.req("/api/status")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIn(".mp4", data["video_ext"])
        self.assertIn(".jpg", data["photo_ext"])

        for blocked in ("/core/tools.py", "/viewer/../app.py", "/projects/"):
            self.assertEqual(self.req(blocked)[0], 404, blocked)

    def test_video_upload_run_and_zip_download(self):
        status, body = self.req("/api/jobs", method="POST", body=b"")
        self.assertEqual(status, 201)
        job_id = json.loads(body)["id"]

        status, body = self.req(f"/api/jobs/{job_id}/files?name=room.mp4", method="POST", body=b"fake-mp4-bytes")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["kind"], "video")

        # Cannot mix images or add a second video
        self.assertEqual(
            self.req(f"/api/jobs/{job_id}/files?name=extra.mp4", method="POST", body=b"123")[0], 400
        )
        self.assertEqual(
            self.req(f"/api/jobs/{job_id}/files?name=shot.jpg", method="POST", body=b"123")[0], 400
        )

        payload = json.dumps({"quality": "fast", "camera_height_m": 1.5, "mesh": True, "splat": True}).encode()
        status, _ = self.req(
            f"/api/jobs/{job_id}/start",
            method="POST",
            body=payload,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 202)

        for _ in range(50):
            status, body = self.req(f"/api/jobs/{job_id}")
            self.assertEqual(status, 200)
            job = json.loads(body)
            if job["status"] == "done":
                break
            time.sleep(0.05)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["result"]["model_url"], "/projects/mock_scan/output/model.obj")
        self.assertIn("model.obj", job["result"]["model_viewer_url"])

        status, zbytes = self.req(f"/api/jobs/{job_id}/download.zip")
        self.assertEqual(status, 200)
        with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
            self.assertIn("model.obj", zf.namelist())
            self.assertIn("model.mtl", zf.namelist())

    def test_photo_minimum_and_multi_image_run(self):
        _, body = self.req("/api/jobs", method="POST", body=b"")
        job_id = json.loads(body)["id"]

        # Unsupported extension rejected
        self.assertEqual(
            self.req(f"/api/jobs/{job_id}/files?name=bad.txt", method="POST", body=b"hi")[0], 400
        )

        for i in range(3):
            status, _ = self.req(f"/api/jobs/{job_id}/files?name=img_{i}.jpg", method="POST", body=b"jpg")
            self.assertEqual(status, 200)

        # Fewer than 8 images must fail validation
        start_body = json.dumps({"quality": "fast", "mesh": True, "splat": False}).encode()
        self.assertEqual(
            self.req(f"/api/jobs/{job_id}/start", method="POST", body=start_body)[0], 400
        )

        for i in range(3, 8):
            status, _ = self.req(f"/api/jobs/{job_id}/files?name=img_{i}.jpg", method="POST", body=b"jpg")
            self.assertEqual(status, 200)

        status, _ = self.req(f"/api/jobs/{job_id}/start", method="POST", body=start_body)
        self.assertEqual(status, 202)
        for _ in range(50):
            job = json.loads(self.req(f"/api/jobs/{job_id}")[1])
            if job["status"] == "done":
                break
            time.sleep(0.05)
        self.assertEqual(job["status"], "done")
        self.assertIsNotNone(job["result"]["model_url"])
        self.assertIsNone(job["result"]["splat_url"])


if __name__ == "__main__":
    unittest.main()
