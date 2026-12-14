"""Seed demo meetings so the UI can be inspected with realistic data."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from appmeeting.asr import ASREngine  # noqa: E402
from appmeeting.config import Config  # noqa: E402
from appmeeting.minutes import analyze  # noqa: E402
from appmeeting.store import Store  # noqa: E402


def main() -> None:
    cfg = Config()
    store = Store(cfg)
    source_audio = ROOT / "_bench" / "meeting.wav"
    if not source_audio.exists():
        raise SystemExit("请先生成 _bench/meeting.wav")

    existing = [m for m in store.list() if m.get("title") == "录音转译客户端 · 需求评审"]
    if existing:
        print(f"演示数据已存在：{existing[0]['id']}")
        return

    meta = store.new("录音转译客户端 · 需求评审", source="mic", model="small")
    audio = store.audio_path(meta["id"])
    shutil.copy2(source_audio, audio)
    meta = store.update(meta["id"], status="transcribing", duration=62.0, audio="audio.wav") or meta

    engine = ASREngine(cfg)
    engine.load("small")
    result = engine.transcribe_file(audio, language="zh", duration_hint=62.0)
    store.save_transcript(meta["id"], result)
    minutes = analyze(result["segments"], store.get(meta["id"]) or {}, ["张伟", "李娜", "王强"])
    store.save_minutes(meta["id"], minutes)
    store.mark_ready(meta["id"], result.get("duration"))
    print(f"已创建演示会议：{meta['id']}，{len(result['segments'])} 段")

    bench = ROOT / "_bench" / "base_out.json"
    if bench.exists():
        data = json.loads(bench.read_text(encoding="utf-8"))
        segments = [
            {
                "start": float(seg.get("start", seg.get("s", 0))),
                "end": float(seg.get("end", seg.get("e", 0))),
                "text": seg.get("text", seg.get("t", "")),
                "speaker": "",
            }
            for seg in data.get("segments", [])
        ]
        from appmeeting.textutil import normalize_text

        segments = [{**seg, "text": normalize_text(seg["text"])} for seg in segments]
        meta2 = store.new("产品周会 · 进度同步（示例）", source="both", model="base")
        store.save_transcript(meta2["id"], {"segments": segments, "language": "zh", "duration": 62.0, "model": "base",
                                            "text": "".join(s["text"] for s in segments)})
        minutes2 = analyze(segments, store.get(meta2["id"]) or {}, ["张伟", "李娜", "王强"])
        store.save_minutes(meta2["id"], minutes2)
        store.update(meta2["id"], status="ready", duration=62.0, ended_at="2026-12-14T17:05:00")
        print(f"已创建示例会议：{meta2['id']}")


if __name__ == "__main__":
    main()