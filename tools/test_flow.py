"""End-to-end GUI flow test: record (system audio) -> stop -> transcribe -> minutes.

Uses the real RecordDialog / MeetingApp code paths with a Tk event loop, so it
catches wiring bugs that unit tests cannot.  Plays a short sample through the
speakers and records it back via WASAPI loopback.

Usage: python tools/test_flow.py [seconds]
Exit code 0 means the meeting reached status "ready" with a transcript.
"""

from __future__ import annotations

import json
import sys
import threading
import time
import winsound
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import tkinter as tk  # noqa: E402
from tkinter import messagebox  # noqa: E402

from appmeeting.config import Config  # noqa: E402
from appmeeting.ui.app import MeetingApp  # noqa: E402
from appmeeting.ui.record_dialog import RecordDialog  # noqa: E402

SAMPLE = ROOT / "_bench" / "meeting.wav"
SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 9.0
TITLE = "自动化流程测试"
MESSAGES: list[str] = []


def _install_messagebox_stubs() -> None:
    """The real messageboxes would block an unattended run."""

    def record(kind: str):
        def handler(title="", message="", *args, **kwargs):
            MESSAGES.append(f"{kind}:{title}:{message}"[:300])
            return True

        return handler

    messagebox.showerror = record("error")
    messagebox.showwarning = record("warning")
    messagebox.showinfo = record("info")
    messagebox.askyesno = record("askyesno")
    messagebox.askyesnocancel = record("askyesnocancel")


_install_messagebox_stubs()


def main() -> int:
    cfg = Config()
    cfg.set("audio_source", "system")
    cfg.set("live_preview", False)
    root = tk.Tk()
    app = MeetingApp(root, cfg)
    state: dict = {"dialog": None, "meeting_id": None, "done": False}

    def play() -> None:
        try:
            winsound.PlaySound(str(SAMPLE), winsound.SND_FILENAME | winsound.SND_ASYNC)
            time.sleep(SECONDS)
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception as exc:  # noqa: BLE001
            print("playback failed:", exc)

    def start() -> None:
        dialog = RecordDialog(app, lambda session: None)
        state["dialog"] = dialog
        dialog.title_var.set(TITLE)
        dialog.source_var.set("system")
        dialog._sync_devices()
        dialog.live_var.set(False)
        print(f"devices: mic={len(dialog.inputs)} loopback={len(dialog.loops)}")
        root.after(400, lambda: do_start(dialog))

    def do_start(dialog: RecordDialog) -> None:
        threading.Thread(target=play, name="play", daemon=True).start()
        dialog._start()
        if dialog.session is not None:
            state["meeting_id"] = dialog.session.meta["id"]
        root.after(int(SECONDS * 1000) + 800, lambda: do_stop(dialog))

    def do_stop(dialog: RecordDialog) -> None:
        if dialog.session is None:
            finish({"ok": False, "error": "recording never started", "messages": MESSAGES})
            return
        dialog._stop()
        root.after(1500, poll)

    def finish(report: dict) -> None:
        report.setdefault("messages", MESSAGES)
        (ROOT / "_bench" / "flow-result.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(report, ensure_ascii=False))
        state["done"] = True
        root.after(300, root.destroy)

    def poll(tries: int = 0) -> None:
        meeting_id = state["meeting_id"]
        meta = app.store.get(meeting_id) if meeting_id else None
        if meta and meta.get("status") in ("ready", "failed") and not state["done"]:
            data = app.store.load(meeting_id)
            segments = (data.get("transcript") or {}).get("segments") or []
            minutes = data.get("minutes") or {}
            finish({
                "ok": meta.get("status") == "ready" and len(segments) > 0,
                "status": meta.get("status"),
                "error": meta.get("error"),
                "segments": len(segments),
                "text": "".join(s.get("text", "") for s in segments)[:200],
                "summary": (minutes.get("summary") or "")[:120],
                "requirements": len(minutes.get("requirements") or []),
                "actions": len(minutes.get("actions") or []),
            })
            return
        if tries > 180:
            finish({"ok": False, "error": "timeout", "status": meta and meta.get("status")})
            return
        root.after(1000, lambda: poll(tries + 1))

    root.after(700, start)
    root.mainloop()
    result_path = ROOT / "_bench" / "flow-result.json"
    if not result_path.exists():
        print(json.dumps({"ok": False, "error": "no result", "messages": MESSAGES}, ensure_ascii=False))
        return 1
    result = json.loads(result_path.read_text(encoding="utf-8"))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())