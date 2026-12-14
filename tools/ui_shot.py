"""Launch the app on a specific screen for visual checks.

Usage: python tools/ui_shot.py [minutes|requirements|actions|transcript|record|settings|model|empty]
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import tkinter as tk  # noqa: E402

from appmeeting.config import Config  # noqa: E402
from appmeeting.ui.app import MeetingApp  # noqa: E402

SCREENS = {
    "minutes": 0,
    "requirements": 1,
    "actions": 2,
    "transcript": 3,
}


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else "minutes"
    cfg = Config()
    root = tk.Tk()
    app = MeetingApp(root, cfg)

    def setup() -> None:
        items = app.store.list()
        if target == "empty":
            app.show_empty()
            return
        if items:
            app.select_meeting(items[0]["id"])
            if target in SCREENS:
                app.detail._switch_tab(SCREENS[target], force=True)
        if target == "record":
            from appmeeting.ui.record_dialog import RecordDialog

            RecordDialog(app, lambda session: None)
        elif target == "settings":
            app.open_settings()
        elif target == "model":
            from appmeeting.ui.model_dialog import ModelDialog

            ModelDialog(app, "small")

    root.after(600, setup)
    root.mainloop()


if __name__ == "__main__":
    main()