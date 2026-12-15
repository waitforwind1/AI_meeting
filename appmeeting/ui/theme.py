"""Colour palettes, fonts and ttk styling."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

CJK_FAMILIES = ("Microsoft YaHei UI", "微软雅黑", "Microsoft YaHei", "PingFang SC", "Segoe UI")

_SCALE = 1.0


def set_scale(value: float) -> None:
    """Remember the DPI factor (1.0 == 96 DPI)."""
    global _SCALE
    try:
        _SCALE = max(1.0, float(value))
    except (TypeError, ValueError):
        _SCALE = 1.0


def scale() -> float:
    return _SCALE


def px(value: float) -> int:
    """Convert a 96-DPI design pixel into a device pixel."""
    return int(round(float(value) * _SCALE))


def logical_screen(root: tk.Misc) -> tuple[int, int]:
    """Screen size expressed in 96-DPI (design) pixels."""
    return int(root.winfo_screenwidth() / _SCALE), int(root.winfo_screenheight() / _SCALE)

PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#0F1216",
        "panel": "#161A21",
        "panel2": "#1C2129",
        "card": "#1A1F27",
        "border": "#272E39",
        "text": "#E7EBF2",
        "muted": "#8B95A7",
        "accent": "#F5C542",
        "accent_hover": "#FFD95E",
        "accent_fg": "#241D04",
        "danger": "#E5484D",
        "danger_hover": "#F0616A",
        "ok": "#46B17B",
        "warn": "#E0A458",
        "selection": "#242B36",
        "hover": "#1F252E",
        "shadow": "#0A0C10",
        "transcript_bg": "#12161C",
    },
    "light": {
        "bg": "#F4F5F7",
        "panel": "#FFFFFF",
        "panel2": "#F1F3F6",
        "card": "#FFFFFF",
        "border": "#E2E5EA",
        "text": "#1B1F27",
        "muted": "#6B7484",
        "accent": "#E9B200",
        "accent_hover": "#F5C542",
        "accent_fg": "#2A2200",
        "danger": "#D93A3F",
        "danger_hover": "#E5545A",
        "ok": "#2E9E68",
        "warn": "#C4851F",
        "selection": "#FFF4D2",
        "hover": "#EDEFF3",
        "shadow": "#D8DCE2",
        "transcript_bg": "#FAFBFC",
    },
}


class Theme:
    def __init__(self, name: str = "dark"):
        self.name = name if name in PALETTES else "dark"
        self.colors = PALETTES[self.name]
        self.family = "TkDefaultFont"
        self.mono = "Consolas"

    # -------------------------------------------------------------- colours
    def __getitem__(self, key: str) -> str:
        return self.colors.get(key, "#000000")

    def get(self, key: str, default: str = "") -> str:
        return self.colors.get(key, default)

    def is_dark(self) -> bool:
        return self.name == "dark"

    # ---------------------------------------------------------------- fonts
    def resolve_family(self, root: tk.Misc) -> None:
        available = set(tkfont.families(root))
        for family in CJK_FAMILIES:
            if family in available:
                self.family = family
                break
        self.mono = "Consolas" if "Consolas" in available else "Courier New"
        set_scale(root.winfo_fpixels("1i") / 96.0)

    def font(self, size: int = 10, bold: bool = False, mono: bool = False) -> tuple:
        family = self.mono if mono else self.family
        return (family, size, "bold" if bold else "normal")

    # ---------------------------------------------------------------- ttk
    def apply_ttk(self, root: tk.Misc) -> None:
        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        c = self.colors
        style.configure(".", background=c["bg"], foreground=c["text"], fieldbackground=c["panel2"],
                        bordercolor=c["border"], lightcolor=c["panel2"], darkcolor=c["panel2"],
                        focuscolor=c["accent"], font=self.font())
        style.configure("TFrame", background=c["bg"])
        style.configure("TLabel", background=c["bg"], foreground=c["text"], font=self.font())
        style.configure("TButton", background=c["panel2"], foreground=c["text"], borderwidth=0,
                        focusthickness=0, padding=(px(10), px(6)), font=self.font())
        style.map("TButton",
                  background=[("active", c["border"]), ("disabled", c["panel2"])],
                  foreground=[("disabled", c["muted"])])
        style.configure("TEntry", fieldbackground=c["panel2"], foreground=c["text"],
                        insertcolor=c["text"], bordercolor=c["border"], lightcolor=c["border"],
                        darkcolor=c["border"], padding=px(4))
        style.map("TEntry", fieldbackground=[("focus", c["panel2"])], bordercolor=[("focus", c["accent"])])
        style.configure("TCombobox", fieldbackground=c["panel2"], background=c["panel2"],
                        foreground=c["text"], arrowcolor=c["muted"], bordercolor=c["border"],
                        lightcolor=c["border"], darkcolor=c["border"], padding=px(3))
        style.map("TCombobox",
                  fieldbackground=[("readonly", c["panel2"])],
                  foreground=[("readonly", c["text"])],
                  bordercolor=[("focus", c["accent"])])
        root.option_add("*TCombobox*Listbox.background", c["panel2"])
        root.option_add("*TCombobox*Listbox.foreground", c["text"])
        root.option_add("*TCombobox*Listbox.selectBackground", c["accent"])
        root.option_add("*TCombobox*Listbox.selectForeground", c["accent_fg"])
        root.option_add("*TCombobox*Listbox.font", self.font())
        style.configure("TCheckbutton", background=c["bg"], foreground=c["text"], focusthickness=0, font=self.font())
        style.map("TCheckbutton", background=[("active", c["bg"])], foreground=[("disabled", c["muted"])])
        style.configure("TRadiobutton", background=c["bg"], foreground=c["text"], focusthickness=0, font=self.font())
        style.map("TRadiobutton", background=[("active", c["bg"])])
        style.configure("TScale", background=c["bg"], troughcolor=c["panel2"], bordercolor=c["border"],
                        lightcolor=c["accent"], darkcolor=c["accent"])
        style.configure("Horizontal.TProgressbar", background=c["accent"], troughcolor=c["panel2"],
                        bordercolor=c["panel2"], lightcolor=c["accent"], darkcolor=c["accent"], thickness=px(8))
        style.configure("Vertical.TScrollbar", background=c["panel2"], troughcolor=c["bg"],
                        bordercolor=c["bg"], arrowcolor=c["muted"], gripcount=0)
        style.configure("TSeparator", background=c["border"])
        style.configure("TLabelframe", background=c["bg"], bordercolor=c["border"], foreground=c["text"])
        style.configure("TLabelframe.Label", background=c["bg"], foreground=c["text"], font=self.font(10, True))
        style.configure("TPanedwindow", background=c["bg"])
        style.configure("Sash", gripcount=0, background=c["border"])

