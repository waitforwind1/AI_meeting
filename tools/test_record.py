"""Validate the capture pipeline: play audio, record via WASAPI loopback, transcribe.

Usage: python tools/test_record.py [source] [seconds]
    source: system | mic | both   (default system)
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

from appmeeting.asr import ASREngine  # noqa: E402
from appmeeting.audio import Recorder, mix_to_16k, wav_info  # noqa: E402
from appmeeting.config import Config  # noqa: E402


def main() -> int:
    source = sys.argv[1] if len(sys.argv) > 1 else "system"
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 7.0
    cfg = Config()
    workdir = ROOT / "_bench" / "record-test"
    workdir.mkdir(parents=True, exist_ok=True)
    for stale in workdir.glob("*.wav"):
        stale.unlink()

    samples = ROOT / "_bench" / "meeting.wav"
    print(f"recording source={source} for {seconds}s while playing {samples.name}")

    recorder = Recorder(workdir, source=source, mic_device=-1, loopback_device="")
    recorder.start()

    def play() -> None:
        try:
            winsound.PlaySound(str(samples), winsound.SND_FILENAME | winsound.SND_ASYNC)
            time.sleep(seconds)
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception as exc:  # noqa: BLE001
            print(f"playback failed: {exc}")

    threading.Thread(target=play, daemon=True).start()
    time.sleep(seconds)
    result = recorder.stop()
    print("captured:", {k: (str(v) if v else None) for k, v in result.items() if k != "sources"}, result["sources"])
    for key in ("mic", "sys"):
        if result.get(key):
            info = wav_info(result[key])
            print(f"  {key}: {info['rate']} Hz, {info['seconds']:.1f}s, peak file {Path(result[key]).stat().st_size} bytes")

    audio = workdir / "audio.wav"
    mix_to_16k(
        result.get("mic"), result.get("sys"), audio,
        mic_rate=int(result.get("mic_rate") or 16000), sys_rate=int(result.get("sys_rate") or 48000),
    )
    print(f"mixed -> {audio} ({wav_info(audio)['seconds']:.1f}s)")

    engine = ASREngine(cfg)
    engine.load("base")
    out = engine.transcribe_file(audio, language="zh", duration_hint=seconds)
    text = "".join(seg["text"] for seg in out["segments"])
    (workdir / "result.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"segments={len(out['segments'])}")
    print(text[:300])
    return 0 if out["segments"] else 1


if __name__ == "__main__":
    raise SystemExit(main())