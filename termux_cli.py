"""Interactive Arabic CLI for running the TikTok Downloader in Termux (Android).

Reuses ``downloader.py`` so validation, batch deduplication, quality presets,
and FFmpeg checks remain consistent with the desktop app.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from downloader import (
    DependencyError,
    QUALITY_PRESETS,
    ProgressInfo,
    TikTokDownloader,
    extract_urls,
    is_ffmpeg_available,
    is_valid_tiktok_url,
)

PRESET_ORDER = ["best", "1080p", "720p", "480p", "mp3"]


def default_output_dir() -> Path:
    """Prefer Android shared Downloads folder when accessible inside Termux."""
    android_shared = Path("/storage/emulated/0/Download")
    if android_shared.exists() and os.access(android_shared, os.W_OK):
        return android_shared / "TikTok"
    return Path.home() / "storage" / "downloads" / "TikTok" if (Path.home() / "storage" / "downloads").exists() else Path.home() / "downloads" / "TikTok"


def print_banner(quality_key: str, output_dir: Path) -> None:
    ffmpeg_state = "متاح" if is_ffmpeg_available() else "غير مثبت (مطلوب لـ MP3 فقط)"
    print("\n" + "=" * 42)
    print("  محمّل فيديوهات تيك توك - نسخة Termux")
    print("=" * 42)
    print(f"الجودة الحالية : {QUALITY_PRESETS[quality_key]}")
    print(f"مجلد الحفظ     : {output_dir}")
    print(f"حالة FFmpeg    : {ffmpeg_state}")
    print("-" * 42)
    print("1) تحميل فيديو واحد")
    print("2) تحميل عدة روابط دفعة واحدة")
    print("3) تغيير الجودة أو اختيار صوت MP3")
    print("4) تغيير مجلد الحفظ")
    print("0) خروج")
    print("-" * 42)


def _format_progress_line(info: ProgressInfo) -> str:
    prefix = f"[{info.item_index}/{info.total_items}] " if info.total_items > 1 else ""
    parts = [f"{prefix}{info.percent:5.1f}%"]
    if info.speed:
        parts.append(info.speed)
    if info.eta:
        parts.append(f"المتبقي: {info.eta}")
    return " | ".join(parts)


def make_cli_progress_callback():
    last_was_inline = False

    def _on_progress(info: ProgressInfo) -> None:
        nonlocal last_was_inline
        if info.status == "downloading":
            sys.stdout.write("\r" + _format_progress_line(info) + "   ")
            sys.stdout.flush()
            last_was_inline = True
        else:
            if last_was_inline:
                print()
                last_was_inline = False
            if info.status == "finished" and info.message:
                print(f"✓ {info.message}")
            elif info.status == "error" and info.message:
                print(f"✗ {info.message}")
            elif info.message:
                print(info.message)

    return _on_progress


def run_download(downloader: TikTokDownloader, urls: list[str], output_dir: Path, quality_key: str) -> None:
    if not urls:
        print("لا توجد روابط صالحة للتحميل.")
        return

    if quality_key == "mp3" and not is_ffmpeg_available():
        print("✗ تحويل الصوت إلى MP3 يحتاج تثبيت FFmpeg أولاً: pkg install ffmpeg")
        return

    try:
        result = downloader.download_many(
            urls=urls,
            output_dir=output_dir,
            quality=quality_key,
            on_progress=make_cli_progress_callback(),
        )
    except KeyboardInterrupt:
        downloader.cancel()
        print("\nتم إيقاف التحميل بواسطة المستخدم.")
        return
    except DependencyError as exc:
        print(f"✗ {exc}")
        return

    print("\n--- ملخص التحميل ---")
    print(f"نجح: {len(result.succeeded)} | فشل: {len(result.failed)}")
    if result.failed:
        for bad_url, err in result.failed:
            print(f"  ✗ {bad_url}\n    السبب: {err}")
    if result.succeeded:
        print(f"تم الحفظ في: {output_dir}")


def prompt_single_url() -> list[str]:
    url = input("الصق رابط فيديو تيك توك (أو اتركه فارغاً للإلغاء): ").strip()
    if not url:
        return []
    if not is_valid_tiktok_url(url):
        print("✗ الرابط المدخل ليس رابط تيك توك صالح.")
        return []
    return [url]


def prompt_batch_urls() -> list[str]:
    print("الصق الروابط (رابط في كل سطر)، ثم اضغط Enter على سطر فارغ للبدء:")
    lines: list[str] = []
    while True:
        try:
            line = input()
        except EOFError:
            break
        if not line.strip():
            break
        lines.append(line)

    valid, invalid = extract_urls("\n".join(lines))
    if invalid:
        print(f"تنبيه: تم تجاهل {len(invalid)} سطر غير صالح.")
    print(f"عدد الروابط الصالحة الجاهزة: {len(valid)}")
    return valid


def choose_quality(current: str) -> str:
    print("\nاختر الجودة / الصيغة:")
    for idx, key in enumerate(PRESET_ORDER, start=1):
        mark = " (الحالية)" if key == current else ""
        print(f"{idx}) {QUALITY_PRESETS[key]}{mark}")
    choice = input("رقم الخيار: ").strip()
    if choice.isdigit():
        num = int(choice)
        if 1 <= num <= len(PRESET_ORDER):
            selected = PRESET_ORDER[num - 1]
            if selected == "mp3" and not is_ffmpeg_available():
                print("تنبيه: FFmpeg غير مثبت حالياً؛ ثبّته عبر: pkg install ffmpeg")
            return selected
    print("خيار غير صالح، تم الإبقاء على الجودة الحالية.")
    return current


def choose_output_dir(current: Path) -> Path:
    raw = input(f"أدخل مسار مجلد الحفظ (الحالي: {current}): ").strip()
    if not raw:
        return current
    return Path(raw).expanduser()


def main() -> None:
    downloader = TikTokDownloader()
    quality_key = "best"
    output_dir = default_output_dir()

    while True:
        print_banner(quality_key, output_dir)
        try:
            choice = input("اختر رقماً من القائمة: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nإلى اللقاء!")
            break

        if choice == "1":
            run_download(downloader, prompt_single_url(), output_dir, quality_key)
        elif choice == "2":
            run_download(downloader, prompt_batch_urls(), output_dir, quality_key)
        elif choice == "3":
            quality_key = choose_quality(quality_key)
        elif choice == "4":
            output_dir = choose_output_dir(output_dir)
        elif choice == "0":
            print("إلى اللقاء!")
            break
        else:
            print("خيار غير معروف، حاول مرة أخرى.")


if __name__ == "__main__":
    main()
