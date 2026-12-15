"""Right-hand meeting detail view with tabs."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox
from typing import Callable

from ..config import human_duration, short_time
from ..minutes import summary_line
from ..store import STATUS_LABELS
from .theme import Theme, px
from .widgets import Chip, PlaceholderEntry, ReadOnlyText, RoundButton, ScrollFrame, TabBar, separator

TABS = ["会议纪要", "需求与决议", "待办事项", "逐字稿"]


class DetailView(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=app.theme["panel"])
        self.app = app
        self.theme: Theme = app.theme
        self.data: dict = {}
        self.current_tab = 0
        self.frames: list[tk.Frame] = []
        self._build()

    # ----------------------------------------------------------------- build
    def _build(self) -> None:
        t = self.theme
        self.header = tk.Frame(self, bg=t["panel"], padx=px(22), pady=px(16))
        self.header.pack(fill="x")

        title_row = tk.Frame(self.header, bg=t["panel"])
        title_row.pack(fill="x")
        self.title_label = tk.Label(title_row, text="", bg=t["panel"], fg=t["text"], font=t.font(17, True), anchor="w")
        self.title_label.pack(side="left", fill="x", expand=True)
        self.play_btn = RoundButton(title_row, t, "▶ 播放", self.app.toggle_play, kind="ghost", height=30, font_size=9)
        self.play_btn.pack(side="right", padx=(8, 0))
        self.more_btn = RoundButton(title_row, t, "⋯", self._open_more, kind="ghost", height=30, width=38, font_size=12)
        self.more_btn.pack(side="right", padx=(8, 0))
        self.export_btn = RoundButton(title_row, t, "导出", self._open_export, kind="ghost", height=30, font_size=9)
        self.export_btn.pack(side="right", padx=(8, 0))
        self.copy_btn = RoundButton(title_row, t, "复制", self._copy, kind="ghost", height=30, font_size=9)
        self.copy_btn.pack(side="right", padx=(8, 0))

        self.meta_row = tk.Frame(self.header, bg=t["panel"])
        self.meta_row.pack(fill="x", pady=(px(8), px(10)))
        self.status_chip = Chip(self.meta_row, t, "", tone="accent")
        self.status_chip.pack(side="left")
        self.meta_label = tk.Label(self.meta_row, text="", bg=t["panel"], fg=t["muted"], font=t.font(9), anchor="w")
        self.meta_label.pack(side="left", padx=(10, 0))

        separator(self.header, t).pack(fill="x")

        self.tabbar = TabBar(self, t, TABS, self._switch_tab)
        self.tabbar.pack(fill="x", padx=px(22), pady=(px(10), 0))
        self.tabbar.pack_forget()  # shown when a meeting is loaded

        self.body = tk.Frame(self, bg=t["panel"])
        self.body.pack(fill="both", expand=True)
        for _ in TABS:
            frame = tk.Frame(self.body, bg=t["panel"])
            frame.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.frames.append(frame)

        self._build_minutes_tab()
        self._build_requirements_tab()
        self._build_actions_tab()
        self._build_transcript_tab()

    # ------------------------------------------------------------- tab builds
    def _build_minutes_tab(self) -> None:
        t = self.theme
        frame = self.frames[0]
        self.minutes_text = ReadOnlyText(frame, t, bg=t["panel"], font_size=10, padding=22)
        self.minutes_text.pack(fill="both", expand=True, padx=px(8), pady=(px(4), px(12)))
        self._configure_tags(self.minutes_text)

    def _configure_tags(self, text: tk.Text) -> None:
        t = self.theme
        text.tag_configure("h1", font=t.font(20, True), foreground=t["text"], spacing1=4, spacing3=10)
        text.tag_configure("h2", font=t.font(13, True), foreground=t["accent"], spacing1=22, spacing3=8)
        text.tag_configure("h3", font=t.font(11, True), foreground=t["text"], spacing1=14, spacing3=4)
        text.tag_configure("body", font=t.font(10), foreground=t["text"], spacing3=6, lmargin1=0, lmargin2=0)
        text.tag_configure("muted", font=t.font(9), foreground=t["muted"], spacing3=4)
        text.tag_configure("bullet", font=t.font(10), foreground=t["text"], lmargin1=16, lmargin2=30, spacing3=5)
        text.tag_configure("stamp", font=t.font(9, mono=True), foreground=t["muted"])
        text.tag_configure("chip", font=t.font(9, True), foreground=t["accent_fg"], background=t["accent"])
        text.tag_configure("warn", font=t.font(10), foreground=t["warn"])
        text.tag_configure("ok", font=t.font(10), foreground=t["ok"])

    def _build_requirements_tab(self) -> None:
        t = self.theme
        frame = self.frames[1]
        self.req_scroll = ScrollFrame(frame, t, bg=t["panel"])
        self.req_scroll.pack(fill="both", expand=True, padx=px(14), pady=(px(8), px(12)))

    def _build_actions_tab(self) -> None:
        t = self.theme
        frame = self.frames[2]
        self.actions_scroll = ScrollFrame(frame, t, bg=t["panel"])
        self.actions_scroll.pack(fill="both", expand=True, padx=px(14), pady=(px(8), px(12)))

    def _build_transcript_tab(self) -> None:
        t = self.theme
        frame = self.frames[3]
        bar = tk.Frame(frame, bg=t["panel"])
        bar.pack(fill="x", padx=px(22), pady=(px(6), px(4)))
        self.search_var = tk.StringVar()
        self.search_entry = PlaceholderEntry(bar, t, "在逐字稿中查找关键词…", self.search_var, font_size=10)
        self.search_entry.pack(side="left", fill="x", expand=True, ipady=px(5))
        self.search_entry.bind("<Return>", lambda e: self._search_transcript())
        RoundButton(bar, t, "查找", self._search_transcript, kind="ghost", height=28, font_size=9).pack(side="left", padx=(8, 0))
        self.match_label = tk.Label(bar, text="", bg=t["panel"], fg=t["muted"], font=t.font(9))
        self.match_label.pack(side="left", padx=(10, 0))
        self.transcript_text = ReadOnlyText(frame, t, bg=t["transcript_bg"], font_size=10, padding=18)
        self.transcript_text.pack(fill="both", expand=True, padx=px(14), pady=(px(4), px(12)))
        self._configure_tags(self.transcript_text)
        self.transcript_text.tag_configure("speaker", font=t.font(10, True), foreground=t["accent"])
        self.transcript_text.tag_configure("hit", background=t["accent"], foreground=t["accent_fg"])

    # ---------------------------------------------------------------- public
    def show(self, data: dict) -> None:
        self.data = data or {}
        meta = self.data.get("meta") or {}
        minutes = self.data.get("minutes") or {}
        if not meta:
            return
        self.tabbar.pack(fill="x", padx=px(22), pady=(px(10), 0), before=self.body)
        self.title_label.configure(text=meta.get("title") or "未命名会议")
        created = str(meta.get("created_at") or "").replace("T", " ")
        duration = human_duration(meta.get("duration") or 0)
        status = meta.get("status") or "ready"
        self.status_chip.configure(
            text=STATUS_LABELS.get(status, status),
            bg=self._status_color(status),
            fg="#FFFFFF" if status in ("failed",) else self.theme["accent_fg"],
        )
        self.meta_label.configure(
            text=f"{created}　·　{duration}　·　{meta.get('model') or '—'}　·　"
            f"{(self.data.get('transcript') or {}).get('segments') and str(len(self.data['transcript']['segments'])) + ' 段转写' or '暂无转写'}"
        )
        self.play_btn.set_text("■ 停止" if self.app.is_playing(meta.get("id", "")) else "▶ 播放")
        self._render_minutes(minutes, meta)
        self._render_requirements(minutes)
        self._render_actions(minutes, meta)
        self._render_transcript()
        self._switch_tab(self.current_tab, force=True)

    def set_playing(self, playing: bool) -> None:
        self.play_btn.set_text("■ 停止" if playing else "▶ 播放")

    def _status_color(self, status: str) -> str:
        t = self.theme
        return {
            "ready": t["ok"],
            "transcribing": t["accent"],
            "analyzing": t["accent"],
            "recording": t["danger"],
            "failed": t["danger"],
            "interrupted": t["warn"],
        }.get(status, t["panel2"])

    # --------------------------------------------------------------- render
    def _render_minutes(self, minutes: dict, meta: dict) -> None:
        text = self.minutes_text
        text.delete("1.0", "end")
        summary = (minutes.get("summary") or "").strip()
        if not summary:
            text.insert("end", "还没有生成会议纪要\n", "h1")
            text.insert("end", "点击右上角「⋯ → 重新生成纪要」，或在设置中启用 AI 精炼。\n", "muted")
            return

        text.insert("end", "会议摘要\n", "h2")
        text.insert("end", summary + "\n", "body")

        topics = minutes.get("topics") or []
        if topics:
            text.insert("end", "议题与讨论\n", "h2")
            for index, topic in enumerate(topics, 1):
                span = ""
                if topic.get("end"):
                    span = f"　{short_time(topic.get('start', 0))}–{short_time(topic['end'])}"
                text.insert("end", f"{index}. {topic.get('title', '议题')}", "h3")
                if span:
                    text.insert("end", span, "stamp")
                text.insert("end", "\n")
                for point in topic.get("points", []):
                    text.insert("end", "•  " + point + "\n", "bullet")

        decisions = minutes.get("decisions") or []
        if decisions:
            text.insert("end", "会议决议\n", "h2")
            for item in decisions:
                stamp = f"[{item.get('time')}] " if item.get("time") else ""
                text.insert("end", "•  ", "bullet")
                if stamp:
                    text.insert("end", stamp, "stamp")
                text.insert("end", item.get("text", "") + "\n", "bullet")

        risks = minutes.get("risks") or []
        questions = minutes.get("questions") or []
        if risks or questions:
            text.insert("end", "风险与待确认\n", "h2")
            for item in risks:
                text.insert("end", "⚠  ", "warn")
                text.insert("end", item.get("text", "") + "\n", "bullet")
            for item in questions:
                text.insert("end", "？  ", "muted")
                text.insert("end", item.get("text", "") + "\n", "bullet")

        if minutes.get("keywords"):
            text.insert("end", "\n关键词\n", "h2")
            text.insert("end", "　".join(minutes["keywords"]), "muted")

        speakers = minutes.get("speakers") or []
        if speakers:
            text.insert("end", "\n发言分布\n", "h2")
            for speaker in speakers[:6]:
                bar_len = max(1, int(round(speaker.get("ratio", 0) * 24)))
                text.insert("end", f"{speaker['name']:<6}", "body")
                text.insert("end", "█" * bar_len + f"  {int(speaker.get('ratio', 0) * 100)}%\n", "muted")

        text.insert("end", "\n")
        text.insert("end", f"生成方式：{'AI 精炼' if minutes.get('generated_by') == 'llm' else '本地规则'}"
                          f"　·　{str(minutes.get('updated_at') or '').replace('T', ' ')[:16]}\n", "muted")
        text.see("1.0")
        text.yview_moveto(0.0)

    def _render_requirements(self, minutes: dict) -> None:
        t = self.theme
        self.req_scroll.clear()
        body = self.req_scroll.body
        decisions = minutes.get("decisions") or []
        requirements = minutes.get("requirements") or []

        if not decisions and not requirements:
            tk.Label(body, text="本次会议暂未识别出明确的需求或决议。", bg=t["panel"], fg=t["muted"],
                     font=t.font(10)).pack(anchor="w", pady=px(40), padx=px(20))
            return

        if decisions:
            self._section_label(body, "会议决议", f"{len(decisions)} 条")
            for index, item in enumerate(decisions, 1):
                row = tk.Frame(body, bg=t["panel2"])
                row.pack(fill="x", pady=px(3))
                tk.Label(row, text=f"{index:02d}", bg=t["panel2"], fg=t["accent"], font=t.font(10, True),
                         width=3, anchor="n").pack(side="left", padx=(px(10), px(6)), pady=px(9))
                tk.Label(row, text=item.get("text", ""), bg=t["panel2"], fg=t["text"], font=t.font(10),
                         anchor="w", justify="left", wraplength=px(560)).pack(side="left", fill="x", expand=True, pady=px(9))
                if item.get("time"):
                    tk.Label(row, text=item["time"], bg=t["panel2"], fg=t["muted"], font=t.font(9, mono=True)).pack(
                        side="right", padx=px(12))

        if requirements:
            self._section_label(body, "需求与约束", f"{len(requirements)} 条")
            for item in requirements:
                self._requirement_row(body, item)

    def _requirement_row(self, parent, item: dict) -> None:
        t = self.theme
        card = tk.Frame(parent, bg=t["panel2"])
        card.pack(fill="x", pady=px(4))
        top = tk.Frame(card, bg=t["panel2"])
        top.pack(fill="x", padx=px(12), pady=(px(9), px(2)))
        tk.Label(top, text=item.get("id", ""), bg=t["panel2"], fg=t["accent"], font=t.font(9, True)).pack(side="left")
        tk.Label(top, text=item.get("text", ""), bg=t["panel2"], fg=t["text"], font=t.font(10),
                 anchor="w", justify="left", wraplength=px(620)).pack(side="left", fill="x", expand=True, padx=(px(8), 0))
        bottom = tk.Frame(card, bg=t["panel2"])
        bottom.pack(fill="x", padx=px(12), pady=(0, px(9)))
        kind_tone = {"功能": "info", "约束": "warn", "优化": "ok"}.get(item.get("kind", ""), "info")
        Chip(bottom, t, item.get("kind") or "需求", tone=kind_tone).pack(side="left", padx=(px(26), px(6)))
        priority = item.get("priority") or "中"
        Chip(bottom, t, f"优先级 {priority}", tone={"高": "danger", "中": "accent", "低": "muted"}.get(priority, "muted")).pack(
            side="left", padx=px(4))
        owner = item.get("owner") or "待定"
        due = item.get("due") or "未定"
        due_date = item.get("due_date") or ""
        detail = f"负责人 {owner}　·　截止 {due}"
        if due_date:
            detail += f"（{due_date}）"
        tk.Label(bottom, text=detail, bg=t["panel2"], fg=t["muted"], font=t.font(9)).pack(side="left", padx=px(10))

    def _render_actions(self, minutes: dict, meta: dict) -> None:
        t = self.theme
        self.actions_scroll.clear()
        body = self.actions_scroll.body
        actions = minutes.get("actions") or []
        done = sum(1 for a in actions if a.get("done"))
        header = tk.Frame(body, bg=t["panel"])
        header.pack(fill="x", padx=px(6), pady=(px(4), px(8)))
        tk.Label(header, text=f"待办 {len(actions)} 项", bg=t["panel"], fg=t["text"], font=t.font(12, True)).pack(side="left")
        tk.Label(header, text=f"已完成 {done}", bg=t["panel"], fg=t["ok"], font=t.font(9)).pack(side="left", padx=px(10))
        if not actions:
            tk.Label(body, text="没有识别到带负责人或截止时间的待办。", bg=t["panel"], fg=t["muted"],
                     font=t.font(10)).pack(anchor="w", padx=px(10), pady=px(30))
            return
        for index, item in enumerate(actions):
            row = tk.Frame(body, bg=t["panel2"])
            row.pack(fill="x", pady=px(3))
            box = tk.Canvas(row, width=px(20), height=px(20), bg=t["panel2"], highlightthickness=0, cursor="hand2")
            box.pack(side="left", padx=(px(12), px(6)), pady=px(10))
            state = {"done": bool(item.get("done"))}

            def draw(canvas=box, st=state):
                canvas.delete("all")
                color = t["ok"] if st["done"] else t["border"]
                canvas.create_rectangle(2, 2, 18, 18, outline=color, width=2, fill=t["panel2"])
                if st["done"]:
                    canvas.create_line(5, 10, 9, 14, 15, 6, fill=color, width=2)

            def toggle(event=None, st=state, item=item, canvas=box):
                st["done"] = not st["done"]
                draw(canvas)
                self.app.toggle_action(item.get("id", ""), st["done"])

            box.bind("<Button-1>", toggle)
            draw()

            labels = tk.Frame(row, bg=t["panel2"])
            labels.pack(side="left", fill="x", expand=True, pady=px(8))
            text_label = tk.Label(labels, text=item.get("task", ""), bg=t["panel2"], fg=t["text"], font=t.font(10),
                                  anchor="w", justify="left", wraplength=px(560))
            text_label.pack(fill="x")
            meta_bits = [f"负责人 {item.get('owner') or '待定'}", f"截止 {item.get('due') or '未定'}"]
            if item.get("due_date"):
                meta_bits[-1] += f"（{item['due_date']}）"
            meta_bits.append(f"优先级 {item.get('priority') or '中'}")
            tk.Label(labels, text="　·　".join(meta_bits), bg=t["panel2"], fg=t["muted"], font=t.font(9)).pack(
                anchor="w", pady=(px(3), 0))

    def _render_transcript(self) -> None:
        t = self.theme
        transcript = self.data.get("transcript") or {}
        segments = transcript.get("segments") or []
        text = self.transcript_text
        text.delete("1.0", "end")
        if not segments:
            text.insert("end", "还没有转写内容。可以点击「⋯ → 重新转写」使用当前模型重新识别。\n", "muted")
            return
        for seg in segments:
            text.insert("end", f"[{short_time(seg.get('start', 0))}] ", "stamp")
            if seg.get("speaker"):
                text.insert("end", f"{seg['speaker']}：", "speaker")
            content = seg.get("text", "")
            text.insert("end", content + "\n", "body")
        self._transcript_plain = "\n".join(f"[{short_time(s.get('start', 0))}] {s.get('text', '')}" for s in segments)
        text.see("1.0")
        text.yview_moveto(0.0)

    def _section_label(self, parent, title: str, hint: str = "") -> None:
        t = self.theme
        row = tk.Frame(parent, bg=t["panel"])
        row.pack(fill="x", padx=px(6), pady=(px(14), px(6)))
        bar = tk.Frame(row, bg=t["accent"], width=3, height=16)
        bar.pack(side="left", padx=(0, px(8)))
        tk.Label(row, text=title, bg=t["panel"], fg=t["text"], font=t.font(11, True)).pack(side="left")
        if hint:
            tk.Label(row, text=hint, bg=t["panel"], fg=t["muted"], font=t.font(9)).pack(side="left", padx=px(8))

    # --------------------------------------------------------------- actions
    def _switch_tab(self, index: int, force: bool = False) -> None:
        if index == self.current_tab and not force:
            return
        self.current_tab = index
        self.tabbar.select(index)
        for i, frame in enumerate(self.frames):
            if i == index:
                frame.tkraise()

    def _search_transcript(self) -> None:
        query = self.search_entry.value().strip()
        text = self.transcript_text
        text.tag_remove("hit", "1.0", "end")
        if not query:
            self.match_label.configure(text="")
            return
        count = 0
        start = "1.0"
        while True:
            pos = text.search(query, start, stopindex="end", nocase=True)
            if not pos:
                break
            end = f"{pos}+{len(query)}c"
            text.tag_add("hit", pos, end)
            count += 1
            start = end
            if count > 500:
                break
        self.match_label.configure(text=f"{count} 处匹配" if count else "未找到")
        if count:
            text.see(text.tag_ranges("hit")[0])

    def _open_export(self) -> None:
        t = self.theme
        menu = tk.Menu(self, tearoff=0, bg=t["panel2"], fg=t["text"], activebackground=t["accent"],
                       activeforeground=t["accent_fg"], bd=0)
        menu.add_command(label="导出 Markdown（.md）", command=lambda: self.app.export_meeting("md"))
        menu.add_command(label="导出纯文本（.txt）", command=lambda: self.app.export_meeting("txt"))
        menu.add_command(label="导出 HTML（可打印）", command=lambda: self.app.export_meeting("html"))
        menu.add_separator()
        menu.add_command(label="打开会议文件夹", command=lambda: self.app.open_meeting_folder())
        try:
            menu.tk_popup(self.export_btn.winfo_rootx(), self.export_btn.winfo_rooty() + 34)
        finally:
            menu.grab_release()

    def _open_more(self) -> None:
        t = self.theme
        menu = tk.Menu(self, tearoff=0, bg=t["panel2"], fg=t["text"], activebackground=t["accent"],
                       activeforeground=t["accent_fg"], bd=0)
        menu.add_command(label="重新生成纪要", command=self.app.regenerate_minutes)
        menu.add_command(label="AI 精炼纪要…", command=self.app.refine_with_llm)
        menu.add_separator()
        menu.add_command(label="重新转写", command=self.app.retranscribe)
        menu.add_command(label="重命名会议…", command=self.app.rename_meeting)
        menu.add_separator()
        menu.add_command(label="打开会议文件夹", command=self.app.open_meeting_folder)
        menu.add_command(label="复制逐字稿", command=self._copy_transcript)
        menu.add_separator()
        menu.add_command(label="删除这场会议…", command=self.app.delete_meeting)
        try:
            menu.tk_popup(self.more_btn.winfo_rootx() - 120, self.more_btn.winfo_rooty() + 34)
        finally:
            menu.grab_release()

    def _copy(self) -> None:
        minutes = self.data.get("minutes") or {}
        meta = self.data.get("meta") or {}
        if not minutes:
            return
        from ..minutes import to_markdown

        text = to_markdown(minutes, meta, include_transcript=False)
        self.clipboard_clear()
        self.clipboard_append(text)
        self.app.toast("会议纪要已复制到剪贴板")

    def _copy_transcript(self) -> None:
        text = getattr(self, "_transcript_plain", "")
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.app.toast("逐字稿已复制到剪贴板")
