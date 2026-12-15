"""Main window: meeting list, recording workflow, transcription and minutes."""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import tkinter as tk
import winsound
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable

from ..asr import ASREngine, ModelMissingError, full_text
from ..audio import Recorder, list_input_devices, list_loopback_devices, mix_to_16k, repair_wav
from ..config import APP_NAME, APP_NAME_EN, ASSETS, VERSION, Config, human_duration, human_size, short_time
from ..minutes import analyze, llm_minutes, merge_minutes, to_markdown, transcript_for_llm
from ..models import ModelDownloader
from ..store import STATUS_LABELS, Store
from .detail_view import DetailView
from .record_dialog import RecordDialog
from .settings_dialog import SettingsDialog
from .theme import Theme, logical_screen, px
from .widgets import Chip, PlaceholderEntry, RoundButton, ScrollFrame, separator


log = logging.getLogger(__name__)


class ProgressDialog(tk.Toplevel):
    """Modal-ish progress window with a cancel button."""

    def __init__(self, app, title: str, message: str = "", cancellable: bool = True):
        super().__init__(app.root)
        self.app = app
        t = app.theme
        self.title(title)
        self.configure(bg=t["panel"])
        self.resizable(False, False)
        self.transient(app.root)
        self.cancelled = threading.Event()
        frame = tk.Frame(self, bg=t["panel"], padx=px(24), pady=px(20))
        frame.pack(fill="both", expand=True)
        self.title_label = tk.Label(frame, text=title, bg=t["panel"], fg=t["text"], font=t.font(13, True), anchor="w")
        self.title_label.pack(fill="x")
        self.message_label = tk.Label(frame, text=message, bg=t["panel"], fg=t["muted"], font=t.font(10),
                                      anchor="w", justify="left", wraplength=px(400))
        self.message_label.pack(fill="x", pady=(px(8), px(14)))
        from tkinter import ttk

        self.bar = ttk.Progressbar(frame, orient="horizontal", length=px(420), mode="determinate", maximum=100)
        self.bar.pack(fill="x")
        self.buttons = tk.Frame(frame, bg=t["panel"])
        self.buttons.pack(fill="x", pady=(px(16), 0))
        if cancellable:
            RoundButton(self.buttons, t, "取消", self._cancel, kind="ghost", height=32, font_size=9).pack(side="right")
        self.wait_visibility()
        self._center()
        self.grab_set()

    def _center(self) -> None:
        self.update_idletasks()
        root = self.app.root
        x = root.winfo_rootx() + (root.winfo_width() - self.winfo_width()) // 2
        y = root.winfo_rooty() + (root.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(0, x)}+{max(0, y)}")

    def update_progress(self, value: float, message: str | None = None) -> None:
        self.bar.configure(value=max(0, min(100, value)))
        if message is not None:
            self.message_label.configure(text=message)

    def _cancel(self) -> None:
        self.cancelled.set()
        self.message_label.configure(text="正在停止…")
        for child in self.buttons.winfo_children():
            child.destroy()

    def close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


