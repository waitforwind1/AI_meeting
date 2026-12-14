"""Offline speech recognition on top of faster-whisper (CTranslate2 Whisper)."""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Callable

import numpy as np

from .config import Config
from .models import ModelDownloader
from .textutil import apply_glossary, normalize_text

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000

# Classic Whisper hallucinations on silence / music, dropped after decoding.
HALLUCINATIONS = {
    "谢谢观看", "谢谢大家观看", "请不吝点赞", "请不吝点赞，订阅，转发，打赏，支持明镜与点点栏目",
    "字幕由", "字幕志愿者", "翻译由", "edited by", "thanks for watching", "thank you for watching",
    "subscribe", "amara.org", "www.", "请订阅", "点赞订阅",
}


class ModelMissingError(RuntimeError):
    def __init__(self, size: str):
        super().__init__(f"语音模型 {size} 尚未下载")
        self.size = size


class ASREngine:
    """Loads one model at a time and transcribes audio (thread-safe)."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._model = None
        self._loaded_size: str | None = None
        self._lock = threading.RLock()
        self._download = ModelDownloader(cfg)

    # ------------------------------------------------------------- loading
    @property
    def loaded_size(self) -> str | None:
        return self._loaded_size

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def model_path(self, size: str) -> Path:
        return self._download.model_dir(size)

    def is_available(self, size: str) -> bool:
        return self._download.is_ready(size)

    def load(self, size: str | None = None, model_path: str | Path | None = None, log_cb=None) -> None:
        size = size or str(self.cfg.get("model_size", "small"))
        path = Path(model_path) if model_path else self.model_path(size)
        with self._lock:
            if self._model is not None and self._loaded_size == size and not model_path:
                return
            if not path.exists():
                raise ModelMissingError(size)
            from faster_whisper import WhisperModel

            threads = max(2, min(8, (os.cpu_count() or 4) - 1))
            if log_cb:
                log_cb(f"加载模型 {size}（{threads} 线程）…")
            self._model = WhisperModel(
                str(path),
                device="cpu",
                compute_type="int8",
                cpu_threads=threads,
            )
            self._loaded_size = size

    def unload(self) -> None:
        with self._lock:
            self._model = None
            self._loaded_size = None

    # ---------------------------------------------------------- transcribe
    def transcribe_file(
        self,
        audio: str | Path | np.ndarray,
        language: str | None = None,
        initial_prompt: str | None = None,
        hotwords: str | None = None,
        beam_size: int | None = None,
        vad: bool | None = None,
        progress: Callable[[float], None] | None = None,
        cancelled: threading.Event | None = None,
        duration_hint: float | None = None,
    ) -> dict:
        """Transcribe a wav file or a 16 kHz float32 numpy buffer."""
        language = language or str(self.cfg.get("language", "zh"))
        if language in ("auto", "", None):
            language = None
        initial_prompt = initial_prompt if initial_prompt is not None else str(self.cfg.get("initial_prompt", ""))
        beam_size = int(beam_size if beam_size is not None else self.cfg.get("beam_size", 5))
        if vad is None:
            vad = bool(self.cfg.get("vad", True))

        if isinstance(audio, np.ndarray):
            duration = duration_hint or (len(audio) / SAMPLE_RATE)
        else:
            duration = duration_hint or _wav_duration(audio)

        with self._lock:
            if self._model is None:
                self.load(log_cb=None)
            model = self._model
            segments, info = model.transcribe(
                audio,
                language=language,
                task="transcribe",
                beam_size=beam_size,
                vad_filter=vad,
                vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 250} if vad else None,
                initial_prompt=initial_prompt or None,
                hotwords=hotwords or None,
                condition_on_previous_text=beam_size > 1,
                no_speech_threshold=0.6,
                log_prob_threshold=-1.0,
                temperature=[0.0, 0.2, 0.4],
            )
            collected: list[dict] = []
            detected = getattr(info, "language", None) or (language or "zh")
            try:
                for seg in segments:
                    if cancelled is not None and cancelled.is_set():
                        break
                    text = normalize_text(seg.text or "")
                    text = apply_glossary(text, str(self.cfg.get("glossary", "")))
                    if _keep_segment(text, seg):
                        collected.append(
                            {
                                "start": round(float(seg.start), 3),
                                "end": round(float(seg.end), 3),
                                "text": text,
                                "speaker": "",
                            }
                        )
                    if progress and duration:
                        progress(min(1.0, float(seg.end) / duration))
            except Exception as exc:  # decoding errors should not kill the meeting
                log.warning("transcribe interrupted: %s", exc)
                if not collected:
                    raise

        if progress:
            progress(1.0)
        return {
            "segments": collected,
            "language": detected,
            "duration": round(duration or (collected[-1]["end"] if collected else 0.0), 2),
            "model": self._loaded_size or "",
            "text": full_text(collected),
        }

    def transcribe_chunk(
        self,
        audio: np.ndarray,
        language: str | None = None,
        initial_prompt: str | None = None,
        hotwords: str | None = None,
    ) -> list[dict]:
        """Fast greedy transcription used for the live preview stream."""
        result = self.transcribe_file(
            audio,
            language=language,
            initial_prompt=initial_prompt,
            hotwords=hotwords,
            beam_size=1,
            vad=False,
        )
        return result["segments"]


def _keep_segment(text: str, seg) -> bool:
    if not text:
        return False
    stripped = text.strip("，。！？、；： ")
    if len(stripped) <= 1:
        return False
    if stripped.lower() in HALLUCINATIONS:
        return False
    if any(h in stripped.lower() for h in ("请不吝", "字幕由", "订阅", "amara.org", "明镜与点点")):
        return False
    no_speech = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
    logprob = float(getattr(seg, "avg_logprob", 0.0) or 0.0)
    if no_speech > 0.75 and logprob < -0.7:
        return False
    return True


def full_text(segments: list[dict]) -> str:
    parts: list[str] = []
    for seg in segments:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        if text[-1] not in "。！？，、；：":
            text += "。"
        parts.append(text)
    return "".join(parts)


def _wav_duration(path: str | Path) -> float:
    try:
        import wave

        with wave.open(str(path), "rb") as handle:
            return handle.getnframes() / float(handle.getframerate() or SAMPLE_RATE)
    except Exception:
        return 0.0


def load_audio_16k(path: str | Path) -> np.ndarray:
    """Read PCM wav into a 16 kHz mono float32 array (no ffmpeg required)."""
    import wave

    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())
    if width == 2:
        data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 1:
        data = (np.frombuffer(frames, dtype="<u1").astype(np.float32) - 128.0) / 128.0
    elif width == 4:
        data = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"unsupported sample width: {width}")
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    if rate != SAMPLE_RATE:
        data = resample(data, rate, SAMPLE_RATE)
    return np.ascontiguousarray(data, dtype=np.float32)


def resample(data: np.ndarray, src_rate: int, dst_rate: int = SAMPLE_RATE) -> np.ndarray:
    if src_rate == dst_rate or data.size == 0:
        return data.astype(np.float32, copy=False)
    n_out = int(round(data.size * dst_rate / float(src_rate)))
    if n_out <= 0:
        return np.zeros(0, dtype=np.float32)
    src_idx = np.linspace(0.0, data.size - 1, num=n_out, dtype=np.float64)
    return np.interp(src_idx, np.arange(data.size, dtype=np.float64), data).astype(np.float32)