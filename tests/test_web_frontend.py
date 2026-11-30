"""Frontend design system, self-hosted font, and DOM contract verification tests."""
from __future__ import annotations

import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import web_app  # noqa: E402


class WebFrontendContractTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.mgr = web_app.JobManager(
            uploads_root=Path(self._tmp.name) / "uploads",
            projects_root=web_app.ROOT / "projects",
            root=web_app.ROOT,
        )
        self.srv = web_app.create_server("127.0.0.1", 0, manager=self.mgr, root_dir=web_app.ROOT)
        self.port = self.srv.server_port
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self._tmp.cleanup()

    def test_redesigned_html_css_fonts_and_contracts_served(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/") as r:
            self.assertEqual(r.status, 200)
            html = r.read().decode("utf-8")

        for required in (
            "SYMBIONEX-R",
            "Reconstruct Reality. Navigate Beyond.",
            "VIDEO &amp; IMAGES",
            "/web/styles.css",
            "/web/assets/symbionex-logo.png",
            'id="dropZone"',
            'id="btnPickVideo"',
            'id="btnPickPhotos"',
            'id="btnClear"',
            'id="optMesh"',
            'id="optSplat"',
            'id="qualityGroup"',
            'id="resourceGroup"',
            'id="optCache"',
            'id="optProgressive"',
            'id="optHeight"',
            'id="optKeep"',
            'id="btnStart"',
            'id="btnStop"',
            'id="telemetryPanel"',
            'id="logBox"',
            'id="viewerFrame"',
            'id="projList"',
            'id="btnRefreshProjects"',
        ):
            self.assertIn(required, html)

        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/web/styles.css") as r:
            self.assertEqual(r.status, 200)
            css = r.read().decode("utf-8")
            self.assertIn("--gold: #D6B574", css)
            self.assertIn("/web/fonts/space-grotesk-latin-700.woff2", css)

        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/web/assets/symbionex-logo.png") as r:
            self.assertEqual(r.status, 200)
            self.assertGreater(len(r.read()), 5000)

        for font in (
            "space-grotesk-latin-500.woff2",
            "space-grotesk-latin-600.woff2",
            "space-grotesk-latin-700.woff2",
            "inter-latin-400.woff2",
            "inter-latin-500.woff2",
            "inter-latin-600.woff2",
            "jetbrains-mono-latin-400.woff2",
            "jetbrains-mono-latin-500.woff2",
        ):
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/web/fonts/{font}") as r:
                self.assertEqual(r.status, 200)
                self.assertGreater(len(r.read()), 5000)


if __name__ == "__main__":
    unittest.main()
