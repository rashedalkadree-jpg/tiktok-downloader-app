"""Core download logic for the TikTok Desktop Downloader.

Uses yt-dlp as the download engine for public videos without bypassing
access controls or DRM. Separated from the GUI so it can be tested and
reused independently (e.g. from a CLI or another UI).
"""

from __future__ import annotations

import os
import re
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, List, Optional
from urllib.parse import urlparse

ALLOWED_TIKTOK_HOSTS = {
    "tiktok.com",
    "www.tiktok.com",
    "m.tiktok.com",
    "vm.tiktok.com",
    "vt.tiktok.com",
    "t.tiktok.com",
}

QUALITY_PRESETS = {
    "best": "أفضل جودة متاحة (MP4)",
    "1080p": "جودة عالية حتى 1080p (MP4)",
    "720p": "جودة متوسطة حتى 720p (MP4)",
    "480p": "جودة منخفضة حتى 480p (MP4)",
    "mp3": "صوت فقط (MP3)",
}

URL_PATTERN = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


class DownloadCancelledError(Exception):
    """Raised when the user cancels an active download."""


class DependencyError(RuntimeError):
    """Raised when a required external dependency (yt-dlp / ffmpeg) is missing."""


@dataclass
class ProgressInfo:
    """Normalized progress update sent to the UI layer."""

    status: str  # "downloading" | "processing" | "finished" | "error" | "info"
    percent: float = 0.0
    speed: str = ""
    eta: str = ""
    filename: str = ""
    message: str = ""
    item_index: int = 0
    total_items: int = 0


@dataclass
class BatchResult:
    """Summary of a single or batch download run."""

    succeeded: List[str] = field(default_factory=list)
    failed: List[tuple[str, str]] = field(default_factory=list)
    cancelled: bool = False


def is_valid_tiktok_url(url: str) -> bool:
    """Return True if ``url`` is an http(s) link pointing to a TikTok host."""
    if not url:
        return False
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    return host in ALLOWED_TIKTOK_HOSTS or host.endswith(".tiktok.com")


def extract_urls(raw_text: str) -> tuple[List[str], List[str]]:
    """Extract, validate, and deduplicate TikTok URLs from freeform text.

    Returns ``(valid_urls, invalid_entries)`` preserving input order.
    """
    valid: List[str] = []
    invalid: List[str] = []
    seen: set[str] = set()

    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        matches = URL_PATTERN.findall(stripped)
        if not matches:
            invalid.append(stripped)
            continue

        for candidate in matches:
            cleaned = candidate.rstrip(".,;:!?)]}")
            if is_valid_tiktok_url(cleaned):
                if cleaned not in seen:
                    seen.add(cleaned)
                    valid.append(cleaned)
            else:
                invalid.append(cleaned)

    return valid, invalid


def is_ffmpeg_available() -> bool:
    """Check whether ``ffmpeg`` is available on the system PATH."""
    return shutil.which("ffmpeg") is not None


def format_selector_for_quality(quality: str) -> str:
    """Return the yt-dlp format selector string for a given preset key."""
    if quality == "mp3":
        return "bestaudio/best"
    if quality == "1080p":
        return "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best[height<=1080]/best"
    if quality == "720p":
        return "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]/best[height<=720]/best"
    if quality == "480p":
        return "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best[height<=480][ext=mp4]/best[height<=480]/best"
    return "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"


def build_ydl_opts(
    output_dir: Path | str,
    quality: str = "best",
    progress_hook: Optional[Callable[[dict], None]] = None,
    has_ffmpeg: Optional[bool] = None,
    logger: Optional[object] = None,
) -> dict:
    """Build yt-dlp options dictionary for the selected quality preset."""
    if quality not in QUALITY_PRESETS:
        raise ValueError(f"Unsupported quality preset: {quality}")

    ffmpeg_ok = is_ffmpeg_available() if has_ffmpeg is None else has_ffmpeg
    out_path = Path(output_dir)

    opts: dict = {
        "format": format_selector_for_quality(quality),
        "outtmpl": str(out_path / "%(uploader|tiktok)s_%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 3,
        "fragment_retries": 3,
        "windowsfilenames": True,
        "restrictfilenames": False,
        "ignoreerrors": False,
    }

    if logger is not None:
        opts["logger"] = logger

    if quality == "mp3":
        if not ffmpeg_ok:
            raise DependencyError(
                "تحويل الصوت إلى صيغة MP3 يتطلب تثبيت برنامج FFmpeg على جهازك."
            )
        opts["postprocessors"] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ]
    elif ffmpeg_ok:
        opts["merge_output_format"] = "mp4"

    if progress_hook is not None:
        opts["progress_hooks"] = [progress_hook]

    return opts


def _format_speed(speed_bps: Optional[float]) -> str:
    if not speed_bps or speed_bps <= 0:
        return ""
    if speed_bps >= 1024 * 1024:
        return f"{speed_bps / (1024 * 1024):.1f} MB/s"
    if speed_bps >= 1024:
        return f"{speed_bps / 1024:.0f} KB/s"
    return f"{speed_bps:.0f} B/s"


def _format_eta(eta_seconds: Optional[float]) -> str:
    if eta_seconds is None or eta_seconds < 0:
        return ""
    total = int(eta_seconds)
    mins, secs = divmod(total, 60)
    if mins > 0:
        return f"{mins:02d}:{secs:02d}"
    return f"{secs}ث"


