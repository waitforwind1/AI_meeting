"""Speech-model registry and resumable downloader.

Models are the CTranslate2 conversions of Whisper published by Systran, the same
artefacts `faster-whisper` uses.  HuggingFace is unreachable on many networks,
so the downloader talks to `hf-mirror.com` first and only falls back to
`huggingface.co` (through the system proxy) when needed.
"""

from __future__ import annotations

import shutil
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Iterable

from .config import Config, human_size, system_proxy

REQUIRED_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")

MODELS: dict[str, dict] = {
    "tiny": {
        "repo": "Systran/faster-whisper-tiny",
        "label": "Tiny · 极速",
        "size_mb": 75,
        "note": "最快，适合快速试跑；中文准确率一般。",
    },
    "base": {
        "repo": "Systran/faster-whisper-base",
        "label": "Base · 轻量",
        "size_mb": 145,
        "note": "速度快、占用小，中文可用；适合低配机器。",
    },
    "small": {
        "repo": "Systran/faster-whisper-small",
        "label": "Small · 推荐",
        "size_mb": 461,
        "note": "中文识别质量与速度平衡最好，默认推荐。",
    },
    "medium": {
        "repo": "Systran/faster-whisper-medium",
        "label": "Medium · 高精度",
        "size_mb": 1530,
        "note": "准确率更高，CPU 转写较慢，适合会后批量处理。",
    },
}

MIRRORS = ("https://hf-mirror.com", "https://huggingface.co")

USER_AGENT = "AI-Meeting/1.0 (+https://github.com/waitforwind1/AI_meeting)"


class DownloadCancelled(Exception):
    pass


class ModelDownloader:
    """Downloads a model into `cfg.models_dir/<size>` with resume support."""

    def __init__(self, cfg: Config):
        self.cfg = cfg

    # ------------------------------------------------------------- helpers
    def model_dir(self, size: str) -> Path:
        return self.cfg.models_dir / size

    def is_ready(self, size: str) -> bool:
        root = self.model_dir(size)
        if not (root / ".ready").exists():
            return False
        for name in REQUIRED_FILES:
            path = root / name
            if not path.exists():
                return False
            if name == "model.bin" and path.stat().st_size < 5 * 1024 * 1024:
                return False
        return True

    def installed(self) -> list[str]:
        return [s for s in MODELS if self.is_ready(s)]

    def size_on_disk(self, size: str) -> int:
        root = self.model_dir(size)
        if not root.exists():
            return 0
        total = 0
        for p in root.rglob("*"):
            if p.is_file():
                total += p.stat().st_size
        return total

    def remove(self, size: str) -> None:
        root = self.model_dir(size)
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)

    # ------------------------------------------------------------ download
    def download(
        self,
        size: str,
        progress: Callable[[int, int, str], None] | None = None,
        cancelled: threading.Event | None = None,
    ) -> Path:
        if size not in MODELS:
            raise ValueError(f"unknown model size: {size}")
        root = self.model_dir(size)
        root.mkdir(parents=True, exist_ok=True)
        repo = MODELS[size]["repo"]

        total_expected = int(MODELS[size]["size_mb"] * 1024 * 1024)
        done_estimate = 0
        for name in REQUIRED_FILES:
            dest = root / name
            if dest.exists() and name != "model.bin":
                done_estimate += dest.stat().st_size
                continue
            if dest.exists() and dest.stat().st_size > 5 * 1024 * 1024:
                done_estimate += dest.stat().st_size
                continue
            self._fetch(repo, name, dest, progress, cancelled, done_estimate, total_expected)
            done_estimate += dest.stat().st_size if dest.exists() else 0
            if progress:
                progress(done_estimate, total_expected, name)

        (root / ".ready").write_text("ok", encoding="utf-8")
        return root

    def _fetch(
        self,
        repo: str,
        name: str,
        dest: Path,
        progress: Callable[[int, int, str], None] | None,
        cancelled: threading.Event | None,
        base_done: int,
        total_expected: int,
    ) -> None:
        part = dest.with_suffix(dest.suffix + ".part")
        existing = part.stat().st_size if part.exists() else 0
        last_error: Exception | None = None

        for mirror in MIRRORS:
            url = f"{mirror}/{repo}/resolve/main/{name}"
            try:
                opener = self._opener(mirror)
                headers = {"User-Agent": USER_AGENT}
                if existing:
                    headers["Range"] = f"bytes={existing}-"
                req = urllib.request.Request(url, headers=headers)
                with opener.open(req, timeout=30) as resp:
                    status = getattr(resp, "status", 200)
                    if existing and status != 206:
                        existing = 0  # server ignored the range request
                        part.unlink(missing_ok=True)
                    mode = "ab" if existing else "wb"
                    written = existing
                    with open(part, mode) as fh:
                        while True:
                            if cancelled is not None and cancelled.is_set():
                                raise DownloadCancelled()
                            chunk = resp.read(256 * 1024)
                            if not chunk:
                                break
                            fh.write(chunk)
                            written += len(chunk)
                            if progress:
                                progress(base_done + written, total_expected, name)
                    if status == 200 and existing:
                        pass
                if part.exists():
                    part.replace(dest)
                return
            except DownloadCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - try the next mirror
                last_error = exc
                existing = part.stat().st_size if part.exists() else 0
                continue

        raise RuntimeError(f"下载 {name} 失败：{last_error}")

    @staticmethod
    def _opener(mirror: str) -> urllib.request.OpenerDirector:
        handlers: list[urllib.request.BaseHandler] = []
        if "huggingface.co" in mirror:
            proxy = system_proxy()
            if proxy:
                handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
        return urllib.request.build_opener(*handlers)


def describe(size: str) -> str:
    info = MODELS.get(size, {})
    return f"{info.get('label', size)}（约 {info.get('size_mb', '?')} MB）"


def progress_text(done: int, total: int, name: str = "") -> str:
    pct = (done / total * 100) if total else 0
    tail = f" · {name}" if name else ""
    return f"下载模型 {pct:.0f}% ({human_size(done)}/{human_size(total)}){tail}"


def model_choices() -> Iterable[tuple[str, str]]:
    return [(size, info["label"]) for size, info in MODELS.items()]
