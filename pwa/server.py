"""Zero-dependency local HTTP server for the Arabic TikTok Downloader PWA.

Uses only the Python standard library and reuses ``downloader.py`` so it runs
straight out of the box inside Termux (Android) or any desktop Python 3.10+.
Binds to ``127.0.0.1`` by default for local-only privacy.
"""

from __future__ import annotations

import json
import mimetypes
import os
import sys
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

# Allow importing downloader.py from the parent project directory.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from downloader import (  # noqa: E402
    DependencyError,
    QUALITY_PRESETS,
    ProgressInfo,
    TikTokDownloader,
    extract_urls,
    is_ffmpeg_available,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_BODY_BYTES = 128 * 1024
MEDIA_EXTENSIONS = {".mp4", ".webm", ".mkv", ".mov", ".mp3", ".m4a", ".wav"}

STATIC_ROUTES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/manifest.json": ("manifest.json", "application/manifest+json; charset=utf-8"),
    "/sw.js": ("sw.js", "application/javascript; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}


def detect_default_output_dir() -> Path:
    """Prefer Android shared Download/TikTok directory inside Termux."""
    env_override = os.environ.get("TIKTOK_OUTPUT_DIR")
    if env_override:
        return Path(env_override).expanduser()

    termux_downloads = Path.home() / "storage" / "downloads"
    if termux_downloads.exists():
        return termux_downloads / "TikTok"

    android_shared = Path("/storage/emulated/0/Download")
    if android_shared.exists() and os.access(android_shared, os.W_OK):
        return android_shared / "TikTok"

    return Path.home() / "Downloads" / "TikTok"


class DownloadJobManager:
    """Coordinates a single active background download job with live status."""

    def __init__(self, output_dir: Path) -> None:
        self.output_dir = output_dir
        self._lock = threading.Lock()
        self._downloader = TikTokDownloader()
        self._worker: threading.Thread | None = None
        self._state: dict[str, Any] = self._initial_state()

    @staticmethod
    def _initial_state() -> dict[str, Any]:
        return {
            "running": False,
            "finished": False,
            "cancelled": False,
            "percent": 0.0,
            "speed": "",
            "eta": "",
            "item_index": 0,
            "total_items": 0,
            "succeeded": 0,
            "failed": 0,
            "error": "",
            "logs": [],
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                **self._state,
                "logs": list(self._state["logs"]),
            }

    def _append_log(self, message: str, level: str = "info") -> None:
        if not message:
            return
        self._state["logs"].append({"message": message, "level": level})
        if len(self._state["logs"]) > 60:
            self._state["logs"] = self._state["logs"][-60:]

    def start(self, urls: list[str], quality: str) -> tuple[bool, str]:
        with self._lock:
            if self._state["running"]:
                return False, "يوجد تحميل جاري حالياً، انتظر انتهاءه أو أوقفه أولاً."
            if quality not in QUALITY_PRESETS:
                return False, "الجودة المطلوبة غير مدعومة."
            if quality == "mp3" and not is_ffmpeg_available():
                return False, "تحويل الصوت إلى MP3 يتطلب تثبيت FFmpeg داخل Termux."

            self._state = self._initial_state()
            self._state["running"] = True
            self._state["total_items"] = len(urls)
            self._append_log(f"بدأ تجهيز {len(urls)} رابط…")

        def on_progress(info: ProgressInfo) -> None:
            with self._lock:
                self._state["item_index"] = info.item_index
                self._state["total_items"] = info.total_items
                if info.status == "downloading":
                    self._state["percent"] = round(info.percent, 1)
                    self._state["speed"] = info.speed
                    self._state["eta"] = info.eta
                elif info.status == "processing":
                    self._state["percent"] = 100.0
                    self._append_log(info.message or "جاري المعالجة والحفظ…")
                elif info.status == "finished":
                    self._state["percent"] = 100.0
                    self._append_log(f"✓ {info.message}", level="ok")
                elif info.status == "error":
                    self._append_log(f"✗ {info.message}", level="err")
                elif info.status == "info" and info.message:
                    self._append_log(info.message)

        def worker() -> None:
            print(f"[START] {len(urls)} url(s), quality={quality}, dir={self.output_dir}", flush=True)
            try:
                result = self._downloader.download_many(
                    urls=urls,
                    output_dir=self.output_dir,
                    quality=quality,
                    on_progress=on_progress,
                )
                print(
                    f"[DONE] ok={len(result.succeeded)} fail={len(result.failed)} cancelled={result.cancelled}",
                    flush=True,
                )
                for bad_url, err in result.failed:
                    print(f"[ERROR] {bad_url} -> {err}", flush=True)
                with self._lock:
                    self._state["running"] = False
                    self._state["finished"] = True
                    self._state["cancelled"] = result.cancelled
                    self._state["succeeded"] = len(result.succeeded)
                    self._state["failed"] = len(result.failed)
                    self._state["speed"] = ""
                    self._state["eta"] = ""
                    if not result.cancelled and result.succeeded:
                        self._state["percent"] = 100.0
            except DependencyError as exc:
                print(f"[ERROR] {exc}", flush=True)
                with self._lock:
                    self._state["running"] = False
                    self._state["finished"] = True
                    self._state["error"] = str(exc)
                    self._append_log(f"✗ {exc}", level="err")
            except Exception as exc:  # noqa: BLE001
                msg = f"حدث خطأ غير متوقع: {exc}"
                print(f"[ERROR] {exc}", flush=True)
                with self._lock:
                    self._state["running"] = False
                    self._state["finished"] = True
                    self._state["error"] = msg
                    self._append_log(f"✗ {msg}", level="err")

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()
        return True, ""

    def cancel(self) -> None:
        with self._lock:
            if not self._state["running"]:
                return
            self._append_log("تم إرسال طلب إيقاف التحميل…")
        self._downloader.cancel()

    def list_files(self) -> list[dict[str, Any]]:
        if not self.output_dir.exists():
            return []
        items: list[dict[str, Any]] = []
        for entry in self.output_dir.iterdir():
            if not entry.is_file():
                continue
            if entry.suffix.lower() not in MEDIA_EXTENSIONS:
                continue
            try:
                stat = entry.stat()
            except OSError:
                continue
            items.append(
                {
                    "name": entry.name,
                    "size": stat.st_size,
                    "mtime": stat.st_mtime,
                }
            )
        items.sort(key=lambda item: item["mtime"], reverse=True)
        return items

    def resolve_media_file(self, raw_name: str) -> Path | None:
        decoded = urllib.parse.unquote(raw_name)
        if not decoded or "/" in decoded or "\\" in decoded or decoded in {".", ".."}:
            return None
        base = self.output_dir.resolve()
        candidate = (base / decoded).resolve()
        try:
            candidate.relative_to(base)
        except ValueError:
            return None
        if not candidate.is_file() or candidate.suffix.lower() not in MEDIA_EXTENSIONS:
            return None
        return candidate


def make_handler(manager: DownloadJobManager):
    class PWARequestHandler(BaseHTTPRequestHandler):
        # HTTP/1.0 avoids stale keep-alive sockets when mobile Chrome polls /api/status.
        protocol_version = "HTTP/1.0"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Keep Termux console clean unless debugging.
            if os.environ.get("TIKTOK_DEBUG"):
                super().log_message(format, *args)

        def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            try:
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                return

        def _send_static(self, filename: str, content_type: str) -> None:
            target = (STATIC_DIR / filename).resolve()
            if not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            data = target.read_bytes()
            try:
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Connection", "close")
                if filename == "sw.js":
                    self.send_header("Service-Worker-Allowed", "/")
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                return

        def _read_json_body(self) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None
            if length < 0 or length > MAX_BODY_BYTES:
                return None
            raw = self.rfile.read(length) if length else b"{}"
            try:
                parsed = json.loads(raw.decode("utf-8"))
                return parsed if isinstance(parsed, dict) else None
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None

        def _serve_media(self, path: Path) -> None:
            mime, _ = mimetypes.guess_type(path.name)
            content_type = mime or "application/octet-stream"
            size = path.stat().st_size
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(size))
            self.send_header(
                "Content-Disposition",
                f"inline; filename*=UTF-8''{urllib.parse.quote(path.name)}",
            )
            self.end_headers()
            with path.open("rb") as fh:
                while chunk := fh.read(64 * 1024):
                    try:
                        self.wfile.write(chunk)
                    except BrokenPipeError:
                        break

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlsplit(self.path)
            route = parsed.path

            if route in STATIC_ROUTES:
                fname, ctype = STATIC_ROUTES[route]
                self._send_static(fname, ctype)
                return

            if route == "/api/info":
                self._send_json(
                    {
                        "output_dir": str(manager.output_dir),
                        "has_ffmpeg": is_ffmpeg_available(),
                        "qualities": QUALITY_PRESETS,
                    }
                )
                return

            if route == "/api/status":
                self._send_json(manager.snapshot())
                return

            if route == "/api/files":
                self._send_json({"files": manager.list_files()})
                return

            if route.startswith("/api/file/"):
                raw_name = route[len("/api/file/") :]
                media_path = manager.resolve_media_file(raw_name)
                if media_path is None:
                    self._send_json({"error": "الملف غير موجود."}, status=HTTPStatus.NOT_FOUND)
                    return
                self._serve_media(media_path)
                return

            self._send_json({"error": "المسار غير موجود."}, status=HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlsplit(self.path)
            route = parsed.path

            if route == "/api/cancel":
                manager.cancel()
                self._send_json({"ok": True})
                return

            if route == "/api/download":
                body = self._read_json_body()
                if body is None:
                    self._send_json({"error": "بيانات الطلب غير صالحة."}, status=HTTPStatus.BAD_REQUEST)
                    return
                raw_urls = str(body.get("urls") or "")
                quality = str(body.get("quality") or "best")
                valid_urls, _invalid = extract_urls(raw_urls)
                if not valid_urls:
                    print("[REJECT] invalid url payload", flush=True)
                    self._send_json(
                        {"error": "لم يتم العثور على أي رابط تيك توك صالح."},
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
                ok, err = manager.start(valid_urls, quality)
                if not ok:
                    print(f"[REJECT] {err}", flush=True)
                    self._send_json({"error": err}, status=HTTPStatus.CONFLICT)
                    return
                self._send_json({"ok": True, "count": len(valid_urls), "state": manager.snapshot()})
                return

            self._send_json({"error": "المسار غير موجود."}, status=HTTPStatus.NOT_FOUND)

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlsplit(self.path)
            route = parsed.path

            if route.startswith("/api/file/"):
                raw_name = route[len("/api/file/") :]
                media_path = manager.resolve_media_file(raw_name)
                if media_path is None:
                    self._send_json({"error": "الملف غير موجود."}, status=HTTPStatus.NOT_FOUND)
                    return
                try:
                    media_path.unlink()
                except OSError as exc:
                    self._send_json({"error": f"تعذّر الحذف: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                    return
                self._send_json({"ok": True})
                return

            self._send_json({"error": "المسار غير موجود."}, status=HTTPStatus.NOT_FOUND)

    return PWARequestHandler


def create_server(host: str = "127.0.0.1", port: int = 5000, output_dir: Path | None = None) -> ThreadingHTTPServer:
    target_dir = output_dir or detect_default_output_dir()
    manager = DownloadJobManager(target_dir)
    return ThreadingHTTPServer((host, port), make_handler(manager))


def _try_termux_wake_lock() -> bool:
    """Prevent Android from sleeping Termux while Chrome is in the foreground."""
    import shutil
    import subprocess

    cmd = shutil.which("termux-wake-lock")
    if not cmd:
        return False
    try:
        subprocess.run([cmd], check=False, timeout=3, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def main() -> None:
    host = os.environ.get("TIKTOK_HOST", "127.0.0.1")
    port = int(os.environ.get("TIKTOK_PORT", "5000"))
    target_dir = detect_default_output_dir()
    wake_ok = _try_termux_wake_lock()
    server = create_server(host=host, port=port, output_dir=target_dir)
    url = f"http://{host}:{port}"
    print("=" * 44)
    print("  TikTok Downloader App (Termux PWA)")
    print("=" * 44)
    print(f"Open in Chrome:\n  {url}")
    print(f"\nOutput folder:\n  {target_dir}")
    print(f"Wake lock:\n  {'ON (keeps Termux active)' if wake_ok else 'not available'}")
    print("\nAdd to Home Screen:")
    print("  Chrome menu (3 dots) -> Add to Home screen")
    print("\nPress Ctrl + C (or Notification Exit) to stop.")
    print("-" * 44, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