def _import_yt_dlp():
    try:
        import yt_dlp  # type: ignore

        return yt_dlp
    except ImportError as exc:
        raise DependencyError(
            "مكتبة yt-dlp غير مثبتة. قم بتشغيل: pip install -r requirements.txt"
        ) from exc


class TikTokDownloader:
    """Thread-safe wrapper around yt-dlp for single and batch downloads."""

    def __init__(self) -> None:
        self._cancel_event = threading.Event()

    def reset(self) -> None:
        self._cancel_event.clear()

    def cancel(self) -> None:
        self._cancel_event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def download_many(
        self,
        urls: Iterable[str],
        output_dir: Path | str,
        quality: str = "best",
        on_progress: Optional[Callable[[ProgressInfo], None]] = None,
    ) -> BatchResult:
        """Download a sequence of validated TikTok URLs to ``output_dir``."""
        url_list = [u.strip() for u in urls if u.strip()]
        result = BatchResult()
        if not url_list:
            return result

        self.reset()
        yt_dlp = _import_yt_dlp()

        target_dir = Path(output_dir).expanduser()
        target_dir.mkdir(parents=True, exist_ok=True)

        # Validate options early (e.g., fail immediately if MP3 needs FFmpeg).
        build_ydl_opts(target_dir, quality=quality)

        total = len(url_list)

        def emit(info: ProgressInfo) -> None:
            if on_progress is not None:
                on_progress(info)

        for idx, url in enumerate(url_list, start=1):
            if self.is_cancelled:
                result.cancelled = True
                emit(
                    ProgressInfo(
                        status="info",
                        message="تم إلغاء عملية التحميل بواسطة المستخدم.",
                        item_index=idx,
                        total_items=total,
                    )
                )
                break

            emit(
                ProgressInfo(
                    status="info",
                    percent=0.0,
                    message=f"جاري بدء تحميل الرابط ({idx}/{total}): {url}",
                    item_index=idx,
                    total_items=total,
                )
            )

            def make_hook(current_idx: int):
                def _hook(d: dict) -> None:
                    if self.is_cancelled:
                        raise DownloadCancelledError("Cancelled by user")
                    status = d.get("status")
                    filename = os.path.basename(d.get("filename") or "")
                    if status == "downloading":
                        downloaded = d.get("downloaded_bytes") or 0
                        total_bytes = (
                            d.get("total_bytes")
                            or d.get("total_bytes_estimate")
                            or 0
                        )
                        pct = (downloaded / total_bytes * 100.0) if total_bytes else 0.0
                        emit(
                            ProgressInfo(
                                status="downloading",
                                percent=min(max(pct, 0.0), 100.0),
                                speed=_format_speed(d.get("speed")),
                                eta=_format_eta(d.get("eta")),
                                filename=filename,
                                item_index=current_idx,
                                total_items=total,
                            )
                        )
                    elif status == "finished":
                        emit(
                            ProgressInfo(
                                status="processing",
                                percent=100.0,
                                filename=filename,
                                message=f"جاري المعالجة والحفظ: {filename}",
                                item_index=current_idx,
                                total_items=total,
                            )
                        )

                return _hook

            class _ProgressLogger:
                def __init__(self, current_idx: int) -> None:
                    self._idx = current_idx
                    self._seen: set[str] = set()

                def _emit_once(self, key: str, msg: str) -> None:
                    if key in self._seen:
                        return
                    self._seen.add(key)
                    emit(
                        ProgressInfo(
                            status="info",
                            message=msg,
                            item_index=self._idx,
                            total_items=total,
                        )
                    )

                def debug(self, msg: str) -> None:
                    low = msg.lower()
                    if "extracting url" in low:
                        self._emit_once("extract", "جاري فتح الرابط وفحصه…")
                    elif "downloading webpage" in low:
                        self._emit_once("webpage", "جاري قراءة صفحة الفيديو…")
                    elif "solving js challenge" in low:
                        self._emit_once("js", "جاري تجهيز رابط الفيديو (قد يستغرق لحظات)…")
                    elif "downloading" in low and "format(s)" in low:
                        self._emit_once("format", "تم العثور على الفيديو، بدء التنزيل…")

                def warning(self, _msg: str) -> None:
                    pass

                def error(self, _msg: str) -> None:
                    pass

            opts = build_ydl_opts(
                target_dir,
                quality=quality,
                progress_hook=make_hook(idx),
                logger=_ProgressLogger(idx),
            )

            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ydl.download([url])
                result.succeeded.append(url)
                emit(
                    ProgressInfo(
                        status="finished",
                        percent=100.0,
                        message=f"اكتمل تحميل الرابط ({idx}/{total}) بنجاح.",
                        item_index=idx,
                        total_items=total,
                    )
                )
            except DownloadCancelledError:
                result.cancelled = True
                emit(
                    ProgressInfo(
                        status="info",
                        message="تم إيقاف التحميل.",
                        item_index=idx,
                        total_items=total,
                    )
                )
                break
            except Exception as exc:  # noqa: BLE001 - report yt-dlp errors cleanly to UI
                error_msg = str(exc).strip() or exc.__class__.__name__
                result.failed.append((url, error_msg))
                emit(
                    ProgressInfo(
                        status="error",
                        message=f"فشل تحميل ({idx}/{total}): {error_msg}",
                        item_index=idx,
                        total_items=total,
                    )
                )

        return result
