"""Unit tests for the core downloader module (no network access required)."""

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from downloader import (
    DependencyError,
    TikTokDownloader,
    build_ydl_opts,
    extract_urls,
    is_valid_tiktok_url,
)


class TestUrlValidation(unittest.TestCase):
    def test_valid_urls(self):
        self.assertTrue(is_valid_tiktok_url("https://www.tiktok.com/@user/video/123456"))
        self.assertTrue(is_valid_tiktok_url("https://vm.tiktok.com/ZM8abcdef/"))
        self.assertTrue(is_valid_tiktok_url("http://vt.tiktok.com/ZS12345/"))
        self.assertTrue(is_valid_tiktok_url("https://m.tiktok.com/v/123.html"))

    def test_invalid_urls(self):
        self.assertFalse(is_valid_tiktok_url(""))
        self.assertFalse(is_valid_tiktok_url("not a url"))
        self.assertFalse(is_valid_tiktok_url("https://example.com/tiktok.com/video/1"))
        self.assertFalse(is_valid_tiktok_url("https://faketiktok.com/@u/video/1"))
        self.assertFalse(is_valid_tiktok_url("ftp://www.tiktok.com/@u/video/1"))

    def test_extract_urls_deduplicates_and_separates_invalid(self):
        raw = """
        # تعليق يتم تجاهله
        https://www.tiktok.com/@a/video/1
        https://vm.tiktok.com/ABC123/
        https://www.tiktok.com/@a/video/1
        https://youtube.com/watch?v=xyz
        نص غير صالح
        """
        valid, invalid = extract_urls(raw)
        self.assertEqual(
            valid,
            ["https://www.tiktok.com/@a/video/1", "https://vm.tiktok.com/ABC123/"],
        )
        self.assertEqual(invalid, ["https://youtube.com/watch?v=xyz", "نص غير صالح"])


class TestYdlOptions(unittest.TestCase):
    def test_video_preset_without_ffmpeg(self):
        opts = build_ydl_opts("/tmp/out", quality="720p", has_ffmpeg=False)
        self.assertIn("height<=720", opts["format"])
        self.assertNotIn("postprocessors", opts)
        self.assertNotIn("merge_output_format", opts)

    def test_video_preset_with_ffmpeg_sets_merge_format(self):
        opts = build_ydl_opts("/tmp/out", quality="best", has_ffmpeg=True)
        self.assertEqual(opts["merge_output_format"], "mp4")

    def test_mp3_requires_ffmpeg(self):
        with self.assertRaises(DependencyError):
            build_ydl_opts("/tmp/out", quality="mp3", has_ffmpeg=False)

    def test_mp3_with_ffmpeg_configures_postprocessor(self):
        opts = build_ydl_opts("/tmp/out", quality="mp3", has_ffmpeg=True)
        self.assertEqual(opts["format"], "bestaudio/best")
        self.assertEqual(opts["postprocessors"][0]["preferredcodec"], "mp3")


class TestBatchDownloader(unittest.TestCase):
    def test_batch_continues_after_single_failure_and_reports_progress(self):
        events = []

        class FakeYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def download(self, urls):
                url = urls[0]
                if "bad" in url:
                    raise RuntimeError("video unavailable")
                hook = self.opts["progress_hooks"][0]
                hook(
                    {
                        "status": "downloading",
                        "downloaded_bytes": 50,
                        "total_bytes": 100,
                        "speed": 1024 * 500,
                        "eta": 2,
                        "filename": "/tmp/sample.mp4",
                    }
                )
                hook({"status": "finished", "filename": "/tmp/sample.mp4"})

        fake_module = types.SimpleNamespace(YoutubeDL=FakeYDL)
        downloader = TikTokDownloader()

        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.dict(sys.modules, {"yt_dlp": fake_module}):
                res = downloader.download_many(
                    [
                        "https://www.tiktok.com/@a/video/1",
                        "https://www.tiktok.com/@a/video/bad",
                        "https://www.tiktok.com/@a/video/2",
                    ],
                    output_dir=Path(tmpdir),
                    quality="best",
                    on_progress=events.append,
                )

        self.assertFalse(res.cancelled)
        self.assertEqual(len(res.succeeded), 2)
        self.assertEqual(len(res.failed), 1)
        self.assertIn("video unavailable", res.failed[0][1])
        self.assertTrue(any(e.status == "downloading" and e.percent == 50.0 for e in events))
        self.assertTrue(any(e.status == "finished" for e in events))

    def test_cancel_stops_batch_download(self):
        downloader = TikTokDownloader()

        class CancellingYDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def download(self, _urls):
                downloader.cancel()
                hook = self.opts["progress_hooks"][0]
                hook({"status": "downloading", "downloaded_bytes": 10, "total_bytes": 100})

        fake_module = types.SimpleNamespace(YoutubeDL=CancellingYDL)
        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.dict(sys.modules, {"yt_dlp": fake_module}):
                res = downloader.download_many(
                    [
                        "https://www.tiktok.com/@a/video/1",
                        "https://www.tiktok.com/@a/video/2",
                    ],
                    output_dir=tmpdir,
                )

        self.assertTrue(res.cancelled)
        self.assertEqual(res.succeeded, [])
        self.assertEqual(res.failed, [])


if __name__ == "__main__":
    unittest.main()
