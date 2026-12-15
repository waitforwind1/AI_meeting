"""Model download dialog shown on first run or when the model is missing."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk

from ..config import human_size
from ..models import MODELS, ModelDownloader
from .theme import Theme, logical_screen, px
from .widgets import RoundButton


class ModelDialog(tk.Toplevel):
    def __init__(self, app, size: str = "small"):
        super().__init__(app.root)
        self.app = app
        self.theme: Theme = app.theme
        self.downloader = ModelDownloader(app.cfg)
        self.size = size if size in MODELS else "small"
        self.ok = False
        self._downloading = False
        self._cancel = threading.Event()

        self.title("语音模型")
        self.configure(bg=self.theme["panel"])
        self.resizable(False, False)
        self.transient(app.root)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._build()
        self.update_idletasks()
        root = app.root
        width, height = px(620), px(420)
        self.geometry(
            f"{width}x{height}+{max(0, root.winfo_rootx() + (root.winfo_width() - width) // 2)}"
            f"+{max(0, root.winfo_rooty() + (root.winfo_height() - height) // 2)}"
        )
        self.grab_set()
        self.wait_window(self)

    # ------------------------------------------------------------------ build
    def _build(self) -> None:
        t = self.theme
        frame = tk.Frame(self, bg=t["panel"], padx=px(26), pady=px(22))
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text="下载离线语音模型", bg=t["panel"], fg=t["text"], font=t.font(16, True), anchor="w").pack(fill="x")
        tk.Label(
            frame,
            text="语音识别完全在本机运行，模型只下载一次。下载完成后即可断网使用，录音不会上传到任何服务器。",
            bg=t["panel"], fg=t["muted"], font=t.font(9), justify="left", anchor="w", wraplength=px(560),
        ).pack(fill="x", pady=(px(6), px(16)))

        row = tk.Frame(frame, bg=t["panel"])
        row.pack(fill="x")
        tk.Label(row, text="模型", bg=t["panel"], fg=t["text"], font=t.font(10, True)).pack(side="left")
        self.model_var = tk.StringVar()
        self.combo = ttk.Combobox(row, state="readonly", width=26, font=t.font(10))
        self.combo["values"] = [f"{info['label']}" for info in MODELS.values()]
        keys = list(MODELS)
        self.combo.current(keys.index(self.size))
        self.combo.pack(side="left", padx=px(10))
        self.combo.bind("<<ComboboxSelected>>", lambda e: self._select(keys[self.combo.current()]))

        self.info_label = tk.Label(frame, text="", bg=t["panel"], fg=t["muted"], font=t.font(9),
                                   justify="left", anchor="w", wraplength=560)
        self.info_label.pack(fill="x", pady=(px(12), px(6)))

        self.state_label = tk.Label(frame, text="", bg=t["panel"], fg=t["text"], font=t.font(10), anchor="w")
        self.state_label.pack(fill="x", pady=px(4))
        self.bar = ttk.Progressbar(frame, orient="horizontal", mode="determinate", maximum=100)
        self.bar.pack(fill="x", pady=(px(4), px(6)))
        self.progress_label = tk.Label(frame, text="", bg=t["panel"], fg=t["muted"], font=t.font(9), anchor="w")
        self.progress_label.pack(fill="x")

        buttons = tk.Frame(frame, bg=t["panel"])
        buttons.pack(side="bottom", fill="x", pady=(px(18), 0))
        self.action_btn = RoundButton(buttons, t, "开始下载", self._download, kind="primary", height=38,
                                      font_size=10, width=150)
        self.action_btn.pack(side="right")
        RoundButton(buttons, t, "关闭", self._close, kind="ghost", height=38, font_size=10).pack(side="right", padx=px(10))
        self.use_btn = RoundButton(buttons, t, "使用此模型", self._use, kind="ghost", height=38, font_size=10)
        self.use_btn.pack(side="right", padx=px(10))

        self._select(self.size)

    def _select(self, size: str) -> None:
        if self._downloading:
            self.combo.current(list(MODELS).index(self.size))
            return
        self.size = size
        info = MODELS[size]
        self.info_label.configure(text=f"{info['note']}  下载约 {info['size_mb']} MB。")
        self._refresh_state()

    def _refresh_state(self) -> None:
        ready = self.downloader.is_ready(self.size)
        if ready:
            size = human_size(self.downloader.size_on_disk(self.size))
            self.state_label.configure(text=f"✔ 已下载（{size}），可以直接使用", fg=self.theme["ok"])
            self.action_btn.set_text("重新下载")
            self.action_btn.set_kind("ghost")
            self.use_btn.set_kind("primary")
            self.use_btn.set_enabled(True)
            self.ok = True
        else:
            self.state_label.configure(text="尚未下载", fg=self.theme["warn"])
            self.action_btn.set_text("开始下载")
            self.action_btn.set_kind("primary")
            self.use_btn.set_kind("ghost")
            self.use_btn.set_enabled(False)
            self.ok = False

    # --------------------------------------------------------------- download
    def _download(self) -> None:
        if self._downloading:
            return
        self._downloading = True
        self._cancel.clear()
        self.action_btn.set_enabled(False)
        self.combo.configure(state="disabled")
        self.progress_label.configure(text="正在连接下载服务器…")
        self.bar.configure(value=0)
        size = self.size

        def progress(done: int, total: int, name: str) -> None:
            pct = (done / total * 100) if total else 0
            self.after(0, lambda: (
                self.bar.configure(value=pct),
                self.progress_label.configure(text=f"{pct:.0f}%  {human_size(done)} / {human_size(total)}  {name}"),
            ))

        def work() -> None:
            try:
                self.downloader.download(size, progress=progress, cancelled=self._cancel)
                self.after(0, lambda: self._done(size))
            except Exception as exc:  # noqa: BLE001
                self.after(0, lambda: self._failed(exc))

        threading.Thread(target=work, name="model-download", daemon=True).start()

    def _done(self, size: str) -> None:
        self._downloading = False
        self.combo.configure(state="readonly")
        self.action_btn.set_enabled(True)
        self.progress_label.configure(text="下载完成")
        self.bar.configure(value=100)
        self.app.cfg.set("model_size", size)
        self.app.cfg.save()
        self._refresh_state()
        self.app.update_model_chip()
        self.after(200, self._use)

    def _failed(self, exc: Exception) -> None:
        self._downloading = False
        self.combo.configure(state="readonly")
        self.action_btn.set_enabled(True)
        self.progress_label.configure(text=f"下载失败：{exc}")
        self.state_label.configure(text="下载失败，可重试或换一个模型", fg=self.theme["danger"])

    def _use(self) -> None:
        if not self.downloader.is_ready(self.size):
            return
        self.app.cfg.set("model_size", self.size)
        self.app.cfg.save()
        self.app.update_model_chip()
        self.ok = True
        self._close()

    def _close(self) -> None:
        if self._downloading:
            self._cancel.set()
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()
