"""Integration tests for the PWA HTTP server (no real network downloads)."""

import json
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

PWA_DIR = Path(__file__).resolve().parent
if str(PWA_DIR) not in sys.path:
    sys.path.insert(0, str(PWA_DIR))

from server import create_server  # noqa: E402


class TestPWAServer(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.output_dir = Path(self.tmpdir.name)
        self.server = create_server(host="127.0.0.1", port=0, output_dir=self.output_dir)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmpdir.cleanup()

    def _req(self, path: str, method: str = "GET", body: dict | None = None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(self.base_url + path, data=data, method=method, headers=headers)
        return urllib.request.urlopen(req, timeout=5)

    def test_serves_static_pwa_shell(self):
        for route, expected_type in [
            ("/", "text/html"),
            ("/styles.css", "text/css"),
            ("/app.js", "application/javascript"),
            ("/manifest.json", "application/manifest+json"),
            ("/sw.js", "application/javascript"),
            ("/icon.svg", "image/svg+xml"),
        ]:
            with self._req(route) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn(expected_type, resp.headers.get("Content-Type", ""))

    def test_info_and_validation(self):
        with self._req("/api/info") as resp:
            info = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(info["output_dir"], str(self.output_dir))
        self.assertIn("mp3", info["qualities"])

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/download", method="POST", body={"urls": "https://example.com/bad", "quality": "best"})
        self.assertEqual(ctx.exception.code, 400)

    def test_download_list_and_delete_file_with_traversal_protection(self):
        class FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def download(self, _urls):
                out_file = self.opts["outtmpl"].replace("%(uploader|tiktok)s_%(id)s.%(ext)s", "clip_123.mp4")
                Path(out_file).write_bytes(b"fake-video-bytes")
                hook = self.opts["progress_hooks"][0]
                hook({"status": "downloading", "downloaded_bytes": 100, "total_bytes": 100, "filename": out_file})
                hook({"status": "finished", "filename": out_file})

        fake_module = types.SimpleNamespace(YoutubeDL=FakeYDL)
        with mock.patch.dict(sys.modules, {"yt_dlp": fake_module}):
            with self._req(
                "/api/download",
                method="POST",
                body={"urls": "https://vt.tiktok.com/TEST123/", "quality": "best"},
            ) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["count"], 1)

            deadline = time.time() + 3
            state = {}
            while time.time() < deadline:
                with self._req("/api/status") as resp:
                    state = json.loads(resp.read().decode("utf-8"))
                if not state["running"]:
                    break
                time.sleep(0.05)

        self.assertTrue(state["finished"])
        self.assertEqual(state["succeeded"], 1)
        self.assertEqual(state["failed"], 0)

        with self._req("/api/files") as resp:
            files = json.loads(resp.read().decode("utf-8"))["files"]
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0]["name"], "clip_123.mp4")

        with self._req("/api/file/clip_123.mp4") as resp:
            self.assertEqual(resp.read(), b"fake-video-bytes")

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._req("/api/file/..%2Fsecret.txt")
        self.assertEqual(ctx.exception.code, 404)

        with self._req("/api/file/clip_123.mp4", method="DELETE") as resp:
            self.assertEqual(resp.status, 200)

        with self._req("/api/files") as resp:
            self.assertEqual(json.loads(resp.read().decode("utf-8"))["files"], [])


if __name__ == "__main__":
    unittest.main()
