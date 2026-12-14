"""One live recording session: capture, model warm-up and live captions."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

from ..asr import SAMPLE_RATE
from ..audio import Recorder, mix_to_16k, wav_info

log = logging.getLogger(__name__)


class RecordingSession:
    def __init__(
        self,
        app,
        meta: dict,
        options: dict,
        on_status: Callable[[str], None] | None = None,
        on_preview: Callable[[list[dict]], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ):
        self.app = app
        self.cfg = app.cfg
        self.store = app.store
        self.meta = meta
        self.options = options
        self.on_status = on_status or (lambda _m: None)
        self.on_preview = on_preview or (lambda _s: None)
        self.on_error = on_error or (lambda _m: None)

        self.workdir = self.store.dir(meta["id"])
        self.recorder: Recorder | None = None
        self.duration = 0.0
        self.started_sources: list[str] = []
        self._stop = threading.Event()
        self._model_ready = threading.Event()
        self._live_thread: threading.Thread | None = None
        self._model_thread: threading.Thread | None = None
        self._error = ""

    # ------------------------------------------------------------------ state
    @property
    def recording(self) -> bool:
        return self.recorder is not None and not self._stop.is_set()

    @property
    def paused(self) -> bool:
        return bool(self.recorder and self.recorder.paused)

    def elapsed(self) -> float:
        return self.recorder.elapsed if self.recorder else self.duration

    def level(self) -> float:
        return self.recorder.level() if self.recorder else 0.0

    # ------------------------------------------------------------------ start
    def start(self) -> None:
        source = str(self.options.get("source") or self.cfg.get("audio_source", "mic"))
        self.recorder = Recorder(
            self.workdir,
            source=source,
            mic_device=int(self.options.get("mic_device", self.cfg.get("mic_device", -1))),
            loopback_device=str(self.options.get("loopback_device", self.cfg.get("loopback_device", ""))),
            on_error=lambda msg: self._dispatch(self.on_error, msg),
        )
        try:
            self.recorder.start()
        except Exception as exc:  # noqa: BLE001
            self.recorder = None
            raise RuntimeError(str(exc)) from exc
        self.started_sources = list(self.recorder.started_sources)
        self.store.update(
            self.meta["id"],
            source="both" if len(self.started_sources) > 1 else self.started_sources[0],
            has_system_audio="system" in self.started_sources,
        )
        self.on_status("正在加载语音模型…")
        self._model_thread = threading.Thread(target=self._prepare_model, name="model-load", daemon=True)
        self._model_thread.start()
        if bool(self.options.get("live", True)) and "mic" in self.started_sources:
            self._live_thread = threading.Thread(target=self._live_loop, name="live-asr", daemon=True)
            self._live_thread.start()

    def _prepare_model(self) -> None:
        try:
            self.app.asr.load(str(self.cfg.get("model_size", "small")),
                              log_cb=lambda m: self._dispatch(self.on_status, m))
            self._model_ready.set()
            self._dispatch(self.on_status, "模型已就绪，正在录音")
        except Exception as exc:  # noqa: BLE001
            log.warning("model load failed: %s", exc)
            self._dispatch(self.on_status, "模型加载失败，录音仍会保存")

    def _live_loop(self) -> None:
        language = str(self.cfg.get("language", "zh"))
        prompt = str(self.cfg.get("initial_prompt", ""))
        hotwords = str(self.options.get("hotwords") or "") or None
        while not self._stop.is_set():
            if not self._model_ready.wait(timeout=0.5):
                continue
            if self.paused:
                time.sleep(0.5)
                continue
            data, offset = self.recorder.take_preview() if self.recorder else (None, 0.0)
            if data is None or len(data) < int(SAMPLE_RATE * 1.2):
                time.sleep(1.2)
                continue
            if float(np.max(np.abs(data))) < 0.004:
                continue
            try:
                segments = self.app.asr.transcribe_chunk(
                    data, language=language, initial_prompt=prompt, hotwords=hotwords
                )
            except Exception as exc:  # noqa: BLE001
                log.debug("live chunk failed: %s", exc)
                time.sleep(1.0)
                continue
            adjusted = []
            for seg in segments:
                start = seg["start"] + offset
                if start < offset + 0.35:
                    continue
                adjusted.append({**seg, "start": round(start, 2), "end": round(seg["end"] + offset, 2)})
            if adjusted:
                self._dispatch(self.on_preview, adjusted)

    # ------------------------------------------------------------------ pause
    def pause(self) -> None:
        if self.recorder:
            self.recorder.pause()

    def resume(self) -> None:
        if self.recorder:
            self.recorder.resume()

    # ------------------------------------------------------------------- stop
    def stop(self) -> tuple[Path, float]:
        """Stop capture, mix tracks into audio.wav and return (path, seconds)."""
        self._stop.set()
        if self._live_thread is not None:
            self._live_thread.join(timeout=5.0)
        if self.recorder is None:
            raise RuntimeError("录音尚未开始")
        result = self.recorder.stop()
        mic = result.get("mic")
        sys_track = result.get("sys")
        audio_path = self.workdir / "audio.wav"
        mix_to_16k(
            mic if mic else None,
            sys_track if sys_track else None,
            audio_path,
            mic_rate=int(result.get("mic_rate") or 16000),
            sys_rate=int(result.get("sys_rate") or 48000),
        )
        info = wav_info(audio_path)
        self.duration = float(info.get("seconds") or 0.0)
        self.recorder = None
        if not bool(self.cfg.get("keep_sources")):
            for source in (mic, sys_track):
                try:
                    if source:
                        Path(source).unlink(missing_ok=True)
                except OSError:
                    pass
        return audio_path, self.duration

    def stop_and_keep(self) -> tuple[Path, float]:
        return self.stop()

    # ----------------------------------------------------------------- helper
    def _dispatch(self, callback: Callable, value) -> None:
        try:
            self.app.root.after(0, lambda: callback(value))
        except Exception:
            pass

    def close(self) -> None:
        self._stop.set()