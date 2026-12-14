"""Application configuration, paths and small helpers shared by the whole app."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

APP_NAME = "会议纪要"
APP_NAME_EN = "AI Meeting"
APP_ID = "AI-Meeting"
VERSION = "1.0.0"


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """Directory that holds portable data (next to the exe / project root)."""
    if _frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundle_root() -> Path:
    """Directory that holds read-only bundled resources (assets, web)."""
    if _frozen():
        return Path(getattr(sys, "_MEIPASS", app_root()))
    return Path(__file__).resolve().parent.parent


ASSETS = bundle_root() / "assets"


def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path, delete=True):
            return True
    except Exception:
        return False


def default_data_dir() -> Path:
    portable = app_root() / "data"
    if _writable(portable):
        return portable
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return local / "AI-Meeting"


def default_model_dir() -> Path:
    portable = app_root() / "models"
    if _writable(portable):
        return portable
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return local / "AI-Meeting" / "models"


DEFAULTS: dict[str, Any] = {
    "theme": "dark",
    "data_dir": "",
    "model_size": "small",
    "model_dir": "",
    "language": "zh",
    "initial_prompt": "以下是普通话会议的录音转写，请使用简体中文和规范的中文标点。",
    "beam_size": 5,
    "vad": True,
    "glossary": "代办=待办,介面=界面,转易=转写,上传道=上传到,既要页面=纪要页面,平省=评审",
    "audio_source": "mic",
    "mic_device": -1,
    "loopback_device": "",
    "live_preview": True,
    "keep_sources": False,
    "llm_enabled": False,
    "llm_base_url": "https://api.deepseek.com/v1",
    "llm_api_key": "",
    "llm_model": "deepseek-chat",
    "llm_auto": False,
    "last_dir": "",
}


def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Config:
    """Tiny JSON-backed settings store with dotted-path access."""

    def __init__(self, data_dir: Path | None = None):
        self.data_dir = Path(data_dir) if data_dir else default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "settings.json"
        self.data: dict[str, Any] = dict(DEFAULTS)
        self.load()

    # ------------------------------------------------------------------ io
    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self.data = _merge(DEFAULTS, raw)
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    # -------------------------------------------------------------- access
    def get(self, key: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in key.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def set(self, key: str, value: Any) -> None:
        parts = key.split(".")
        cur = self.data
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = value

    # ------------------------------------------------------------- derived
    @property
    def meetings_dir(self) -> Path:
        d = Path(self.get("data_dir") or self.data_dir)
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def models_dir(self) -> Path:
        d = Path(self.get("model_dir") or default_model_dir())
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def log_dir(self) -> Path:
        d = self.data_dir / "logs"
        d.mkdir(parents=True, exist_ok=True)
        return d


def system_proxy() -> str | None:
    """Best-effort read of the Windows system proxy, e.g. http://127.0.0.1:7897."""
    if os.name != "nt":
        for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
            if os.environ.get(key):
                return os.environ[key]
        return None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ) as key:
            enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            if not enabled:
                return None
            server, _ = winreg.QueryValueEx(key, "ProxyServer")
            server = str(server).strip()
            if not server:
                return None
            if "=" in server:  # per-protocol list: http=...;https=...
                parts = dict(
                    p.split("=", 1) for p in server.split(";") if "=" in p
                )
                server = parts.get("https") or parts.get("http") or ""
            if not server:
                return None
            return server if "://" in server else f"http://{server}"
    except Exception:
        return None


def human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(num) < 1024 or unit == "GB":
            return f"{num:.0f} {unit}" if unit in ("B", "KB") else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} GB"


def human_duration(seconds: float) -> str:
    seconds = int(max(0, seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def short_time(seconds: float) -> str:
    seconds = int(max(0, seconds))
    m, s = divmod(seconds, 60)
    return f"{m:02d}:{s:02d}"
