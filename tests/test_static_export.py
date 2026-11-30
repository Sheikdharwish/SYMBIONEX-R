"""Automated tests for SYMBIONEX-R static deployment bundle and lossless GLB exporter."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from navigation import navmesh, static_export  # noqa: E402
from tests.test_navigation import _make_two_room_obj  # noqa: E402


class StaticExportTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.proj = self.root / "projects" / "demo_public_room"
        self.out = self.proj / "output"
        self.nav = self.proj / "navigation"
        self.out.mkdir(parents=True)
        _make_two_room_obj(self.out / "model.obj")
        (self.out / "model.mtl").write_text("newmtl m0\nKd 0.8 0.8 0.8\n", encoding="utf-8")
        (self.out / "info.json").write_text(
            json.dumps({
                "video": r"C:\Users\private\captures\demo_public.mp4",
                "options": {"video": r"C:\Users\private\captures\demo_public.mp4", "quality": "ultra"},
                "triangles": 46,
            }),
            encoding="utf-8",
        )
        navmesh.build_navigation_assets(self.out, self.nav, force=True)

        # Copy required minimal UI folders under temporary root so export_static_bundle is self-contained
        for rel in ("viewer", "web", "branding"):
            (self.root / rel).mkdir(parents=True, exist_ok=True)
        (self.root / "viewer" / "index.html").write_text("<html></html>", encoding="utf-8")
        (self.root / "web" / "styles.css").write_text("body {}", encoding="utf-8")
        (self.root / "LICENSE").write_text("MIT License", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_export_bundle_sanitizes_paths_builds_glb_and_valid_vercel_json(self):
        deploy_dir = self.root / "deploy_out"
        manifest = static_export.export_static_bundle(
            ["demo_public_room"],
            deploy_dir,
            projects_root=self.root / "projects",
            root=self.root,
            web_optimize=True,
        )
        self.assertEqual(manifest["scene_count"], 1)
        scene = manifest["scenes"][0]
        self.assertEqual(scene["mesh_format"], "GLB")
        self.assertTrue((deploy_dir / "projects" / "demo_public_room" / "output" / "model.glb").is_file())
        self.assertFalse((deploy_dir / "projects" / "demo_public_room" / "output" / "model.obj").exists())
        self.assertTrue((deploy_dir / "projects" / "demo_public_room" / "navigation" / "ar_markers.json").is_file())

        sanitized_info = json.loads(
            (deploy_dir / "projects" / "demo_public_room" / "output" / "info.json").read_text(encoding="utf-8")
        )
        self.assertEqual(sanitized_info["video"], "demo_public.mp4")
        self.assertEqual(sanitized_info["options"]["video"], "demo_public.mp4")

        vercel_cfg = json.loads((deploy_dir / "vercel.json").read_text(encoding="utf-8"))
        self.assertNotIn("rewrites", vercel_cfg)
        self.assertIn("headers", vercel_cfg)

        index_html = (deploy_dir / "index.html").read_text(encoding="utf-8")
        self.assertIn("SYMBIONEX", index_html)
        self.assertNotIn("/api/jobs", index_html)
        self.assertNotIn("127.0.0.1", index_html)

    def test_export_bundle_allows_scene_without_navmesh(self):
        splat_only = self.root / "projects" / "ar_no_nav" / "output"
        splat_only.mkdir(parents=True)
        _make_two_room_obj(splat_only / "model.obj")
        deploy_dir = self.root / "deploy_no_nav"
        manifest = static_export.export_static_bundle(
            ["ar_no_nav"],
            deploy_dir,
            projects_root=self.root / "projects",
            root=self.root,
            web_optimize=True,
        )
        self.assertEqual(manifest["scene_count"], 1)
        scene = manifest["scenes"][0]
        self.assertFalse(scene["has_navigation"])
        self.assertTrue(scene["has_mesh"])
        self.assertIsNotNone(scene["glb_optimization"])
        self.assertTrue(scene["glb_optimization"]["quantized"])


if __name__ == "__main__":
    unittest.main()
