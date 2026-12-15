"""Entry point for the AI Meeting desktop client."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from appmeeting.config import APP_ID, APP_NAME, VERSION, Config  # noqa: E402


def _setup_logging(cfg: Config) -> None:
    log_file = cfg.log_dir / f"app-{datetime.now().strftime('%Y%m%d')}.log"
    handlers = [logging.FileHandler(log_file, encoding="utf-8")]
    if sys.stderr is not None and sys.stderr.isatty():
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )


def _tune_windows() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{APP_ID}.{VERSION}")
    except Exception:
        pass


def main() -> int:
    _tune_windows()
    cfg = Config()
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    _setup_logging(cfg)
    log = logging.getLogger("appmeeting.main")

    if "--selftest" in sys.argv:
        from appmeeting.selftest import run

        index = sys.argv.index("--selftest")
        audio = sys.argv[index + 1] if len(sys.argv) > index + 1 else None
        return run(audio)

    import tkinter as tk
    from tkinter import messagebox

    from appmeeting.ui.app import MeetingApp

    root = tk.Tk()
    try:
        MeetingApp(root, cfg)
    except Exception:
        log.exception("startup failed")
        messagebox.showerror(APP_NAME, "启动失败：\n" + traceback.format_exc()[-800:])
        return 1

    def report_callback_exception(exc_type, exc_value, exc_tb) -> None:
        log.error("unhandled UI error", exc_info=(exc_type, exc_value, exc_tb))
        messagebox.showerror(APP_NAME, f"出现错误：\n{exc_value}")

    root.report_callback_exception = report_callback_exception
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())