class MeetingRow(tk.Frame):
    """One row in the meeting list."""

    def __init__(self, master, app, meta: dict, on_click: Callable[[str], None]):
        t = app.theme
        selected = app.selected_id == meta.get("id")
        bg = t["selection"] if selected else t["panel"]
        super().__init__(master, bg=bg)
        self.app = app
        self.meta = meta
        self.bg = bg
        self.on_click = on_click
        accent = tk.Frame(self, bg=t["accent"] if selected else bg, width=px(3))
        accent.pack(side="left", fill="y")
        body = tk.Frame(self, bg=bg, padx=px(12), pady=px(10))
        body.pack(side="left", fill="both", expand=True)

        top = tk.Frame(body, bg=bg)
        top.pack(fill="x")
        tk.Label(top, text=meta.get("title") or "未命名会议", bg=bg, fg=t["text"], font=t.font(10, True),
                 anchor="w").pack(side="left", fill="x", expand=True)
        status = meta.get("status") or "ready"
        tone = {"ready": "ok", "failed": "danger", "recording": "danger", "interrupted": "warn"}.get(status, "muted")
        chip = Chip(top, t, STATUS_LABELS.get(status, status), tone=tone, bg=bg, font_size=8)
        chip.pack(side="right")

        created = str(meta.get("created_at") or "").replace("T", " ")[:16]
        duration = human_duration(meta.get("duration") or 0)
        tk.Label(body, text=f"{created}　·　{duration}", bg=bg, fg=t["muted"], font=t.font(9), anchor="w").pack(
            fill="x", pady=(3, 0))

        summary = (meta.get("summary") or "").strip()
        if summary:
            line = summary[:52] + ("…" if len(summary) > 52 else "")
            tk.Label(body, text=line, bg=bg, fg=t["muted"], font=t.font(9), anchor="w", justify="left",
                     wraplength=px(250)).pack(fill="x", pady=(px(4), 0))

        counts = []
        if meta.get("decision_count"):
            counts.append(f"决议 {meta['decision_count']}")
        if meta.get("requirement_count"):
            counts.append(f"需求 {meta['requirement_count']}")
        if meta.get("action_count"):
            counts.append(f"待办 {meta['action_count']}")
        if counts:
            tk.Label(body, text="　·　".join(counts), bg=bg, fg=t["accent"] if selected else t["muted"],
                     font=t.font(9), anchor="w").pack(fill="x", pady=(4, 0))

        separator(self, t).place(relx=0, rely=1.0, relwidth=1.0, anchor="sw")

        for widget in (self, body, top, accent):
            widget.bind("<Button-1>", self._click)
            widget.bind("<Enter>", self._enter)
            widget.bind("<Leave>", self._leave)

    def _click(self, _event=None) -> None:
        self.on_click(self.meta["id"])

    def _enter(self, _event=None) -> None:
        if self.app.selected_id != self.meta.get("id"):
            self._paint(self.app.theme["hover"])

    def _leave(self, _event=None) -> None:
        if self.app.selected_id != self.meta.get("id"):
            self._paint(self.app.theme["panel"])

    def _paint(self, color: str) -> None:
        for widget in self.winfo_children():
            if isinstance(widget, tk.Frame):
                widget.configure(bg=color)
                for child in widget.winfo_children():
                    if isinstance(child, tk.Frame):
                        child.configure(bg=color)
                        for grand in child.winfo_children():
                            if isinstance(grand, (tk.Label, tk.Frame)) and not isinstance(grand, Chip):
                                grand.configure(bg=color)
                    elif isinstance(child, tk.Label) and not isinstance(child, Chip):
                        child.configure(bg=color)


