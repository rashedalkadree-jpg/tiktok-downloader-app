"""Tkinter desktop GUI for the TikTok Video Downloader."""

from __future__ import annotations

import os
import platform
import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from downloader import (
    BatchResult,
    DependencyError,
    QUALITY_PRESETS,
    ProgressInfo,
    TikTokDownloader,
    extract_urls,
    is_ffmpeg_available,
    is_valid_tiktok_url,
)

# Color palette (clean modern light theme with high contrast)
BG_APP = "#F4F6F9"
BG_CARD = "#FFFFFF"
ACCENT = "#111827"
PRIMARY = "#0F766E"
PRIMARY_HOVER = "#0D5E58"
DANGER = "#B91C1C"
TEXT_MAIN = "#1F2937"
TEXT_MUTED = "#6B7280"
BORDER = "#E5E7EB"


def open_folder(path: Path) -> None:
    """Open the target folder in the OS file manager."""
    path.mkdir(parents=True, exist_ok=True)
    system = platform.system()
    if system == "Windows":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif system == "Darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


class TikTokDownloaderApp:
    """Desktop GUI controller wrapping ``TikTokDownloader``."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("محمّل فيديوهات تيك توك")
        self.root.geometry("760x680")
        self.root.minsize(660, 600)
        self.root.configure(bg=BG_APP)

        self.downloader = TikTokDownloader()
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.worker_thread: threading.Thread | None = None
        self.is_downloading = False

        default_dir = Path.home() / "Downloads" / "TikTok"
        self.output_dir_var = tk.StringVar(value=str(default_dir))
        self.single_url_var = tk.StringVar()
        self.quality_label_var = tk.StringVar(value=QUALITY_PRESETS["best"])
        self.status_var = tk.StringVar(value="جاهز للتحميل")
        self.batch_count_var = tk.StringVar(value="عدد الروابط الصالحة: 0")

        self._label_to_key = {label: key for key, label in QUALITY_PRESETS.items()}

        self._configure_styles()
        self._build_ui()
        self._poll_events()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure("App.TFrame", background=BG_APP)
        style.configure("Card.TFrame", background=BG_CARD)
        style.configure(
            "Title.TLabel",
            background=ACCENT,
            foreground="#FFFFFF",
            font=("Segoe UI", 16, "bold"),
        )
        style.configure(
            "Subtitle.TLabel",
            background=ACCENT,
            foreground="#D1D5DB",
            font=("Segoe UI", 9),
        )
        style.configure(
            "Section.TLabel",
            background=BG_CARD,
            foreground=TEXT_MAIN,
            font=("Segoe UI", 10, "bold"),
        )
        style.configure(
            "Body.TLabel",
            background=BG_CARD,
            foreground=TEXT_MAIN,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Muted.TLabel",
            background=BG_CARD,
            foreground=TEXT_MUTED,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Primary.TButton",
            background=PRIMARY,
            foreground="#FFFFFF",
            font=("Segoe UI", 10, "bold"),
            padding=(16, 8),
            borderwidth=0,
        )
        style.map(
            "Primary.TButton",
            background=[("active", PRIMARY_HOVER), ("disabled", "#9CA3AF")],
            foreground=[("disabled", "#F3F4F6")],
        )
        style.configure(
            "Danger.TButton",
            background=DANGER,
            foreground="#FFFFFF",
            font=("Segoe UI", 10, "bold"),
            padding=(14, 8),
            borderwidth=0,
        )
        style.map(
            "Danger.TButton",
            background=[("active", "#991B1B"), ("disabled", "#D1D5DB")],
            foreground=[("disabled", "#6B7280")],
        )
        style.configure(
            "Secondary.TButton",
            font=("Segoe UI", 9),
            padding=(10, 5),
        )
        style.configure("TNotebook", background=BG_APP, borderwidth=0)
        style.configure("TNotebook.Tab", padding=(14, 7), font=("Segoe UI", 10))
        style.configure(
            "Horizontal.TProgressbar",
            troughcolor="#E5E7EB",
            background=PRIMARY,
            thickness=14,
        )

    def _build_ui(self) -> None:
        # Header banner
        header = tk.Frame(self.root, bg=ACCENT, padx=20, pady=14)
        header.pack(fill="x")
        ttk.Label(header, text="محمّل فيديوهات تيك توك", style="Title.TLabel").pack(
            anchor="e"
        )
        ttk.Label(
            header,
            text="تحميل فيديو واحد أو عدة روابط دفعة واحدة بجودة الفيديو أو كملف صوتي MP3",
            style="Subtitle.TLabel",
        ).pack(anchor="e", pady=(2, 0))

        body = ttk.Frame(self.root, style="App.TFrame", padding=16)
        body.pack(fill="both", expand=True)

        # Input tabs (Single vs Batch)
        self.notebook = ttk.Notebook(body)
        self.notebook.pack(fill="x", pady=(0, 12))

        self.single_tab = tk.Frame(
            self.notebook, bg=BG_CARD, padx=16, pady=14, highlightthickness=1, highlightbackground=BORDER
        )
        self.batch_tab = tk.Frame(
            self.notebook, bg=BG_CARD, padx=16, pady=14, highlightthickness=1, highlightbackground=BORDER
        )
        self.notebook.add(self.single_tab, text="  رابط واحد  ")
        self.notebook.add(self.batch_tab, text="  عدة روابط (متعدد)  ")

        self._build_single_tab()
        self._build_batch_tab()

        # Options card
        opts_card = tk.Frame(
            body, bg=BG_CARD, padx=16, pady=12, highlightthickness=1, highlightbackground=BORDER
        )
        opts_card.pack(fill="x", pady=(0, 12))

        ttk.Label(opts_card, text="إعدادات التحميل", style="Section.TLabel").pack(
            anchor="e", pady=(0, 8)
        )

        # Quality row
        q_row = tk.Frame(opts_card, bg=BG_CARD)
        q_row.pack(fill="x", pady=(0, 8))

        self.quality_combo = ttk.Combobox(
            q_row,
            textvariable=self.quality_label_var,
            values=list(QUALITY_PRESETS.values()),
            state="readonly",
            width=32,
            justify="right",
        )
        self.quality_combo.pack(side="left")
        self.quality_combo.bind("<<ComboboxSelected>>", self._on_quality_change)

        ffmpeg_text = (
            "FFmpeg متاح (يدعم MP3 ودمج الجودة)"
            if is_ffmpeg_available()
            else "ملاحظة: FFmpeg غير مثبت (مطلوب فقط لصيغة MP3)"
        )
        ttk.Label(q_row, text=ffmpeg_text, style="Muted.TLabel").pack(
            side="left", padx=(10, 0)
        )
        ttk.Label(q_row, text="الجودة / الصيغة:", style="Body.TLabel").pack(
            side="right", padx=(8, 0)
        )

        # Output folder row
        d_row = tk.Frame(opts_card, bg=BG_CARD)
        d_row.pack(fill="x")

        ttk.Button(
            d_row,
            text="فتح المجلد",
            style="Secondary.TButton",
            command=self._open_output_dir,
        ).pack(side="left", padx=(0, 6))
        ttk.Button(
            d_row,
            text="تغيير...",
            style="Secondary.TButton",
            command=self._choose_output_dir,
        ).pack(side="left", padx=(0, 8))

        self.dir_entry = ttk.Entry(d_row, textvariable=self.output_dir_var)
        self.dir_entry.pack(side="left", fill="x", expand=True)
        ttk.Label(d_row, text="مجلد الحفظ:", style="Body.TLabel").pack(
            side="right", padx=(8, 0)
        )

        # Action buttons row
        btn_row = tk.Frame(body, bg=BG_APP)
        btn_row.pack(fill="x", pady=(0, 12))

        self.download_btn = ttk.Button(
            btn_row,
            text="بدء التحميل",
            style="Primary.TButton",
            command=self._start_download,
        )
        self.download_btn.pack(side="right")

        self.cancel_btn = ttk.Button(
            btn_row,
            text="إلغاء",
            style="Danger.TButton",
            command=self._cancel_download,
            state="disabled",
        )
        self.cancel_btn.pack(side="right", padx=(0, 8))

        ttk.Button(
            btn_row,
            text="مسح السجل",
            style="Secondary.TButton",
            command=self._clear_log,
        ).pack(side="left")

        # Progress & Log card
        prog_card = tk.Frame(
            body, bg=BG_CARD, padx=16, pady=12, highlightthickness=1, highlightbackground=BORDER
        )
        prog_card.pack(fill="both", expand=True)

        status_row = tk.Frame(prog_card, bg=BG_CARD)
        status_row.pack(fill="x", pady=(0, 6))
        self.percent_var = tk.StringVar(value="0%")
        ttk.Label(status_row, textvariable=self.percent_var, style="Section.TLabel").pack(
            side="left"
        )
        ttk.Label(status_row, textvariable=self.status_var, style="Body.TLabel").pack(
            side="right"
        )

        self.progressbar = ttk.Progressbar(
            prog_card, mode="determinate", maximum=100.0
        )
        self.progressbar.pack(fill="x", pady=(0, 10))

        ttk.Label(prog_card, text="سجل العمليات:", style="Section.TLabel").pack(
            anchor="e", pady=(0, 4)
        )
        self.log_text = scrolledtext.ScrolledText(
            prog_card,
            height=9,
            wrap="word",
            font=("Consolas", 9),
            bg="#F9FAFB",
            fg=TEXT_MAIN,
            relief="solid",
            bd=1,
            state="disabled",
        )
        self.log_text.pack(fill="both", expand=True)

        # Footer disclaimer
        footer = tk.Label(
            body,
            text="تنبيه: يُرجى احترام حقوق الملكية الفكرية وتحميل الفيديوهات العامة التي لديك إذن بحفظها فقط.",
            bg=BG_APP,
            fg=TEXT_MUTED,
            font=("Segoe UI", 8),
        )
        footer.pack(anchor="e", pady=(6, 0))

    def _build_single_tab(self) -> None:
        ttk.Label(
            self.single_tab,
            text="الصق رابط فيديو تيك توك:",
            style="Body.TLabel",
        ).pack(anchor="e", pady=(0, 6))

        row = tk.Frame(self.single_tab, bg=BG_CARD)
        row.pack(fill="x")

        ttk.Button(
            row,
            text="مسح",
            style="Secondary.TButton",
            command=lambda: self.single_url_var.set(""),
        ).pack(side="left", padx=(0, 6))
        ttk.Button(
            row,
            text="لصق",
            style="Secondary.TButton",
            command=self._paste_single_url,
        ).pack(side="left", padx=(0, 8))

        entry = ttk.Entry(row, textvariable=self.single_url_var, font=("Segoe UI", 10))
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _event: self._start_download())

        ttk.Label(
            self.single_tab,
            text="مثال: https://www.tiktok.com/@username/video/1234567890",
            style="Muted.TLabel",
        ).pack(anchor="e", pady=(6, 0))

    def _build_batch_tab(self) -> None:
        top = tk.Frame(self.batch_tab, bg=BG_CARD)
        top.pack(fill="x", pady=(0, 6))

        ttk.Button(
            top,
            text="مسح القائمة",
            style="Secondary.TButton",
            command=self._clear_batch_text,
        ).pack(side="left", padx=(0, 6))
        ttk.Button(
            top,
            text="استيراد من ملف نصي...",
            style="Secondary.TButton",
            command=self._load_urls_from_file,
        ).pack(side="left")

        ttk.Label(
            top,
            text="أدخل رابطاً في كل سطر:",
            style="Body.TLabel",
        ).pack(side="right")

        self.batch_text = scrolledtext.ScrolledText(
            self.batch_tab,
            height=5,
            wrap="none",
            font=("Consolas", 9),
            bg="#F9FAFB",
            fg=TEXT_MAIN,
            relief="solid",
            bd=1,
        )
        self.batch_text.pack(fill="x")
        self.batch_text.bind("<KeyRelease>", lambda _event: self._update_batch_count())

        ttk.Label(
            self.batch_tab,
            textvariable=self.batch_count_var,
            style="Muted.TLabel",
        ).pack(anchor="e", pady=(6, 0))

    def _paste_single_url(self) -> None:
        try:
            text = self.root.clipboard_get().strip()
        except tk.TclError:
            return
        self.single_url_var.set(text)

    def _clear_batch_text(self) -> None:
        self.batch_text.delete("1.0", "end")
        self._update_batch_count()

    def _update_batch_count(self) -> None:
        raw = self.batch_text.get("1.0", "end")
        valid, invalid = extract_urls(raw)
        if invalid:
            self.batch_count_var.set(
                f"عدد الروابط الصالحة: {len(valid)}  |  روابط غير صالحة: {len(invalid)}"
            )
        else:
            self.batch_count_var.set(f"عدد الروابط الصالحة: {len(valid)}")

    def _load_urls_from_file(self) -> None:
        filepath = filedialog.askopenfilename(
            title="اختر ملفاً نصياً يحتوي على الروابط",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not filepath:
            return
        try:
            content = Path(filepath).read_text(encoding="utf-8", errors="ignore")
        except OSError as exc:
            messagebox.showerror("خطأ", f"تعذّر قراءة الملف:\n{exc}")
            return
        existing = self.batch_text.get("1.0", "end").strip()
        combined = f"{existing}\n{content}".strip() if existing else content.strip()
        self.batch_text.delete("1.0", "end")
        self.batch_text.insert("1.0", combined)
        self._update_batch_count()

    def _on_quality_change(self, _event=None) -> None:
        key = self._label_to_key.get(self.quality_label_var.get(), "best")
        if key == "mp3" and not is_ffmpeg_available():
            messagebox.showwarning(
                "تنبيه FFmpeg",
                "تحويل الفيديو إلى MP3 يتطلب تثبيت برنامج FFmpeg على جهازك وإضافته إلى PATH.",
            )

    def _choose_output_dir(self) -> None:
        selected = filedialog.askdirectory(
            title="اختر مجلد الحفظ",
            initialdir=self.output_dir_var.get() or str(Path.home()),
        )
        if selected:
            self.output_dir_var.set(selected)

    def _open_output_dir(self) -> None:
        target = Path(self.output_dir_var.get().strip() or Path.home() / "Downloads" / "TikTok")
        try:
            open_folder(target)
        except OSError as exc:
            messagebox.showerror("خطأ", f"تعذّر فتح المجلد:\n{exc}")

    def _append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _collect_urls(self) -> list[str] | None:
        active_tab = self.notebook.index(self.notebook.select())
        if active_tab == 0:
            url = self.single_url_var.get().strip()
            if not url:
                messagebox.showwarning("تنبيه", "الرجاء إدخال رابط فيديو تيك توك أولاً.")
                return None
            if not is_valid_tiktok_url(url):
                messagebox.showerror(
                    "رابط غير صالح",
                    "الرابط المدخل لا يبدو أنه رابط تيك توك صحيح.",
                )
                return None
            return [url]

        raw = self.batch_text.get("1.0", "end")
        valid, invalid = extract_urls(raw)
        if not valid:
            messagebox.showwarning(
                "تنبيه", "لا توجد روابط تيك توك صالحة في القائمة."
            )
            return None
        if invalid:
            proceed = messagebox.askyesno(
                "روابط غير صالحة",
                f"تم العثور على {len(invalid)} سطر غير صالح وسيتم تجاهله.\n"
                f"هل تريد المتابعة بتحميل {len(valid)} رابط صالح؟",
            )
            if not proceed:
                return None
        return valid

    def _set_busy(self, busy: bool) -> None:
        self.is_downloading = busy
        self.download_btn.configure(state="disabled" if busy else "normal")
        self.cancel_btn.configure(state="normal" if busy else "disabled")

    def _start_download(self) -> None:
        if self.is_downloading:
            return

        urls = self._collect_urls()
        if not urls:
            return

        output_dir = self.output_dir_var.get().strip()
        if not output_dir:
            messagebox.showwarning("تنبيه", "الرجاء تحديد مجلد الحفظ.")
            return

        quality_key = self._label_to_key.get(self.quality_label_var.get(), "best")
        if quality_key == "mp3" and not is_ffmpeg_available():
            messagebox.showerror(
                "FFmpeg مطلوب",
                "تحويل الصوت إلى MP3 يتطلب تثبيت FFmpeg على جهازك.\n"
                "راجع ملف README.md لخطوات التثبيت السريعة.",
            )
            return

        self.progressbar["value"] = 0
        self.percent_var.set("0%")
        self.status_var.set(f"جاري تجهيز {len(urls)} رابط...")
        self._set_busy(True)

        def worker() -> None:
            try:
                result = self.downloader.download_many(
                    urls=urls,
                    output_dir=output_dir,
                    quality=quality_key,
                    on_progress=lambda info: self.events.put(("progress", info)),
                )
                self.events.put(("done", result))
            except DependencyError as exc:
                self.events.put(("fatal", str(exc)))
            except Exception as exc:  # noqa: BLE001
                self.events.put(("fatal", f"حدث خطأ غير متوقع: {exc}"))

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()

    def _cancel_download(self) -> None:
        if self.is_downloading:
            self.downloader.cancel()
            self.status_var.set("جاري الإلغاء...")
            self._append_log("طلب إلغاء التحميل...")

    def _handle_progress(self, info: ProgressInfo) -> None:
        prefix = (
            f"[{info.item_index}/{info.total_items}] " if info.total_items > 1 else ""
        )
        if info.status == "downloading":
            self.progressbar["value"] = info.percent
            self.percent_var.set(f"{info.percent:.0f}%")
            details = [f"{prefix}جاري التحميل..."]
            if info.speed:
                details.append(info.speed)
            if info.eta:
                details.append(f"المتبقي: {info.eta}")
            self.status_var.set(" | ".join(details))
        elif info.status == "processing":
            self.progressbar["value"] = 100
            self.percent_var.set("100%")
            self.status_var.set(f"{prefix}جاري المعالجة والحفظ...")
            if info.message:
                self._append_log(info.message)
        elif info.status == "finished":
            self.progressbar["value"] = 100
            self.percent_var.set("100%")
            if info.message:
                self._append_log(f"✓ {info.message}")
        elif info.status == "error":
            if info.message:
                self._append_log(f"✗ {info.message}")
        elif info.status == "info" and info.message:
            self._append_log(info.message)

    def _handle_done(self, result: BatchResult) -> None:
        self._set_busy(False)
        ok_count = len(result.succeeded)
        fail_count = len(result.failed)

        if result.cancelled:
            self.status_var.set(
                f"تم الإلغاء (نجح: {ok_count} | فشل: {fail_count})"
            )
            return

        self.status_var.set(f"انتهى التحميل (نجح: {ok_count} | فشل: {fail_count})")
        summary = f"تم الانتهاء من التحميل!\n\nنجح: {ok_count}\nفشل: {fail_count}"
        if fail_count:
            messagebox.showwarning("ملخص التحميل", summary)
        else:
            messagebox.showinfo("ملخص التحميل", summary)

    def _poll_events(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "progress" and isinstance(payload, ProgressInfo):
                    self._handle_progress(payload)
                elif kind == "done" and isinstance(payload, BatchResult):
                    self._handle_done(payload)
                elif kind == "fatal":
                    self._set_busy(False)
                    self.status_var.set("تعذّر بدء التحميل")
                    self._append_log(f"✗ {payload}")
                    messagebox.showerror("خطأ", str(payload))
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def _on_close(self) -> None:
        if self.is_downloading:
            confirm = messagebox.askyesno(
                "تأكيد الخروج",
                "هناك عملية تحميل جارية حالياً. هل تريد الإلغاء والخروج؟",
            )
            if not confirm:
                return
            self.downloader.cancel()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    TikTokDownloaderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
