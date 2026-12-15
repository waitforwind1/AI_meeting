"""New-meeting dialog: setup, live recording and live captions."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable

from ..audio import list_input_devices, list_loopback_devices
from ..config import human_duration, short_time
from .session import RecordingSession
from .theme import Theme, px
from .widgets import Chip, LevelMeter, RoundButton, ScrollFrame, separator


class RecordDialog(tk.Toplevel):
    def __init__(self, app, on_ready: Callable[[RecordingSession], None]):
        super().__init__(app.root)
        self.app = app
        self.theme: Theme = app.theme
        self.on_ready = on_ready
        self.session: RecordingSession | None = None
        self.result = None
        self._tick_job: str | None = None
        self._stopping = False
        self._preview_lines = 0

        self.title("新建会议")
        self.configure(bg=self.theme["panel"])
        self.resizable(False, False)
        self.transient(app.root)
        self._build_setup()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.update_idletasks()
        self._center(760, 640)
        self.grab_set()
        self.title_entry.focus_set()

    # ------------------------------------------------------------------ setup
    def _center(self, width: int, height: int) -> None:
        root = self.app.root
        width, height = px(width), px(height)
        x = root.winfo_rootx() + (root.winfo_width() - width) // 2
        y = root.winfo_rooty() + max(0, (root.winfo_height() - height) // 2)
        self.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")

    def _build_setup(self) -> None:
        t = self.theme
        self.setup = tk.Frame(self, bg=t["panel"], padx=px(30), pady=px(24))
        self.setup.pack(fill="both", expand=True)

        tk.Label(self.setup, text="新建会议", bg=t["panel"], fg=t["text"], font=t.font(18, True), anchor="w").pack(fill="x")
        tk.Label(self.setup, text="录音将保存在本地，结束后自动离线转写并生成会议纪要。",
                 bg=t["panel"], fg=t["muted"], font=t.font(10), anchor="w").pack(fill="x", pady=(px(6), px(20)))

        tk.Label(self.setup, text="会议主题", bg=t["panel"], fg=t["text"], font=t.font(10, True), anchor="w").pack(fill="x")
        self.title_var = tk.StringVar(value=self._default_title())
        self.title_entry = tk.Entry(self.setup, textvariable=self.title_var, bg=t["panel2"], fg=t["text"],
                                    insertbackground=t["text"], relief="flat", bd=0, font=t.font(11),
                                    highlightthickness=1, highlightbackground=t["border"], highlightcolor=t["accent"])
        self.title_entry.pack(fill="x", ipady=px(7), pady=(px(6), px(16)))

        tk.Label(self.setup, text="参会人（可选，用逗号分隔，用于纠正人名）", bg=t["panel"], fg=t["text"],
                 font=t.font(10, True), anchor="w").pack(fill="x")
        self.people_var = tk.StringVar()
        tk.Entry(self.setup, textvariable=self.people_var, bg=t["panel2"], fg=t["text"], insertbackground=t["text"],
                 relief="flat", bd=0, font=t.font(10), highlightthickness=1, highlightbackground=t["border"],
                 highlightcolor=t["accent"]).pack(fill="x", ipady=px(7), pady=(px(6), px(16)))

        tk.Label(self.setup, text="音频来源", bg=t["panel"], fg=t["text"], font=t.font(10, True), anchor="w").pack(fill="x")
        self.source_var = tk.StringVar(value=str(self.app.cfg.get("audio_source", "mic")))
        source_row = tk.Frame(self.setup, bg=t["panel"])
        source_row.pack(fill="x", pady=(px(6), px(12)))
        for value, label in (("mic", "麦克风"), ("system", "系统声音"), ("both", "麦克风 + 系统声音")):
            ttk.Radiobutton(source_row, text=label, value=value, variable=self.source_var,
                            command=self._sync_devices).pack(side="left", padx=(0, px(18)))

        devices = tk.Frame(self.setup, bg=t["panel"])
        devices.pack(fill="x", pady=(0, px(10)))
        tk.Label(devices, text="麦克风", bg=t["panel"], fg=t["muted"], font=t.font(9)).grid(row=0, column=0, sticky="w")
        self.mic_box = ttk.Combobox(devices, state="readonly", width=46, font=t.font(9))
        self.mic_box.grid(row=0, column=1, sticky="ew", padx=(px(8), 0), pady=px(3))
        tk.Label(devices, text="扬声器回环", bg=t["panel"], fg=t["muted"], font=t.font(9)).grid(row=1, column=0, sticky="w")
        self.loop_box = ttk.Combobox(devices, state="readonly", width=46, font=t.font(9))
        self.loop_box.grid(row=1, column=1, sticky="ew", padx=(px(8), 0), pady=px(3))
        devices.columnconfigure(1, weight=1)
        self._load_devices()

        self.live_var = tk.BooleanVar(value=bool(self.app.cfg.get("live_preview")))
        ttk.Checkbutton(self.setup, text="录音时显示实时字幕（占用少量 CPU）", variable=self.live_var).pack(
            anchor="w", pady=(px(6), 0))

        tip = tk.Frame(self.setup, bg=t["panel2"])
        tip.pack(fill="x", pady=(px(18), 0))
        tk.Label(tip, text="提示：线上会议请选择「系统声音」或「麦克风 + 系统声音」，"
                           "这样对方的声音也会被记录。", bg=t["panel2"], fg=t["muted"], font=t.font(9),
                 justify="left", anchor="w", wraplength=px(640)).pack(fill="x", padx=px(12), pady=px(10))

        buttons = tk.Frame(self.setup, bg=t["panel"])
        buttons.pack(side="bottom", fill="x", pady=(px(20), 0))
        RoundButton(buttons, t, "开始录音", self._start, kind="primary", height=40, font_size=11, width=160).pack(side="right")
        RoundButton(buttons, t, "取消", self._on_close, kind="ghost", height=40, font_size=10).pack(side="right", padx=px(10))

    def _default_title(self) -> str:
        from datetime import datetime

        now = datetime.now()
        return f"{now.strftime('%m月%d日 %H:%M')} 的会议"

    def _load_devices(self) -> None:
        self.inputs = list_input_devices()
        labels = ["系统默认"] + [f"{d['name']}" for d in self.inputs]
        self.mic_box["values"] = labels
        configured = int(self.app.cfg.get("mic_device", -1))
        index = 0
        for position, device in enumerate(self.inputs, start=1):
            if device["index"] == configured:
                index = position
        self.mic_box.current(index)

        self.loops = list_loopback_devices()
        loop_labels = ["自动（默认扬声器）"] + [d["name"] for d in self.loops]
        self.loop_box["values"] = loop_labels
        configured_loop = str(self.app.cfg.get("loopback_device", ""))
        index = 0
        for position, device in enumerate(self.loops, start=1):
            if device["name"] == configured_loop:
                index = position
        self.loop_box.current(index)
        self._sync_devices()

    def _sync_devices(self) -> None:
        source = self.source_var.get()
        self.mic_box.configure(state="readonly" if source in ("mic", "both") else "disabled")
        self.loop_box.configure(state="readonly" if source in ("system", "both") else "disabled")

    # ------------------------------------------------------------------ start
    def _start(self) -> None:
        if self._stopping:
            return
        title = self.title_var.get().strip()
        source = self.source_var.get()
        if not title:
            messagebox.showwarning("缺少主题", "请填写会议主题。", parent=self)
            return
        if source in ("system", "both") and not self.loops:
            messagebox.showwarning(
                "没有系统声音设备",
                "没有找到可用的扬声器回环设备，请改用「麦克风」，或检查 Windows 音频输出。",
                parent=self,
            )
            return
        if not self.app.ensure_model():
            return

        mic_index = -1
        if self.mic_box.current() > 0:
            mic_index = self.inputs[self.mic_box.current() - 1]["index"]
        loop_name = ""
        if self.loop_box.current() > 0:
            loop_name = self.loops[self.loop_box.current() - 1]["name"]
        people = [p.strip() for p in self.people_var.get().replace("，", ",").split(",") if p.strip()]

        meta = self.app.store.new(title, source=source, model=str(self.app.cfg.get("model_size", "small")))
        options = {
            "source": source,
            "participants": people,
            "hotwords": "、".join(people),
            "mic_device": mic_index,
            "loopback_device": loop_name,
            "live": bool(self.live_var.get()),
        }
        self.app.cfg.set("audio_source", source)
        self.app.cfg.set("mic_device", mic_index)
        self.app.cfg.set("loopback_device", loop_name)
        self.app.cfg.set("live_preview", bool(self.live_var.get()))
        self.app.cfg.save()

        self.session = RecordingSession(
            self.app, meta, options,
            on_status=self._status,
            on_preview=self._add_preview,
            on_error=lambda msg: self._status(msg),
        )
        # Build the recording UI first: RecordingSession pushes status updates
        # as soon as it starts, and those need the labels to exist.
        self._switch_to_recording(meta)
        try:
            self.session.start()
        except Exception as exc:  # noqa: BLE001
            session = self.session
            self.session = None
            try:
                session.close()
                session.stop()
            except Exception:  # noqa: BLE001
                pass
            self.app.store.delete(meta["id"])
            try:
                self.grab_release()
            except tk.TclError:
                pass
            self.destroy()
            messagebox.showerror("无法开始录音", str(exc), parent=self.app.root)
            return
        self.on_ready(self.session)
        self._tick()

    def _switch_to_recording(self, meta: dict) -> None:
        t = self.theme
        self.setup.destroy()
        self.title_var_rec = tk.StringVar(value=meta["title"])
        self.configure(bg=t["panel"])
        self.recording_frame = tk.Frame(self, bg=t["panel"], padx=px(28), pady=px(20))
        self.recording_frame.pack(fill="both", expand=True)

        head = tk.Frame(self.recording_frame, bg=t["panel"])
        head.pack(fill="x")
        self.dot = tk.Label(head, text="●", bg=t["panel"], fg=t["danger"], font=t.font(14, True))
        self.dot.pack(side="left")
        tk.Label(head, text="录音中", bg=t["panel"], fg=t["text"], font=t.font(12, True)).pack(side="left", padx=(px(6), px(10)))
        self.source_chip = Chip(head, t, {"mic": "麦克风", "system": "系统声音", "both": "麦克风+系统声音"}.get(
            meta.get("source", "mic"), "麦克风"), tone="muted", bg=t["panel"])
        self.source_chip.pack(side="left")
        self.live_chip = Chip(head, t, "实时字幕", tone="accent", bg=t["panel"])
        if self.session and bool(self.session.options.get("live")):
            self.live_chip.pack(side="left", padx=px(6))

        self.timer_label = tk.Label(self.recording_frame, text="00:00", bg=t["panel"], fg=t["text"],
                                    font=(self.theme.family, 40, "bold"))
        self.timer_label.pack(pady=(px(18), px(6)))
        self.level_meter = LevelMeter(self.recording_frame, t, height=16)
        self.level_meter.pack(fill="x", pady=(0, px(10)))
        self.status_label = tk.Label(self.recording_frame, text="正在加载语音模型…", bg=t["panel"], fg=t["muted"],
                                     font=t.font(9), anchor="w")
        self.status_label.pack(fill="x")

        tk.Label(self.recording_frame, text="实时字幕", bg=t["panel"], fg=t["muted"], font=t.font(9), anchor="w").pack(
            fill="x", pady=(px(14), px(4)))
        self.preview = tk.Text(self.recording_frame, bg=t["transcript_bg"], fg=t["text"], relief="flat", bd=0,
                               highlightthickness=0, wrap="word", font=t.font(10), padx=px(12), pady=px(10),
                               height=11, spacing3=px(4), cursor="arrow")
        self.preview.pack(fill="both", expand=True)
        self.preview.tag_configure("stamp", font=t.font(9, mono=True), foreground=t["muted"])
        self.preview.tag_configure("speaker", font=t.font(10, True), foreground=t["accent"])
        self.preview.configure(state="disabled")

        buttons = tk.Frame(self.recording_frame, bg=t["panel"])
        buttons.pack(fill="x", pady=(px(16), 0))
        self.pause_btn = RoundButton(buttons, t, "⏸ 暂停", self._toggle_pause, kind="ghost", height=40, font_size=10)
        self.pause_btn.pack(side="left")
        RoundButton(buttons, t, "放弃", self._discard, kind="ghost", height=40, font_size=10).pack(side="left", padx=px(10))
        self.stop_btn = RoundButton(buttons, t, "结束并生成纪要", self._stop, kind="primary", height=40,
                                    font_size=11, width=190)
        self.stop_btn.pack(side="right")

    # -------------------------------------------------------------------- tick
    def _tick(self) -> None:
        if not self.session:
            return
        elapsed = self.session.elapsed()
        text = human_duration(elapsed)
        if self.session.paused:
            text += "  已暂停"
            self.dot.configure(fg=self.theme["warn"])
        try:
            self.timer_label.configure(text=text)
            self.level_meter.set_value(self.session.level())
            self.title(f"录音中 · {human_duration(elapsed)}")
        except tk.TclError:
            return
        self._tick_job = self.after(150, self._tick)

    def _status(self, message: str) -> None:
        label = getattr(self, "status_label", None)
        if label is None:
            return
        try:
            label.configure(text=message)
        except tk.TclError:
            pass

    def _add_preview(self, segments: list[dict]) -> None:
        widget = getattr(self, "preview", None)
        if widget is None:
            return
        try:
            widget.configure(state="normal")
        except tk.TclError:
            return
        t = self.theme
        for seg in segments:
            speaker = seg.get("speaker") or ""
            widget.insert("end", f"[{short_time(seg['start'])}] ", "stamp")
            if speaker:
                widget.insert("end", f"{speaker}：", "speaker")
            widget.insert("end", seg.get("text", "") + "\n")
            self._preview_lines += 1
        # keep the buffer bounded for long meetings
        if self._preview_lines > 400:
            widget.delete("1.0", "60.0")
            self._preview_lines -= 60
        widget.configure(state="disabled")
        widget.see("end")

    # ------------------------------------------------------------------ pause
    def _toggle_pause(self) -> None:
        if not self.session:
            return
        if self.session.paused:
            self.session.resume()
            self.pause_btn.set_text("⏸ 暂停")
            self.status("录音中…")
        else:
            self.session.pause()
            self.pause_btn.set_text("▶ 继续")
            self.status("已暂停，麦克风与系统声音都不会被记录")

    # ------------------------------------------------------------------- stop
    def _stop(self) -> None:
        if not self.session or self._stopping:
            return
        self._stopping = True
        self.stop_btn.set_enabled(False)
        self.pause_btn.set_enabled(False)
        self._status("正在保存录音…")
        session = self.session

        def work() -> None:
            try:
                audio_path, duration = session.stop()
                self.after(0, lambda: self._finish(session, audio_path, duration))
            except Exception as exc:  # noqa: BLE001
                self.after(0, lambda: self._stop_failed(exc))

        threading.Thread(target=work, name="stop-recording", daemon=True).start()

    def _finish(self, session: RecordingSession, audio_path, duration: float) -> None:
        options = dict(session.options)
        source = "both" if len(session.started_sources) > 1 else (session.started_sources[0] if session.started_sources else "mic")
        try:
            self.grab_release()
        except tk.TclError:
            pass
        if self._tick_job:
            try:
                self.after_cancel(self._tick_job)
            except tk.TclError:
                pass
        self.destroy()
        self.app.finish_recording(session, audio_path, duration, source, options)

    def _stop_failed(self, exc: Exception) -> None:
        self._stopping = False
        self.stop_btn.set_enabled(True)
        self.pause_btn.set_enabled(True)
        self._status(f"保存失败：{exc}")
        messagebox.showerror("保存录音失败", str(exc), parent=self)

    def _discard(self) -> None:
        if not self.session:
            return
        if not messagebox.askyesno("放弃录音", "确定放弃本次录音吗？已录制的音频会被删除。", parent=self):
            return
        self._close_session(discard=True)

    def _on_close(self) -> None:
        if not self.session:
            self.destroy()
            return
        answer = messagebox.askyesnocancel(
            "结束录音",
            "是否结束录音并生成会议纪要？\n\n选择「否」将放弃本次录音。",
            parent=self,
        )
        if answer is None:
            return
        if answer:
            self._stop()
        else:
            self._close_session(discard=True)

    def _close_session(self, discard: bool) -> None:
        session = self.session
        self.session = None
        try:
            session.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
        self.app.abort_recording(session, discard=discard)