class MeetingApp:
    def __init__(self, root: tk.Tk, cfg: Config):
        self.root = root
        self.cfg = cfg
        self.theme = Theme(str(cfg.get("theme", "dark")))
        self.theme.resolve_family(root)
        self.store = Store(cfg)
        self.asr = ASREngine(cfg)
        self.downloader = ModelDownloader(cfg)

        self.selected_id: str | None = None
        self.session: RecordingSession | None = None
        self.playing_id: str | None = None
        self._play_timer: str | None = None
        self._toast_timer: str | None = None
        self._search_timer: str | None = None
        self._busy = False

        root.title(f"{APP_NAME} · {APP_NAME_EN}")
        root.configure(bg=self.theme["bg"])
        root.minsize(px(960), px(580))
        screen_w, screen_h = logical_screen(root)
        design_w = min(1180, screen_w - 40)
        design_h = min(680, screen_h - 60)
        width, height = px(design_w), px(design_h)
        x = px(max(0, (screen_w - design_w) // 2))
        y = px(max(0, (screen_h - design_h) // 2))
        root.geometry(f"{width}x{height}+{x}+{y}")
        self._set_icon()
        self.theme.apply_ttk(root)

        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(200, self._startup)

    # ------------------------------------------------------------------ setup
    def _set_icon(self) -> None:
        ico = ASSETS / "app.ico"
        if ico.exists():
            try:
                self.root.iconbitmap(default=str(ico))
            except tk.TclError:
                pass
        self.logo_image = None
        self.logo_big = None
        png = ASSETS / "logo_header.png"
        if not png.exists():
            png = ASSETS / "logo_small.png"
        big = ASSETS / "logo.png"
        try:
            from PIL import Image, ImageTk

            if png.exists():
                source = Image.open(png)
                self.logo_image = ImageTk.PhotoImage(source.resize((px(44), px(44)), Image.LANCZOS))
            if big.exists():
                source = Image.open(big)
                self.logo_big = ImageTk.PhotoImage(source.resize((px(96), px(96)), Image.LANCZOS))
        except Exception:
            try:
                if png.exists():
                    self.logo_image = tk.PhotoImage(file=str(png))
            except tk.TclError:
                self.logo_image = None

    def _build(self) -> None:
        t = self.theme
        header = tk.Frame(self.root, bg=t["panel"], height=px(62))
        header.pack(fill="x")
        header.pack_propagate(False)
        left = tk.Frame(header, bg=t["panel"])
        left.pack(side="left", padx=px(16))
        if self.logo_image is not None:
            tk.Label(left, image=self.logo_image, bg=t["panel"]).pack(side="left", pady=px(4))
        titles = tk.Frame(left, bg=t["panel"])
        titles.pack(side="left", padx=px(10))
        tk.Label(titles, text=APP_NAME, bg=t["panel"], fg=t["text"], font=t.font(15, True)).pack(anchor="w")
        tk.Label(titles, text="录音 · 离线转写 · 会议纪要与需求提取", bg=t["panel"], fg=t["muted"],
                 font=t.font(9)).pack(anchor="w")

        right = tk.Frame(header, bg=t["panel"])
        right.pack(side="right", padx=px(16))
        self.theme_btn = RoundButton(right, t, "◐ 主题", self.toggle_theme, kind="ghost", height=32, font_size=9)
        self.theme_btn.pack(side="right")
        RoundButton(right, t, "⚙ 设置", self.open_settings, kind="ghost", height=32, font_size=9).pack(side="right", padx=px(8))
        self.model_chip = Chip(right, t, "", tone="muted", bg=t["panel"])
        self.model_chip.pack(side="right", padx=px(8))

        separator(self.root, t).pack(fill="x")

        body = tk.Frame(self.root, bg=t["bg"])
        body.pack(fill="both", expand=True)

        self.sidebar = tk.Frame(body, bg=t["panel"], width=px(320))
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        self._build_sidebar()

        # The detail view and the empty state share one right-hand container so the
        # sidebar always stays visible.
        self.content = tk.Frame(body, bg=t["panel"])
        self.content.pack(side="left", fill="both", expand=True)
        self.detail = DetailView(self.content, self)
        self.empty = tk.Frame(self.content, bg=t["panel"])
        self._build_empty_state()
        self.empty.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.detail.pack_forget()

        status = tk.Frame(self.root, bg=t["panel2"], height=px(28))
        status.pack(fill="x")
        status.pack_propagate(False)
        self.status_label = tk.Label(status, text="就绪", bg=t["panel2"], fg=t["muted"], font=t.font(9), anchor="w")
        self.status_label.pack(side="left", padx=px(16))
        self.toast_label = tk.Label(status, text="", bg=t["panel2"], fg=t["accent"], font=t.font(9), anchor="e")
        self.toast_label.pack(side="right", padx=px(16))

    def _build_sidebar(self) -> None:
        t = self.theme
        pad = px(14)
        top = tk.Frame(self.sidebar, bg=t["panel"])
        top.pack(fill="x", padx=pad, pady=(px(14), px(8)))
        self.new_btn = RoundButton(top, t, "＋ 新建会议", self.new_meeting, kind="primary", height=38, font_size=11)
        self.new_btn.pack(fill="x")

        search_wrap = tk.Frame(self.sidebar, bg=t["panel"])
        search_wrap.pack(fill="x", padx=pad, pady=(px(4), px(8)))
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self._debounce_search())
        self.search_entry = PlaceholderEntry(search_wrap, t, "搜索会议、纪要或逐字稿…", self.search_var, font_size=10)
        self.search_entry.pack(fill="x", ipady=px(6))

        tk.Label(self.sidebar, text="会议记录", bg=t["panel"], fg=t["muted"], font=t.font(9), anchor="w").pack(
            fill="x", padx=pad)

        self.list_scroll = ScrollFrame(self.sidebar, t, bg=t["panel"])
        self.list_scroll.pack(fill="both", expand=True, padx=0, pady=(px(4), 0))

        self.sidebar_footer = tk.Label(self.sidebar, text="", bg=t["panel"], fg=t["muted"], font=t.font(9),
                                       anchor="w", justify="left")
        self.sidebar_footer.pack(fill="x", padx=pad, pady=px(10))

    def _build_empty_state(self) -> None:
        t = self.theme
        holder = tk.Frame(self.empty, bg=t["panel"])
        holder.place(relx=0.5, rely=0.42, anchor="center")
        logo = self.logo_big or self.logo_image
        if logo is not None:
            tk.Label(holder, image=logo, bg=t["panel"]).pack(pady=(0, px(12)))
        tk.Label(holder, text="开始记录一场会议", bg=t["panel"], fg=t["text"], font=t.font(16, True)).pack()
        tk.Label(holder, text="录音结束后自动离线转写，并整理出摘要、决议、需求与待办。",
                 bg=t["panel"], fg=t["muted"], font=t.font(10)).pack(pady=(px(8), px(18)))
        RoundButton(holder, t, "＋ 新建会议", self.new_meeting, kind="primary", height=40, font_size=11).pack()

    # --------------------------------------------------------------- startup
    def _startup(self) -> None:
        recovered = self.store.recover()
        if recovered:
            self.toast(f"已恢复 {len(recovered)} 场未完成的会议记录")
        self.refresh_list()
        self.update_model_chip()
        size = str(self.cfg.get("model_size", "small"))
        if not self.downloader.is_ready(size):
            self.status("尚未下载语音模型，点击「新建会议」时会提示下载")
        else:
            self.prefetch_model()

    def prefetch_model(self) -> None:
        size = str(self.cfg.get("model_size", "small"))
        if not self.downloader.is_ready(size) or self.asr.is_loaded:
            return
        def work():
            try:
                self.asr.load(size, log_cb=lambda m: self.root.after(0, lambda: self.status(m)))
                self.root.after(0, self.update_model_chip)
                self.root.after(0, lambda: self.status("模型已就绪，可以开始录音"))
            except Exception as exc:  # noqa: BLE001
                log.warning("prefetch failed: %s", exc)
                self.root.after(0, lambda: self.status("模型加载失败，可在设置中重新下载"))
        threading.Thread(target=work, name="prefetch", daemon=True).start()

    def update_model_chip(self) -> None:
        size = str(self.cfg.get("model_size", "small"))
        ready = self.downloader.is_ready(size)
        loaded = self.asr.is_loaded and self.asr.loaded_size == size
        if not ready:
            self.model_chip.configure(text=f"模型 {size} 未下载", bg=self.theme["warn"], fg="#2A2200")
        elif loaded:
            self.model_chip.configure(text=f"模型 {size} 就绪", bg=self.theme["ok"], fg="#FFFFFF")
        else:
            self.model_chip.configure(text=f"模型 {size} 已下载", bg=self.theme["panel2"], fg=self.theme["muted"])

    # ------------------------------------------------------------------ list
    def refresh_list(self) -> None:
        query = self.search_entry.value() if hasattr(self, "search_entry") else self.search_var.get()
        items = self.store.list(query)
        self.list_scroll.clear()
        body = self.list_scroll.body
        if not items:
            hint = "没有匹配的会议记录" if query else "还没有会议记录\n点击上方「＋ 新建会议」开始"
            tk.Label(body, text=hint, bg=self.theme["panel"], fg=self.theme["muted"], font=self.theme.font(9),
                     justify="left", anchor="w", wraplength=260).pack(fill="x", padx=16, pady=20)
        for meta in items:
            MeetingRow(body, self, meta, self.select_meeting).pack(fill="x")
        stats = self.store.stats()
        self.sidebar_footer.configure(
            text=f"共 {stats['count']} 场会议　·　累计 {human_duration(stats['seconds'])}\n"
                 f"占用 {human_size(stats['bytes'])}　·　数据保存在本地"
        )
        if self.selected_id and not any(m.get("id") == self.selected_id for m in items):
            self.selected_id = None
            self.show_empty()

    def _debounce_search(self) -> None:
        if self._search_timer:
            self.root.after_cancel(self._search_timer)
        self._search_timer = self.root.after(260, self.refresh_list)

    def select_meeting(self, meeting_id: str) -> None:
        self.selected_id = meeting_id
        data = self.store.load(meeting_id)
        if not data.get("meta"):
            return
        self.empty.place_forget()
        self.detail.pack(fill="both", expand=True)
        self.detail.show(data)
        self.refresh_list()

    def show_empty(self) -> None:
        self.detail.pack_forget()
        self.empty.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.selected_id = None

    def reload_selected(self) -> None:
        if self.selected_id:
            self.select_meeting(self.selected_id)

    # -------------------------------------------------------------- recording
    def new_meeting(self) -> None:
        if self._busy:
            self.toast("当前有任务在执行，请稍候")
            return
        RecordDialog(self, self._on_session_ready)

    def _on_session_ready(self, session: "RecordingSession") -> None:
        self.session = session
        self._busy = True
        self.new_btn.set_enabled(False)
        self.status("录音中…")
        self.select_meeting(session.meta["id"])

    def on_session_stopped(self, session: "RecordingSession", result: dict) -> None:
        """Optional hook kept for the record dialog when it stops in the background."""
        self.status("正在保存录音…")

    def finish_recording(self, session: "RecordingSession", audio_path: Path, duration: float, source: str,
                         options: dict) -> None:
        meeting_id = session.meta["id"]
        self.store.update(
            meeting_id,
            status="transcribing",
            duration=round(duration, 1),
            source=source,
            audio=audio_path.name,
            has_system_audio="system" in (session.started_sources or []),
            participants=[p for p in (options.get("participants") or []) if p],
        )
        self.session = None
        self._busy = False
        self.new_btn.set_enabled(True)
        self.select_meeting(meeting_id)
        self.run_transcription(meeting_id, audio_path, options)

    def abort_recording(self, session: "RecordingSession", discard: bool) -> None:
        meeting_id = session.meta["id"]
        self.session = None
        self._busy = False
        self.new_btn.set_enabled(True)
        if discard:
            self.store.delete(meeting_id)
            self.status("已放弃本次录音")
        else:
            self.store.update(meeting_id, status="interrupted", error="录音已中断")
        self.refresh_list()

    # ----------------------------------------------------------- transcription
    def run_transcription(self, meeting_id: str, audio_path: Path, options: dict, regenerate: bool = False) -> None:
        duration = float((self.store.get(meeting_id) or {}).get("duration") or 0)
        dialog = ProgressDialog(self, "正在离线转写", f"模型：{self.cfg.get('model_size')}　音频：{short_time(duration)}")
        cancelled = dialog.cancelled

        def progress(value: float) -> None:
            self.root.after(0, lambda: dialog.update_progress(value * 100, f"转写中 {value * 100:.0f}%"))

        def work() -> None:
            try:
                self.asr.load(
                    str(self.cfg.get("model_size", "small")),
                    log_cb=lambda m: self.root.after(0, lambda: dialog.update_progress(0, m)),
                )
                result = self.asr.transcribe_file(
                    audio_path,
                    language=str(self.cfg.get("language", "zh")),
                    hotwords=options.get("hotwords") or None,
                    progress=progress,
                    cancelled=cancelled,
                    duration_hint=duration,
                )
                if cancelled.is_set():
                    self.root.after(0, lambda: self._after_transcription(meeting_id, result, dialog, options, True))
                    return
                self.store.save_transcript(meeting_id, result)
                minutes = analyze(result["segments"], self.store.get(meeting_id) or {}, options.get("participants") or [])
                self.store.save_minutes(meeting_id, minutes)
                self.store.mark_ready(meeting_id, result.get("duration"))
                self.root.after(0, lambda: self._after_transcription(meeting_id, result, dialog, options, False))
            except ModelMissingError:
                self.root.after(0, lambda: (dialog.close(), self.ensure_model()))
            except Exception as exc:  # noqa: BLE001
                log.exception("transcription failed")
                self.root.after(0, lambda: self._fail(meeting_id, dialog, str(exc)))

        threading.Thread(target=work, name="transcribe", daemon=True).start()

    def _after_transcription(self, meeting_id: str, result: dict, dialog: ProgressDialog, options: dict, aborted: bool) -> None:
        dialog.close()
        if aborted:
            self.store.update(meeting_id, status="interrupted", error="转写被取消")
            self.toast("转写已取消")
        else:
            self.toast(f"转写完成，共 {len(result['segments'])} 段")
            if bool(self.cfg.get("llm_auto")) and bool(self.cfg.get("llm_enabled")):
                self.generate_minutes(meeting_id, use_llm=True, silent=True)
        self._busy = False
        self.select_meeting(meeting_id)

    def _fail(self, meeting_id: str, dialog: ProgressDialog, message: str) -> None:
        dialog.close()
        self.store.update(meeting_id, status="failed", error=message)
        self._busy = False
        self.select_meeting(meeting_id)
        messagebox.showerror("转写失败", message, parent=self.root)

    def retranscribe(self) -> None:
        if not self.selected_id:
            return
        meeting_id = self.selected_id
        audio = self.store.audio_path(meeting_id)
        if not audio.exists():
            messagebox.showwarning("无法转写", "这场会议没有保存音频文件。", parent=self.root)
            return
        meta = self.store.get(meeting_id) or {}
        if not self.ensure_model():
            return
        self._busy = True
        self.run_transcription(meeting_id, audio, {"participants": meta.get("participants") or []}, regenerate=True)

    # ----------------------------------------------------------------- minutes
    def generate_minutes(self, meeting_id: str, use_llm: bool = False, silent: bool = False) -> None:
        data = self.store.load(meeting_id)
        segments = (data.get("transcript") or {}).get("segments") or []
        meta = data.get("meta") or {}
        if not segments:
            if not silent:
                messagebox.showwarning("暂无内容", "这场会议还没有转写内容。", parent=self.root)
            return
        if not use_llm:
            minutes = analyze(segments, meta, meta.get("participants") or [])
            self.store.save_minutes(meeting_id, minutes)
            if not silent:
                self.toast("已重新生成本地纪要")
                self.select_meeting(meeting_id)
            return

        dialog = ProgressDialog(self, "AI 精炼纪要", "正在调用大模型整理需求与待办…")
        cancelled = dialog.cancelled

        def work() -> None:
            try:
                local = analyze(segments, meta, meta.get("participants") or [])
                text = transcript_for_llm(segments)
                refined = llm_minutes(text, meta, self.cfg)
                minutes = merge_minutes(local, refined)
                self.store.save_minutes(meeting_id, minutes)
                self.root.after(0, lambda: self._finish_minutes(meeting_id, dialog, "AI 精炼完成"))
            except Exception as exc:  # noqa: BLE001
                log.exception("llm refinement failed")
                self.root.after(0, lambda: self._fail_minutes(dialog, str(exc)))

        threading.Thread(target=work, name="llm", daemon=True).start()

    def _finish_minutes(self, meeting_id: str, dialog: ProgressDialog, message: str) -> None:
        dialog.close()
        self.toast(message)
        self.select_meeting(meeting_id)

    def _fail_minutes(self, dialog: ProgressDialog, message: str) -> None:
        dialog.close()
        messagebox.showerror("AI 精炼失败", message, parent=self.root)

    def regenerate_minutes(self) -> None:
        if self.selected_id:
            self.generate_minutes(self.selected_id, use_llm=False)

    def refine_with_llm(self) -> None:
        if not self.selected_id:
            return
        if not bool(self.cfg.get("llm_enabled")):
            if not messagebox.askyesno("启用 AI 精炼", "AI 精炼需要配置大模型接口，是否现在设置？", parent=self.root):
                return
            self.open_settings()
            if not bool(self.cfg.get("llm_enabled")):
                return
        self.generate_minutes(self.selected_id, use_llm=True)

    def toggle_action(self, action_id: str, done: bool) -> None:
        if not self.selected_id:
            return
        minutes = self.store.load_minutes(self.selected_id)
        for item in minutes.get("actions") or []:
            if item.get("id") == action_id:
                item["done"] = bool(done)
        self.store.save_minutes(self.selected_id, minutes)
        self.toast("待办状态已更新")

    # ------------------------------------------------------------------ misc
    def toggle_play(self) -> None:
        meeting_id = self.selected_id
        if not meeting_id:
            return
        if self.playing_id == meeting_id:
            self.stop_playback()
            return
        audio = self.store.audio_path(meeting_id)
        if not audio.exists():
            messagebox.showwarning("无法播放", "这场会议没有保存音频文件。", parent=self.root)
            return
        self.stop_playback()
        try:
            winsound.PlaySound(str(audio), winsound.SND_FILENAME | winsound.SND_ASYNC)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("播放失败", str(exc), parent=self.root)
            return
        self.playing_id = meeting_id
        self.detail.set_playing(True)
        duration = float((self.store.get(meeting_id) or {}).get("duration") or 0)
        self._play_timer = self.root.after(int(duration * 1000) + 400, self.stop_playback)
        self.toast("正在播放录音")

    def stop_playback(self) -> None:
        try:
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass
        if self._play_timer:
            try:
                self.root.after_cancel(self._play_timer)
            except tk.TclError:
                pass
            self._play_timer = None
        self.playing_id = None
        try:
            self.detail.set_playing(False)
        except tk.TclError:
            pass

    def is_playing(self, meeting_id: str) -> bool:
        return self.playing_id == meeting_id

    def export_meeting(self, fmt: str) -> None:
        if not self.selected_id:
            return
        meeting_id = self.selected_id
        name = self.store.suggested_name(meeting_id, {"md": "md", "txt": "txt", "html": "html"}[fmt])
        last_dir = str(self.cfg.get("last_dir") or "")
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="导出会议记录",
            initialdir=last_dir or str(self.cfg.data_dir),
            initialfile=name,
            defaultextension=f".{fmt}",
            filetypes=[("Markdown", "*.md"), ("纯文本", "*.txt"), ("HTML", "*.html")],
        )
        if not path:
            return
        try:
            saved = self.store.export(meeting_id, fmt, Path(path))
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("导出失败", str(exc), parent=self.root)
            return
        self.cfg.set("last_dir", str(saved.parent))
        self.cfg.save()
        self.toast(f"已导出到 {saved.name}")
        if messagebox.askyesno("导出完成", f"已导出到：\n{saved}\n\n是否现在打开？", parent=self.root):
            self._open_path(saved)

    def open_meeting_folder(self) -> None:
        if self.selected_id:
            self._open_path(self.store.dir(self.selected_id))

    def _open_path(self, path: Path) -> None:
        try:
            os.startfile(str(path))  # noqa: S606 - Windows shell open
        except Exception:  # noqa: BLE001
            subprocess.Popen(["explorer", str(path)])

    def rename_meeting(self) -> None:
        if not self.selected_id:
            return
        meta = self.store.get(self.selected_id) or {}
        dialog = _TextPrompt(self, "重命名会议", "会议主题", str(meta.get("title") or ""))
        value = dialog.result
        if value:
            self.store.update(self.selected_id, title=value.strip())
            self.select_meeting(self.selected_id)
            self.toast("标题已更新")

    def delete_meeting(self) -> None:
        if not self.selected_id:
            return
        meta = self.store.get(self.selected_id) or {}
        if not messagebox.askyesno(
            "删除会议",
            f"确定删除「{meta.get('title') or '未命名会议'}」吗？\n录音与纪要将被移入 data/trash 文件夹。",
            parent=self.root,
        ):
            return
        self.store.delete(self.selected_id)
        self.show_empty()
        self.refresh_list()
        self.toast("会议已删除")

    # ---------------------------------------------------------------- settings
    def open_settings(self) -> None:
        SettingsDialog(self, self.cfg, self._after_settings)

    def _after_settings(self, changed_theme: bool = False) -> None:
        self.update_model_chip()
        if changed_theme:
            self.theme = Theme(str(self.cfg.get("theme", "dark")))
            self.theme.resolve_family(self.root)
            self.theme.apply_ttk(self.root)
            self._rebuild_ui()
        self.refresh_list()
        self.prefetch_model()

    def _rebuild_ui(self) -> None:
        selected = self.selected_id
        for child in self.root.winfo_children():
            child.destroy()
        self._set_icon()
        self._build()
        self.refresh_list()
        if selected:
            self.select_meeting(selected)
        else:
            self.show_empty()

    def toggle_theme(self) -> None:
        new_theme = "light" if self.theme.is_dark() else "dark"
        self.cfg.set("theme", new_theme)
        self.cfg.save()
        self._after_settings(changed_theme=True)

    # ----------------------------------------------------------------- model
    def ensure_model(self) -> bool:
        size = str(self.cfg.get("model_size", "small"))
        if self.downloader.is_ready(size):
            return True
        from .model_dialog import ModelDialog

        return bool(ModelDialog(self, size).ok)

    # ----------------------------------------------------------------- status
    def status(self, message: str) -> None:
        try:
            self.status_label.configure(text=message)
        except tk.TclError:
            pass

    def toast(self, message: str, timeout: int = 3200) -> None:
        try:
            self.toast_label.configure(text=message)
        except tk.TclError:
            return
        if self._toast_timer:
            try:
                self.root.after_cancel(self._toast_timer)
            except tk.TclError:
                pass
        self._toast_timer = self.root.after(timeout, lambda: self.toast_label.configure(text=""))

    # ------------------------------------------------------------------ close
    def on_close(self) -> None:
        if self.session is not None and self.session.recording:
            if not messagebox.askyesno("正在录音", "会议仍在录音，确定要退出并保存已录制的内容吗？", parent=self.root):
                return
            try:
                self.session.stop_and_keep()
            except Exception:  # noqa: BLE001
                pass
        if self._busy:
            if not messagebox.askyesno("任务进行中", "转写/纪要任务仍在执行，退出会中断任务，确定退出？", parent=self.root):
                return
        self.stop_playback()
        try:
            self.root.destroy()
        except tk.TclError:
            pass


class _TextPrompt(tk.Toplevel):
    """Minimal single-line text prompt (Tk's simpledialog looks out of place)."""

    def __init__(self, app: MeetingApp, title: str, label: str, initial: str = ""):
        super().__init__(app.root)
        t = app.theme
        self.result: str | None = None
        self.title(title)
        self.configure(bg=t["panel"])
        self.transient(app.root)
        self.resizable(False, False)
        frame = tk.Frame(self, bg=t["panel"], padx=px(22), pady=px(18))
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text=label, bg=t["panel"], fg=t["text"], font=t.font(10)).pack(anchor="w")
        self.var = tk.StringVar(value=initial)
        entry = tk.Entry(frame, textvariable=self.var, bg=t["panel2"], fg=t["text"], insertbackground=t["text"],
                         relief="flat", bd=0, font=t.font(11), width=38,
                         highlightthickness=1, highlightbackground=t["border"], highlightcolor=t["accent"])
        entry.pack(fill="x", ipady=px(7), pady=(px(8), px(16)))
        entry.focus_set()
        entry.select_range(0, "end")
        buttons = tk.Frame(frame, bg=t["panel"])
        buttons.pack(fill="x")
        RoundButton(buttons, t, "确定", self._ok, kind="primary", height=32, font_size=10).pack(side="right")
        RoundButton(buttons, t, "取消", self._cancel, kind="ghost", height=32, font_size=10).pack(side="right", padx=px(8))
        entry.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self._cancel())
        self.update_idletasks()
        x = app.root.winfo_rootx() + (app.root.winfo_width() - self.winfo_width()) // 2
        y = app.root.winfo_rooty() + (app.root.winfo_height() - self.winfo_height()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.grab_set()
        self.wait_window(self)

    def _ok(self) -> None:
        self.result = self.var.get()
        self.destroy()

    def _cancel(self) -> None:
        self.result = None
        self.destroy()



