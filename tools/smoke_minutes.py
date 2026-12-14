"""Smoke test: build minutes from an existing transcript JSON (no audio needed)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from appmeeting.minutes import analyze, to_markdown, to_plain_text  # noqa: E402


def main() -> None:
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_bench" / "base_out.json"
    data = json.loads(source.read_text(encoding="utf-8"))
    segments = [
        {
            "start": float(seg.get("start", seg.get("s", 0))),
            "end": float(seg.get("end", seg.get("e", 0))),
            "text": seg.get("text", seg.get("t", "")),
            "speaker": seg.get("speaker", ""),
        }
        for seg in data.get("segments", [])
    ]
    data["segments"] = segments
    meta = {
        "title": "产品评审会议",
        "created_at": "2026-12-14T17:00:00",
        "duration": data.get("segments", [{}])[-1].get("e", 0),
        "model": data.get("model", "base"),
    }
    minutes = analyze(data["segments"], meta, roster=["张伟", "李娜", "王强"])
    out = ROOT / "_bench" / "minutes.json"
    out.write_text(json.dumps(minutes, ensure_ascii=False, indent=2), encoding="utf-8")
    (ROOT / "_bench" / "minutes.md").write_text(
        to_markdown(minutes, meta, True, data["segments"]), encoding="utf-8"
    )
    (ROOT / "_bench" / "minutes.txt").write_text(
        to_plain_text(minutes, meta, data["segments"]), encoding="utf-8"
    )
    print(f"wrote {out}")


if __name__ == "__main__":
    main()