"""Settings dialog: model, recognition, audio, AI refinement and storage."""

from __future__ import annotations

import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from ..audio import list_input_devices, list_loopback_devices
from ..config import human_size
from ..models import MODELS, ModelDownloader
from ..minutes import ping_llm
from .theme import Theme, logical_screen, px
from .widgets import Card, RoundButton, ScrollFrame, separator

LANGUAGES = {"中文（推荐）": "zh", "自动检测": "auto"}
SOURCES = {"麦克风": "mic", "系统声音": "system", "麦克风 + 系统声音": "both"}
THEMES = {"深色": "dark", "浅色": "light"}


class SettingsDialog(tk.Toplevel):
    def __init__(self, app, cfg, on_saved: Callable[..., None]):
        super().__init__(app.root)
        self.app = app
        self.cfg = cfg
        self.on_saved = on_saved
        self.theme: Theme = app.theme
        self.downloader = ModelDownloader(cfg)
        self.changed_theme = False
        self._downloading = False
        self._cancel = threading.Event()

        self.title("设置")
        self.configure(bg=self.theme["bg"])
        self.transient(app.root)
        self.protocol("WM_DELETE_WINDOW", self._cancel_close)
        self._build()
        self.update_idletasks()
        root = app.root
        screen_w, screen_h = logical_screen(root)
        width, height = px(min(760, screen_w - 80)), px(min(720, screen_h - 80))
        self.geometry(
            f"{width}x{height}+{max(0, root.winfo_rootx() + (root.winfo_width() - width) // 2)}"
            f"+{max(0, root.winfo_rooty() + (root.winfo_height() - height) // 2)}"
        )
        self.minsize(680, 560)
        self.grab_set()

    # ------------------------------------------------------------------ build
    def _build(self) -> None:
        t = self.theme
        header = tk.Frame(self, bg=t["panel"], padx=px(24), pady=px(14))
        header.pack(fill="x")
        tk.Label(header, text="设置", bg=t["panel"], fg=t["text"], font=t.font(16, True)).pack(side="left")
        tk.Label(header, text="所有配置保存在本地 data/settings.json", bg=t["panel"], fg=t["muted"],
                 font=t.font(9)).pack(side="left", padx=12)

        bottom = tk.Frame(self, bg=t["panel"], padx=px(24), pady=px(12))
        bottom.pack(side="bottom", fill="x")
        separator(bottom, t).pack(fill="x", pady=(0, px(12)))
        RoundButton(bottom, t, "保存", self._save, kind="primary", height=36, font_size=10, width=110).pack(side="right")
        RoundButton(bottom, t, "取消", self._cancel_close, kind="ghost", height=36, font_size=10).pack(side="right", padx=10)

        self.scroll = ScrollFrame(self, t, bg=t["bg"])
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body
        pad = dict(fill="x", padx=px(22), pady=(0, px(14)))

        self._model_section(body).pack(**pad)
        self._recognition_section(body).pack(**pad)
        self._audio_section(body).pack(**pad)
        self._llm_section(body).pack(**pad)
        self._storage_section(body).pack(**pad)

    def _section(self, parent, title: str, subtitle: str = "") -> tk.Frame:
        t = self.theme
        card = Card(parent, t, padding=16)
        head = tk.Frame(card.body, bg=t["card"])
        head.pack(fill="x", pady=(0, px(8)))
        bar = tk.Frame(head, bg=t["accent"], width=3, height=16)
        bar.pack(side="left", padx=(0, px(8)))
        tk.Label(head, text=title, bg=t["card"], fg=t["text"], font=t.font(12, True)).pack(side="left")
        if subtitle:
            tk.Label(head, text=subtitle, bg=t["card"], fg=t["muted"], font=t.font(9)).pack(side="left", padx=10)
        return card

    def _label(self, parent, text: str, width: int = 0) -> tk.Label:
        return tk.Label(parent, text=text, bg=self.theme["card"], fg=self.theme["text"], font=self.theme.font(10),
                        anchor="w", width=width)

    # --------------------------------------------------------------- sections
    def _model_section(self, parent) -> Card:
        t = self.theme
        card = self._section(parent, "语音识别模型", "离线运行，首次使用需下载")
        row = tk.Frame(card.body, bg=t["card"])
        row.pack(fill="x", pady=px(2))
        self._label(row, "当前模型", 10).pack(side="left")
        self.model_var = tk.StringVar()
        self.model_combo = ttk.Combobox(row, state="readonly", width=28, font=t.font(9))
        keys = list(MODELS)
        self.model_combo["values"] = [MODELS[k]["label"] for k in keys]
        index = keys.index(str(self.cfg.get("model_size", "small"))) if str(self.cfg.get("model_size", "small")) in keys else 2
        self.model_combo.current(index)
        self.model_combo.pack(side="left", padx=px(8))
        self.model_combo.bind("<<ComboboxSelected>>", lambda e: self._update_model_state())
        self.model_state = tk.Label(row, text="", bg=t["card"], fg=t["muted"], font=t.font(9))
        self.model_state.pack(side="left", padx=px(10))

        row2 = tk.Frame(card.body, bg=t["card"])
        row2.pack(fill="x", pady=(px(10), 0))
        self.download_btn = RoundButton(row2, t, "下载模型", self._download_model, kind="primary", height=30, font_size=9)
        self.download_btn.pack(side="left")
        RoundButton(row2, t, "删除模型", self._delete_model, kind="ghost", height=30, font_size=9).pack(side="left", padx=px(8))
        RoundButton(row2, t, "打开模型目录", self._open_models, kind="ghost", height=30, font_size=9).pack(side="left")
        self.model_note = tk.Label(card.body, text="", bg=t["card"], fg=t["muted"], font=t.font(9), anchor="w",
                                   justify="left", wraplength=px(620))
        self.model_note.pack(fill="x", pady=(px(8), 0))
        self.model_bar = ttk.Progressbar(card.body, orient="horizontal", mode="determinate", maximum=100)
        self._update_model_state()
        return card

    def _recognition_section(self, parent) -> Card:
        t = self.theme
        card = self._section(parent, "识别设置")
        row = tk.Frame(card.body, bg=t["card"])
        row.pack(fill="x", pady=px(2))
        self._label(row, "识别语言", 10).pack(side="left")
        self.lang_var = tk.StringVar(value={v: k for k, v in LANGUAGES.items()}.get(
            str(self.cfg.get("language", "zh")), "中文（推荐）"))
        ttk.Combobox(row, textvariable=self.lang_var, values=list(LANGUAGES), state="readonly", width=16,
                     font=t.font(9)).pack(side="left", padx=8)

        row2 = tk.Frame(card.body, bg=t["card"])
        row2.pack(fill="x", pady=(px(10), 0))
        self._label(row2, "提示词", 10).pack(side="left", anchor="n", pady=4)
        self.prompt_var = tk.StringVar(value=str(self.cfg.get("initial_prompt", "")))
        tk.Entry(row2, textvariable=self.prompt_var, bg=t["panel2"], fg=t["text"], insertbackground=t["text"],
                 relief="flat", bd=0, font=t.font(9), highlightthickness=1, highlightbackground=t["border"],
                 highlightcolor=t["accent"]).pack(side="left", fill="x", expand=True, padx=px(8), ipady=px(5))
        tk.Label(card.body, text="提示词会引导模型输出简体中文和标点，可留空。", bg=t["card"], fg=t["muted"],
                 font=t.font(9), anchor="w").pack(fill="x", pady=(4, 0))

        row4 = tk.Frame(card.body, bg=t["card"])
        row4.pack(fill="x", pady=(10, 0))
        self._label(row4, "术语纠错", 10).pack(side="left", anchor="n", pady=4)
        self.glossary_var = tk.StringVar(value=str(self.cfg.get("glossary", "")))
        tk.Entry(row4, textvariable=self.glossary_var, bg=t["panel2"], fg=t["text"], insertbackground=t["text"],
                 relief="flat", bd=0, font=t.font(9), highlightthickness=1, highlightbackground=t["border"],
                 highlightcolor=t["accent"]).pack(side="left", fill="x", expand=True, padx=px(8), ipady=px(5))
        tk.Label(card.body, text="格式：错词=正确词，用逗号分隔（例如 代办=待办,介面=界面）。", bg=t["card"],
                 fg=t["muted"], font=t.font(9), anchor="w").pack(fill="x", pady=(4, 0))

        row3 = tk.Frame(card.body, bg=t["card"])
        row3.pack(fill="x", pady=(px(12), 0))
        self._label(row3, "解码强度", 10).pack(side="left")
        self.beam_var = tk.StringVar(value=str(int(self.cfg.get("beam_size", 5))))
        ttk.Combobox(row3, textvariable=self.beam_var, values=[str(i) for i in range(1, 9)], state="readonly",
                     width=4, font=t.font(9)).pack(side="left", padx=8)
        tk.Label(row3, text="数值越大越准确、越慢（推荐 3–5）", bg=t["card"], fg=t["muted"], font=t.font(9)).pack(
            side="left", padx=6)

        self.vad_var = tk.BooleanVar(value=bool(self.cfg.get("vad", True)))
        ttk.Checkbutton(card.body, text="静音检测（跳过长时间静音，减少幻觉）", variable=self.vad_var).pack(
            anchor="w", pady=(10, 0))
        return card

    def _audio_section(self, parent) -> Card:
        t = self.theme
        card = self._section(parent, "音频输入")
        row = tk.Frame(card.body, bg=t["card"])
        row.pack(fill="x", pady=px(2))
        self._label(row, "默认来源", 10).pack(side="left")
        self.source_var = tk.StringVar(value={v: k for k, v in SOURCES.items()}.get(
            str(self.cfg.get("audio_source", "mic")), "麦克风"))
        ttk.Combobox(row, textvariable=self.source_var, values=list(SOURCES), state="readonly", width=18,
                     font=t.font(9)).pack(side="left", padx=8)

        row2 = tk.Frame(card.body, bg=t["card"])
        row2.pack(fill="x", pady=(px(10), 0))
        self._label(row2, "麦克风设备", 10).pack(side="left")
        self.inputs = list_input_devices()
        self.mic_var = tk.StringVar()
        self.mic_combo = ttk.Combobox(row2, textvariable=self.mic_var, state="readonly", width=40, font=t.font(9))
        self.mic_combo["values"] = ["系统默认"] + [d["name"] for d in self.inputs]
        configured = int(self.cfg.get("mic_device", -1))
        position = 0
        for i, device in enumerate(self.inputs, start=1):
            if device["index"] == configured:
                position = i
        self.mic_combo.current(position)
        self.mic_combo.pack(side="left", padx=8, fill="x", expand=True)

        row3 = tk.Frame(card.body, bg=t["card"])
        row3.pack(fill="x", pady=(8, 0))
        self._label(row3, "回环设备", 10).pack(side="left")
        self.loops = list_loopback_devices()
        self.loop_var = tk.StringVar()
        self.loop_combo = ttk.Combobox(row3, textvariable=self.loop_var, state="readonly", width=40, font=t.font(9))
        self.loop_combo["values"] = ["自动（默认扬声器）"] + [d["name"] for d in self.loops]
        configured_loop = str(self.cfg.get("loopback_device", ""))
        position = 0
        for i, device in enumerate(self.loops, start=1):
            if device["name"] == configured_loop:
                position = i
        self.loop_combo.current(position)
        self.loop_combo.pack(side="left", padx=8, fill="x", expand=True)

        self.live_var = tk.BooleanVar(value=bool(self.cfg.get("live_preview", True)))
        ttk.Checkbutton(card.body, text="录音时显示实时字幕", variable=self.live_var).pack(anchor="w", pady=(10, 0))
        self.keep_var = tk.BooleanVar(value=bool(self.cfg.get("keep_sources", False)))
        ttk.Checkbutton(card.body, text="保留原始音轨（麦克风与系统声音分开保存，占用更多空间）",
                        variable=self.keep_var).pack(anchor="w", pady=(4, 0))
        return card

    def _llm_section(self, parent) -> Card:
        t = self.theme
        card = self._section(parent, "AI 精炼（可选）", "接入任意 OpenAI 兼容接口，可显著提升纪要质量")
        self.llm_enabled = tk.BooleanVar(value=bool(self.cfg.get("llm_enabled", False)))
        ttk.Checkbutton(card.body, text="启用 AI 精炼", variable=self.llm_enabled).pack(anchor="w")

        grid = tk.Frame(card.body, bg=t["card"])
        grid.pack(fill="x", pady=(px(8), 0))
        grid.columnconfigure(1, weight=1)
        self._label(grid, "接口地址", 10).grid(row=0, column=0, sticky="w", pady=3)
        self.base_var = tk.StringVar(value=str(self.cfg.get("llm_base_url", "")))
        tk.Entry(grid, textvariable=self.base_var, bg=t["panel2"], fg=t["text"], insertbackground=t["text"],
                 relief="flat", bd=0, font=t.font(9), highlightthickness=1, highlightbackground=t["border"],
                 highlightcolor=t["accent"]).grid(row=0, column=1, sticky="ew", padx=px(8), ipady=px(4), pady=px(3))

        self._label(grid, "API Key", 10).grid(row=1, column=0, sticky="w", pady=3)
        self.key_var = tk.StringVar(value=str(self.cfg.get("llm_api_key", "")))
        tk.Entry(grid, textvariable=self.key_var, show="•", bg=t["panel2"], fg=t["text"], insertbackground=t["text"],
                 relief="flat", bd=0, font=t.font(9), highlightthickness=1, highlightbackground=t["border"],
                 highlightcolor=t["accent"]).grid(row=1, column=1, sticky="ew", padx=px(8), ipady=px(4), pady=px(3))

        self._label(grid, "模型名", 10).grid(row=2, column=0, sticky="w", pady=3)
        self.llm_model_var = tk.StringVar(value=str(self.cfg.get("llm_model", "")))
        tk.Entry(grid, textvariable=self.llm_model_var, bg=t["panel2"], fg=t["text"], insertbackground=t["text"],
                 relief="flat", bd=0, font=t.font(9), highlightthickness=1, highlightbackground=t["border"],
                 highlightcolor=t["accent"]).grid(row=2, column=1, sticky="ew", padx=px(8), ipady=px(4), pady=px(3))

        row = tk.Frame(card.body, bg=t["card"])
        row.pack(fill="x", pady=(px(10), 0))
        RoundButton(row, t, "测试连接", self._test_llm, kind="ghost", height=28, font_size=9).pack(side="left")
        self.llm_status = tk.Label(row, text="", bg=t["card"], fg=t["muted"], font=t.font(9))
        self.llm_status.pack(side="left", padx=10)
        self.llm_auto = tk.BooleanVar(value=bool(self.cfg.get("llm_auto", False)))
        ttk.Checkbutton(card.body, text="转写完成后自动调用 AI 精炼", variable=self.llm_auto).pack(anchor="w", pady=(8, 0))
        tk.Label(card.body, text="支持 DeepSeek、通义千问、Kimi、Ollama 等 OpenAI 兼容接口；不填则完全离线，仅用本地规则。",
                 bg=t["card"], fg=t["muted"], font=t.font(9), anchor="w", justify="left", wraplength=px(620)).pack(
            fill="x", pady=(6, 0))
        return card

    def _storage_section(self, parent) -> Card:
        t = self.theme
        card = self._section(parent, "存储与外观")
        row = tk.Frame(card.body, bg=t["card"])
        row.pack(fill="x", pady=px(2))
        self._label(row, "数据目录", 10).pack(side="left")
        self.data_var = tk.StringVar(value=str(self.cfg.get("data_dir") or self.cfg.data_dir))
        tk.Entry(row, textvariable=self.data_var, bg=t["panel2"], fg=t["text"], insertbackground=t["text"],
                 relief="flat", bd=0, font=t.font(9), highlightthickness=1, highlightbackground=t["border"],
                 highlightcolor=t["accent"]).pack(side="left", fill="x", expand=True, padx=px(8), ipady=px(4))
        RoundButton(row, t, "选择", self._pick_dir, kind="ghost", height=28, font_size=9).pack(side="left")

        row2 = tk.Frame(card.body, bg=t["card"])
        row2.pack(fill="x", pady=(8, 0))
        RoundButton(row2, t, "打开数据目录", self._open_data, kind="ghost", height=28, font_size=9).pack(side="left")
        stats = self.app.store.stats()
        tk.Label(row2, text=f"当前 {stats['count']} 场会议，占用 {human_size(stats['bytes'])}", bg=t["card"],
                 fg=t["muted"], font=t.font(9)).pack(side="left", padx=10)

        row3 = tk.Frame(card.body, bg=t["card"])
        row3.pack(fill="x", pady=(px(10), 0))
        self._label(row3, "界面主题", 10).pack(side="left")
        self.theme_var = tk.StringVar(value={v: k for k, v in THEMES.items()}.get(str(self.cfg.get("theme", "dark")), "深色"))
        ttk.Combobox(row3, textvariable=self.theme_var, values=list(THEMES), state="readonly", width=10,
                     font=t.font(9)).pack(side="left", padx=8)
        return card

    # ---------------------------------------------------------------- actions
    def _update_model_state(self) -> None:
        keys = list(MODELS)
        size = keys[self.model_combo.current()]
        info = MODELS[size]
        ready = self.downloader.is_ready(size)
        if ready:
            self.model_state.configure(text=f"✔ 已就绪（{human_size(self.downloader.size_on_disk(size))}）",
                                       fg=self.theme["ok"])
            self.download_btn.set_text("重新下载")
        else:
            self.model_state.configure(text="未下载", fg=self.theme["warn"])
            self.download_btn.set_text("下载模型")
        self.model_note.configure(text=f"{info['note']} 约 {info['size_mb']} MB。")

    def _download_model(self) -> None:
        if self._downloading:
            return
        keys = list(MODELS)
        size = keys[self.model_combo.current()]
        if self.downloader.is_ready(size):
            if not messagebox.askyesno("重新下载", "模型已存在，确定重新下载吗？", parent=self):
                return
        self._downloading = True
        self._cancel.clear()
        self.download_btn.set_enabled(False)
        self.model_bar.pack(fill="x", pady=(8, 0))
        self.model_bar.configure(value=0)

        def progress(done: int, total: int, name: str) -> None:
            pct = (done / total * 100) if total else 0
            self.after(0, lambda: (
                self.model_bar.configure(value=pct),
                self.model_note.configure(text=f"下载中 {pct:.0f}%  {human_size(done)} / {human_size(total)}  {name}"),
            ))

        def work() -> None:
            try:
                self.downloader.download(size, progress=progress, cancelled=self._cancel)
                self.after(0, lambda: self._model_downloaded(size))
            except Exception as exc:  # noqa: BLE001
                self.after(0, lambda: self._model_failed(exc))

        threading.Thread(target=work, name="settings-download", daemon=True).start()

    def _model_downloaded(self, size: str) -> None:
        self._downloading = False
        self.download_btn.set_enabled(True)
        self.model_bar.pack_forget()
        self.cfg.set("model_size", size)
        self.cfg.save()
        self.app.update_model_chip()
        self._update_model_state()

    def _model_failed(self, exc: Exception) -> None:
        self._downloading = False
        self.download_btn.set_enabled(True)
        self.model_bar.pack_forget()
        self.model_note.configure(text=f"下载失败：{exc}", fg=self.theme["danger"])

    def _delete_model(self) -> None:
        keys = list(MODELS)
        size = keys[self.model_combo.current()]
        if not self.downloader.is_ready(size):
            return
        if not messagebox.askyesno("删除模型", f"确定删除 {size} 模型文件吗？下次使用需要重新下载。", parent=self):
            return
        self.downloader.remove(size)
        self._update_model_state()
        self.app.update_model_chip()

    def _open_models(self) -> None:
        try:
            os.startfile(str(self.downloader.model_dir(list(MODELS)[self.model_combo.current()]).parent))
        except Exception:  # noqa: BLE001
            pass

    def _open_data(self) -> None:
        try:
            os.startfile(str(Path(self.data_var.get())))
        except Exception:  # noqa: BLE001
            pass

    def _pick_dir(self) -> None:
        path = filedialog.askdirectory(parent=self, initialdir=self.data_var.get())
        if path:
            self.data_var.set(path)

    def _test_llm(self) -> None:
        self.llm_status.configure(text="测试中…", fg=self.theme["muted"])

        def work() -> None:
            try:
                reply = ping_llm(self.base_var.get().strip(), self.key_var.get().strip(),
                                 self.llm_model_var.get().strip())
                self.after(0, lambda: self.llm_status.configure(text=f"连接成功：{reply}", fg=self.theme["ok"]))
            except Exception as exc:  # noqa: BLE001
                self.after(0, lambda: self.llm_status.configure(text=f"失败：{exc}", fg=self.theme["danger"]))

        threading.Thread(target=work, name="llm-test", daemon=True).start()

    # ------------------------------------------------------------------- save
    def _save(self) -> None:
        keys = list(MODELS)
        size = keys[self.model_combo.current()]
        old_theme = str(self.cfg.get("theme", "dark"))
        self.cfg.set("model_size", size)
        self.cfg.set("language", LANGUAGES.get(self.lang_var.get(), "zh"))
        self.cfg.set("initial_prompt", self.prompt_var.get().strip())
        self.cfg.set("glossary", self.glossary_var.get().strip())
        self.cfg.set("beam_size", int(self.beam_var.get() or 5))
        self.cfg.set("vad", bool(self.vad_var.get()))
        self.cfg.set("audio_source", SOURCES.get(self.source_var.get(), "mic"))
        mic_index = -1
        if self.mic_combo.current() > 0:
            mic_index = self.inputs[self.mic_combo.current() - 1]["index"]
        self.cfg.set("mic_device", mic_index)
        loop_name = ""
        if self.loop_combo.current() > 0:
            loop_name = self.loops[self.loop_combo.current() - 1]["name"]
        self.cfg.set("loopback_device", loop_name)
        self.cfg.set("live_preview", bool(self.live_var.get()))
        self.cfg.set("keep_sources", bool(self.keep_var.get()))
        self.cfg.set("llm_enabled", bool(self.llm_enabled.get()))
        self.cfg.set("llm_base_url", self.base_var.get().strip())
        self.cfg.set("llm_api_key", self.key_var.get().strip())
        self.cfg.set("llm_model", self.llm_model_var.get().strip())
        self.cfg.set("llm_auto", bool(self.llm_auto.get()))
        self.cfg.set("theme", THEMES.get(self.theme_var.get(), "dark"))
        new_dir = self.data_var.get().strip()
        if new_dir:
            try:
                Path(new_dir).mkdir(parents=True, exist_ok=True)
                self.cfg.set("data_dir", new_dir)
            except OSError as exc:
                messagebox.showerror("目录不可用", f"无法使用该数据目录：{exc}", parent=self)
                return
        self.cfg.save()
        self.changed_theme = old_theme != str(self.cfg.get("theme"))
        self._close()
        self.on_saved(changed_theme=self.changed_theme)

    def _cancel_close(self) -> None:
        if self._downloading:
            self._cancel.set()
        self._close()

    def _close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()

