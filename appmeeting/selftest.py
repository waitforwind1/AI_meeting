"""Headless self-test used to verify a packaged build end-to-end.

Run `AI会议纪要.exe --selftest` (or `python main.py --selftest`) and inspect
`data/selftest/result.json` + the log file.  Exit code 0 means the frozen app
can decode audio, run the model, extract minutes and write files.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

from .asr import ASREngine
from .config import ASSETS, Config, human_duration
from .minutes import analyze, to_markdown, to_plain_text
from .store import Store

log = logging.getLogger(__name__)


def _sample_audio() -> Path | None:
    candidate = ASSETS / "selftest.wav"
    if candidate.exists():
        return candidate
    for name in ("meeting.wav", "sample.wav"):
        path = Path.cwd() / name
        if path.exists():
            return path
    return None


def run(audio: str | None = None) -> int:
    cfg = Config()
    out_dir = cfg.data_dir / "selftest"
    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {"ok": False, "steps": [], "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}

    def step(name: str, detail: str = "") -> None:
        report["steps"].append({"step": name, "detail": detail})
        log.info("selftest %s %s", name, detail)

    try:
        step("config", f"data_dir={cfg.data_dir}")
        path = Path(audio) if audio else _sample_audio()
        if path is None or not path.exists():
            raise RuntimeError("找不到自测音频 assets/selftest.wav")
        step("audio", f"{path} ({path.stat().st_size} bytes)")

        size = str(cfg.get("model_size", "small"))
        engine = ASREngine(cfg)
        engine.load(size)
        step("model", size)

        t0 = time.time()
        result = engine.transcribe_file(path, language=str(cfg.get("language", "zh")), duration_hint=8.0)
        elapsed = time.time() - t0
        text = "".join(seg["text"] for seg in result["segments"])
        step("transcribe", f"{len(result['segments'])} 段 / {elapsed:.1f}s / {text[:40]}")
        if not result["segments"]:
            raise RuntimeError("转写没有产出任何片段")

        meta = {
            "title": "自测会议",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "duration": result.get("duration") or 8.0,
            "model": size,
        }
        minutes = analyze(result["segments"], meta)
        step("minutes", f"摘要 {len(minutes['summary'])} 字 / 需求 {len(minutes['requirements'])} / 待办 {len(minutes['actions'])}")

        store = Store(cfg)
        meeting_id = store.new("自测会议", source="mic", model=size)["id"]
        store.save_transcript(meeting_id, result)
        store.save_minutes(meeting_id, minutes)
        store.mark_ready(meeting_id, result.get("duration"))
        md = store.export(meeting_id, "md", out_dir / "minutes.md")
        step("store", f"{meeting_id} -> {md.name}")

        report.update(
            {
                "ok": True,
                "frozen": bool(getattr(sys, "frozen", False)),
                "model": size,
                "duration": human_duration(result.get("duration") or 0),
                "segments": result["segments"],
                "minutes": minutes,
                "markdown": to_plain_text(minutes, meta)[:800],
                "elapsed": round(elapsed, 1),
            }
        )
        (out_dir / "minutes.md").write_text(
            to_markdown(minutes, meta, True, result["segments"]), encoding="utf-8"
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("selftest failed")
        report["error"] = f"{type(exc).__name__}: {exc}"
        step("error", report["error"])
        return 1
    finally:
        report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        (out_dir / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"ok": report.get("ok"), "error": report.get("error")}, ensure_ascii=False))
    return 0