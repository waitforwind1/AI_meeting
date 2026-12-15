"""Small set of hand-drawn Tk widgets used across the app."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from typing import Callable

from .theme import Theme, px


def _rounded_points(x1: int, y1: int, x2: int, y2: int, r: int) -> list[int]:
    return [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
        x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]


class RoundButton(tk.Canvas):
    """Flat rounded button (Tk has no native rounded corners)."""

    def __init__(
        self,
        master: tk.Misc,
        theme: Theme,
        text: str,
        command: Callable[[], None] | None = None,
        kind: str = "primary",
        width: int | None = None,
        height: int = 34,
        radius: int = 8,
        font_size: int = 10,
        bold: bool = True,
        icon: str = "",
    ):
        self.theme = theme
        self.text = text
        self.icon = icon
        self.kind = kind
        self.radius = px(radius)
        self.font_tuple = theme.font(font_size, bold)
        self.command = command
        self._enabled = True
        label = f"{icon} {text}".strip()
        measure = tkfont.Font(font=self.font_tuple).measure(label) if label else 0
        width = px(width) if width else max(px(72), measure + px(34))
        parent_bg = theme["bg"]
        try:
            parent_bg = master.cget("bg")
        except tk.TclError:
            pass
        super().__init__(master, width=width, height=px(height), highlightthickness=0, bd=0, bg=parent_bg)
        self._shape = None
        self._label = None
        self._pressed = False
        self._draw(label)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    # ------------------------------------------------------------- painting
    def _palette(self) -> tuple[str, str]:
        t = self.theme
        if self.kind == "primary":
            return t["accent"], t["accent_fg"]
        if self.kind == "danger":
            return t["danger"], "#FFFFFF"
        if self.kind == "ghost":
            return t["panel2"], t["text"]
        return t["panel2"], t["text"]

    def _hover_palette(self) -> tuple[str, str]:
        t = self.theme
        if self.kind == "primary":
            return t["accent_hover"], t["accent_fg"]
        if self.kind == "danger":
            return t["danger_hover"], "#FFFFFF"
        return t["border"], t["text"]

    def _draw(self, label: str | None = None) -> None:
        label = label if label is not None else f"{self.icon} {self.text}".strip()
        self.delete("all")
        w = int(self.cget("width"))
        h = int(self.cget("height"))
        fill, fg = self._palette() if self._enabled else (self.theme["panel2"], self.theme["muted"])
        self._shape = self.create_polygon(
            _rounded_points(1, 1, w - 1, h - 1, self.radius), smooth=True, splinesteps=12, fill=fill, outline=fill
        )
        self._label = self.create_text(w / 2, h / 2, text=label, fill=fg, font=self.font_tuple)

    def set_text(self, text: str) -> None:
        self.text = text
        self._draw()

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self._draw()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._draw()

    # --------------------------------------------------------------- events
    def _on_enter(self, _event=None) -> None:
        if not self._enabled:
            return
        fill, _fg = self._hover_palette()
        self.itemconfigure(self._shape, fill=fill, outline=fill)
        self.configure(cursor="hand2")

    def _on_leave(self, _event=None) -> None:
        self._pressed = False
        self.configure(cursor="")
        self._draw()

    def _on_press(self, _event=None) -> None:
        if not self._enabled:
            return
        self._pressed = True
        self.move(self._label, 1, 1)

    def _on_release(self, event=None) -> None:
        if not self._enabled or not self._pressed:
            return
        self._pressed = False
        inside = (
            event is not None
            and 0 <= event.x <= int(self.cget("width"))
            and 0 <= event.y <= int(self.cget("height"))
        )
        self._draw()
        if inside and self.command:
            self.command()


class Chip(tk.Label):
    """Small pill used for metadata (duration, status, priority)."""

    def __init__(self, master, theme: Theme, text: str, tone: str = "muted", bg: str | None = None, font_size: int = 9):
        tones = {
            "muted": (theme["panel2"], theme["muted"]),
            "accent": (theme["accent"], theme["accent_fg"]),
            "ok": (theme["ok"], "#FFFFFF"),
            "warn": (theme["warn"], "#2A2200"),
            "danger": (theme["danger"], "#FFFFFF"),
            "info": (theme["panel2"], theme["text"]),
        }
        bg_color, fg_color = tones.get(tone, tones["muted"])
        super().__init__(master, text=text, bg=bg or bg_color, fg=fg_color,
                         font=theme.font(font_size, bold=(tone in ("accent", "ok", "warn", "danger"))),
                         padx=px(8), pady=px(2), bd=0)


class Card(tk.Frame):
    """Panel with a 1px border and optional title."""

    def __init__(self, master, theme: Theme, title: str = "", padding: int = 14, bg: str | None = None):
        super().__init__(master, bg=theme["border"], bd=0, highlightthickness=0)
        self.theme = theme
        self.inner = tk.Frame(self, bg=bg or theme["card"])
        self.inner.pack(fill="both", expand=True, padx=1, pady=1)
        self.body = tk.Frame(self.inner, bg=bg or theme["card"])
        self.body.pack(fill="both", expand=True, padx=px(padding), pady=px(padding))
        self.title_label: tk.Label | None = None
        if title:
            self.title_label = tk.Label(self.body, text=title, bg=bg or theme["card"], fg=theme["text"],
                                        font=theme.font(11, True), anchor="w")
            self.title_label.pack(fill="x", pady=(0, 6))


class ThinScrollbar(tk.Canvas):
    """Slim overlay scrollbar drawn by hand (native scrollbars look out of place)."""

    def __init__(self, master, theme: Theme, command, width: int = 8):
        super().__init__(master, width=width, bg=theme["bg"], highlightthickness=0, bd=0)
        self.theme = theme
        self.command = command
        self.first = 0.0
        self.last = 1.0
        self._drag_offset: float | None = None
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", lambda e: self._stop_drag())

    def set(self, first, last) -> None:
        self.first = float(first)
        self.last = float(last)
        self._redraw()

    def _thumb_bounds(self) -> tuple[float, float]:
        height = max(1, self.winfo_height())
        top = self.first * height
        bottom = max(top + px(26), self.last * height)
        return top, min(bottom, height)

    def _redraw(self) -> None:
        self.delete("all")
        if self.last - self.first >= 0.999:
            return
        width = int(self.cget("width"))
        top, bottom = self._thumb_bounds()
        color = self.theme["accent"] if self._drag_offset is not None else self.theme["muted"]
        self.create_rectangle(1, top, width - 2, bottom, fill=color, outline=color)

    # --------------------------------------------------------------- dragging
    def _press(self, event) -> None:
        top, bottom = self._thumb_bounds()
        if top <= event.y <= bottom:
            self._drag_offset = event.y - top
        else:
            self._drag_offset = (bottom - top) / 2
            self._motion(event)
        self._redraw()

    def _motion(self, event) -> None:
        if self._drag_offset is None:
            return
        height = max(1, self.winfo_height())
        fraction = (event.y - self._drag_offset) / height
        self.command("moveto", max(0.0, min(1.0, fraction)))
        self._redraw()

    def _stop_drag(self) -> None:
        self._drag_offset = None
        self._redraw()


class ScrollFrame(tk.Frame):
    """Vertically scrollable container; pack/grid children into `.body`."""

    def __init__(self, master, theme: Theme, bg: str | None = None, padding: int = 0, scrollbar: bool = True):
        super().__init__(master, bg=bg or theme["bg"])
        self.theme = theme
        self.canvas = tk.Canvas(self, bg=bg or theme["bg"], highlightthickness=0, bd=0)
        self.bar = ThinScrollbar(self, theme, self.canvas.yview, width=px(8)) if scrollbar else None
        self.canvas.configure(yscrollcommand=self.bar.set if self.bar else lambda *_: None)
        self.canvas.pack(side="left", fill="both", expand=True)
        if self.bar is not None:
            self.bar.pack(side="right", fill="y")
        self.body = tk.Frame(self.canvas, bg=bg or theme["bg"])
        self._window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._window, width=e.width))
        for widget in (self.canvas, self.body):
            widget.bind("<Enter>", self._bind_wheel)
            widget.bind("<Leave>", self._unbind_wheel)

    def _bind_wheel(self, _event=None) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _unbind_wheel(self, _event=None) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def _on_wheel(self, event) -> None:
        self.canvas.yview_scroll(int(-event.delta / 120 * 3), "units")

    def clear(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()


class PlaceholderEntry(tk.Entry):
    """Entry that shows grey placeholder text when empty."""

    def __init__(self, master, theme: Theme, placeholder: str = "", textvariable=None, font_size: int = 10,
                 height_pad: int = 6, **kwargs):
        super().__init__(
            master,
            textvariable=textvariable,
            bg=theme["panel2"],
            fg=theme["text"],
            insertbackground=theme["text"],
            relief="flat",
            bd=0,
            font=theme.font(font_size),
            highlightthickness=1,
            highlightbackground=theme["border"],
            highlightcolor=theme["accent"],
            **kwargs,
        )
        self._theme = theme
        self._placeholder = placeholder
        self._var = textvariable
        if self._placeholder and self._var is not None:
            self._var.trace_add("write", lambda *_: self._sync())
            self.bind("<FocusIn>", lambda e: self._sync())
            self.bind("<FocusOut>", lambda e: self._sync())
            self._sync()

    def _sync(self) -> None:
        if self._var is None:
            return
        empty = self._var.get() == ""
        if empty and self.focus_get() is not self:
            self.configure(fg=self._theme["muted"])
            self._var.set(self._placeholder)
            self._showing = True
        elif getattr(self, "_showing", False) and self._var.get() != self._placeholder:
            self._showing = False

    def value(self) -> str:
        text = self._var.get() if self._var is not None else self.get()
        return "" if text == self._placeholder else text


class ReadOnlyText(tk.Text):
    """Text widget that cannot be edited but can be selected and copied."""

    def __init__(self, master, theme: Theme, bg: str | None = None, font_size: int = 10, padding: int = 12, **kwargs):
        super().__init__(
            master,
            bg=bg or theme["card"],
            fg=theme["text"],
            insertbackground=theme["text"],
            selectbackground=theme["accent"],
            selectforeground=theme["accent_fg"],
            relief="flat",
            bd=0,
            highlightthickness=0,
            wrap="word",
            font=theme.font(font_size),
            padx=px(padding),
            pady=px(padding),
            spacing1=px(2),
            spacing3=px(4),
            cursor="arrow",
            **kwargs,
        )
        self._theme = theme
        self.bind("<Key>", self._on_key)
        self.bind("<<Paste>>", lambda e: "break")
        self.bind("<<Cut>>", lambda e: "break")
        self._menu = tk.Menu(self, tearoff=0, bg=theme["panel2"], fg=theme["text"],
                             activebackground=theme["accent"], activeforeground=theme["accent_fg"], bd=0)
        self._menu.add_command(label="复制", command=self.copy_selection)
        self._menu.add_command(label="全选", command=lambda: self.tag_add("sel", "1.0", "end"))
        self.bind("<Button-3>", self._popup)

    def _on_key(self, event):
        if event.state & 0x4 and event.keysym.lower() in ("c", "a", "insert"):
            return None
        if event.keysym in ("Up", "Down", "Left", "Right", "Prior", "Next", "Home", "End", "Shift_L", "Shift_R",
                            "Control_L", "Control_R"):
            return None
        return "break"

    def _popup(self, event) -> None:
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

    def copy_selection(self) -> None:
        try:
            text = self.get("sel.first", "sel.last")
        except tk.TclError:
            text = self.get("1.0", "end").strip()
        if text:
            self.clipboard_clear()
            self.clipboard_append(text)

    def set_content(self, render: Callable[[tk.Text], None]) -> None:
        self.configure(state="normal")
        self.delete("1.0", "end")
        render(self)
        self.configure(state="normal")
        self.see("1.0")
        self.yview_moveto(0)


class LevelMeter(tk.Canvas):
    """Segmented VU meter."""

    def __init__(self, master, theme: Theme, width: int = 220, height: int = 14, segments: int = 28):
        super().__init__(master, width=px(width), height=px(height), bg=theme["panel2"],
                         highlightthickness=0, bd=0)
        self.theme = theme
        self.segments = segments
        self.value = 0.0
        self.bind("<Configure>", lambda e: self._redraw())

    def set_value(self, value: float) -> None:
        self.value = max(0.0, min(1.0, value))
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        w = int(self.cget("width"))
        h = int(self.cget("height"))
        gap = px(2)
        seg_w = max(2, (w - gap * (self.segments - 1)) / self.segments)
        lit = int(self.value * self.segments)
        for index in range(self.segments):
            x1 = index * (seg_w + gap)
            ratio = index / max(1, self.segments - 1)
            if index < lit:
                color = self.theme["ok"] if ratio < 0.7 else (self.theme["warn"] if ratio < 0.9 else self.theme["danger"])
            else:
                color = self.theme["border"]
            self.create_rectangle(x1, 1, x1 + seg_w, h - 1, fill=color, outline=color)


class TabBar(tk.Frame):
    """Segmented tab strip; calls `on_change(index)`."""

    def __init__(self, master, theme: Theme, labels: list[str], on_change: Callable[[int], None]):
        super().__init__(master, bg=theme["bg"])
        self.theme = theme
        self.labels = labels
        self.on_change = on_change
        self.current = 0
        self._buttons: list[tk.Label] = []
        self._underline: tk.Frame | None = None
        holder = tk.Frame(self, bg=theme["bg"])
        holder.pack(fill="x")
        for index, label in enumerate(labels):
            item = tk.Label(holder, text=label, bg=theme["bg"], fg=theme["muted"],
                            font=theme.font(10, True), padx=px(14), pady=px(6), cursor="hand2")
            item.pack(side="left")
            item.bind("<Button-1>", lambda e, i=index: self.select(i))
            item.bind("<Enter>", lambda e, i=index: self._hover(i, True))
            item.bind("<Leave>", lambda e, i=index: self._hover(i, False))
            self._buttons.append(item)

    def _hover(self, index: int, entering: bool) -> None:
        if index == self.current:
            return
        self._buttons[index].configure(fg=self.theme["text"] if entering else self.theme["muted"])

    def select(self, index: int) -> None:
        self.current = index
        for i, button in enumerate(self._buttons):
            if i == index:
                button.configure(fg=self.theme["accent"], bg=self.theme["bg"], font=self.theme.font(10, True))
            else:
                button.configure(fg=self.theme["muted"], bg=self.theme["bg"], font=self.theme.font(10, False))
        self.on_change(index)


class SectionTitle(tk.Frame):
    """Heading with an accent bar, used inside cards."""

    def __init__(self, master, theme: Theme, text: str, subtitle: str = ""):
        super().__init__(master, bg=theme["card"])
        bar = tk.Frame(self, bg=theme["accent"], width=px(3), height=px(18))
        bar.pack(side="left", padx=(0, 8))
        tk.Label(self, text=text, bg=theme["card"], fg=theme["text"], font=theme.font(11, True)).pack(side="left")
        if subtitle:
            tk.Label(self, text=subtitle, bg=theme["card"], fg=theme["muted"], font=theme.font(9)).pack(
                side="left", padx=(8, 0)
            )


def separator(master, theme: Theme) -> tk.Frame:
    line = tk.Frame(master, bg=theme["border"], height=1)
    return line

