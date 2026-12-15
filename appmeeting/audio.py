"""Audio capture: microphone, system-audio loopback, mixing and crash-safe WAV files."""

from __future__ import annotations

import logging
import math
import queue
import struct
import threading
import time
import wave
from pathlib import Path
from typing import Callable

import numpy as np

from .asr import SAMPLE_RATE, resample

log = logging.getLogger(__name__)

MIC_RATE = 16000
LOOPBACK_RATE = 48000
BLOCK = 1024


# ------------------------------------------------------------------ devices
def list_input_devices() -> list[dict]:
    """Microphone-capable input devices reported by PortAudio."""
    import sounddevice as sd

    devices: list[dict] = []
    try:
        default_in = sd.default.device[0]
    except Exception:
        default_in = None
    try:
        hostapis = sd.query_hostapis()
        raw = sd.query_devices()
        asio = [i for i, h in enumerate(hostapis) if "ASIO" in str(h.get("name", ""))]
        for index, info in enumerate(raw):
            if int(info.get("max_input_channels", 0) or 0) < 1:
                continue
            if info.get("hostapi") in asio:
                continue
            devices.append(
                {
                    "index": index,
                    "name": str(info.get("name", f"设备 {index}")),
                    "channels": int(info.get("max_input_channels", 1)),
                    "rate": int(info.get("default_samplerate", 48000) or 48000),
                    "default": index == default_in,
                }
            )
    except Exception as exc:  # noqa: BLE001
        log.warning("query_devices failed: %s", exc)
    return devices


def list_loopback_devices() -> list[dict]:
    """Speakers exposed as WASAPI loopback capture endpoints."""
    try:
        import soundcard as sc

        default_speaker = None
        try:
            default_speaker = sc.default_speaker().name
        except Exception:
            pass
        out: list[dict] = []
        for mic in sc.all_microphones(include_loopback=True):
            name = str(mic.name)
            if not getattr(mic, "isloopback", False):
                continue
            out.append({"name": name, "default": name == default_speaker})
        return out
    except Exception as exc:  # noqa: BLE001
        log.warning("loopback enumeration failed: %s", exc)
        return []


def default_loopback_name() -> str:
    for dev in list_loopback_devices():
        if dev["default"]:
            return dev["name"]
    return ""


def audio_available() -> bool:
    try:
        import sounddevice  # noqa: F401

        return bool(list_input_devices())
    except Exception:
        return False


# ---------------------------------------------------------------- wav writer
class StreamingWav:
    """Canonical PCM WAV writer that keeps the header valid while recording.

    `wave` only writes the final sizes on close, which loses a crashed
    recording; here the header is refreshed every couple of seconds so a
    process kill still leaves a playable file.
    """

    HEADER = 44

    def __init__(self, path: Path, rate: int, channels: int = 1, sampwidth: int = 2):
        self.path = Path(path)
        self.rate = int(rate)
        self.channels = int(channels)
        self.sampwidth = int(sampwidth)
        self.frames = 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "wb")
        self._last_flush = time.time()
        self._write_header()

    # ---------------------------------------------------------------- core
    def _write_header(self) -> None:
        data_bytes = self.frames * self.channels * self.sampwidth
        byte_rate = self.rate * self.channels * self.sampwidth
        block_align = self.channels * self.sampwidth
        header = b"RIFF" + struct.pack("<I", 36 + data_bytes) + b"WAVE"
        header += b"fmt " + struct.pack("<IHHIIHH", 16, 1, self.channels, self.rate, byte_rate, block_align, self.sampwidth * 8)
        header += b"data" + struct.pack("<I", data_bytes)
        self._fh.seek(0)
        self._fh.write(header)
        self._fh.seek(self.HEADER + data_bytes)

    def write(self, samples: np.ndarray) -> None:
        if samples is None or len(samples) == 0:
            return
        payload = np.ascontiguousarray(samples, dtype="<i2").tobytes()
        self._fh.write(payload)
        self.frames += len(payload) // (self.channels * self.sampwidth)
        now = time.time()
        if now - self._last_flush > 2.0:
            self._last_flush = now
            self._write_header()

    def close(self) -> None:
        try:
            self._write_header()
            self._fh.flush()
            self._fh.close()
        except Exception:
            pass

    def __enter__(self) -> "StreamingWav":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def repair_wav(path: str | Path) -> bool:
    """Fix the RIFF/data sizes of a canonical PCM wav that was not closed."""
    path = Path(path)
    if not path.exists() or path.stat().st_size < StreamingWav.HEADER:
        return False
    try:
        with open(path, "r+b") as fh:
            fh.seek(0)
            head = fh.read(StreamingWav.HEADER)
            if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
                return False
            channels = struct.unpack("<H", head[22:24])[0]
            rate = struct.unpack("<I", head[24:28])[0]
            sampwidth = struct.unpack("<H", head[34:36])[0]
            if not channels or not rate or not sampwidth:
                return False
            audio_bytes = path.stat().st_size - StreamingWav.HEADER
            frames = audio_bytes // (channels * sampwidth)
            data_bytes = frames * channels * sampwidth
            fh.seek(4)
            fh.write(struct.pack("<I", 36 + data_bytes))
            fh.seek(40)
            fh.write(struct.pack("<I", data_bytes))
        return True
    except Exception:
        return False


def wav_info(path: str | Path) -> dict:
    try:
        with wave.open(str(path), "rb") as handle:
            return {
                "rate": handle.getframerate(),
                "channels": handle.getnchannels(),
                "frames": handle.getnframes(),
                "seconds": handle.getnframes() / float(handle.getframerate() or 1),
            }
    except Exception:
        return {"rate": 0, "channels": 0, "frames": 0, "seconds": 0.0}


# ------------------------------------------------------------------ recorder
class Recorder:
    """Records microphone and/or system loopback into raw wav files."""

    def __init__(
        self,
        workdir: Path,
        source: str = "mic",
        mic_device: int = -1,
        loopback_device: str = "",
        on_error: Callable[[str], None] | None = None,
    ):
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.source = source
        self.mic_device = mic_device
        self.loopback_device = loopback_device
        self.on_error = on_error

        self.mic_path = self.workdir / "source_mic.wav"
        self.sys_path = self.workdir / "source_sys.wav"
        self.mic_rate = MIC_RATE
        self.sys_rate = LOOPBACK_RATE

        self._stop = threading.Event()
        self._pause = threading.Event()
        self._threads: list[threading.Thread] = []
        self._queue: queue.Queue = queue.Queue()
        self._level = 0.0
        self._level_lock = threading.Lock()
        self._preview_lock = threading.Lock()
        self._preview: list[np.ndarray] = []
        self._preview_start = 0.0
        self._started_at = 0.0
        self._paused_total = 0.0
        self._pause_started = 0.0
        self.started_sources: list[str] = []

    # -------------------------------------------------------------- control
    def start(self) -> None:
        self._stop.clear()
        self._pause.clear()
        self._started_at = time.time()
        if self.source in ("mic", "both"):
            self._start_mic()
        if self.source in ("system", "both"):
            self._start_loopback()
        if not self.started_sources:
            raise RuntimeError("没有可用的音频输入：请检查设备选择与系统权限。")
        self._threads.append(threading.Thread(target=self._writer_worker, name="wav-writer", daemon=True))
        if "system" in self.started_sources:
            self._threads.append(threading.Thread(target=self._loopback_worker, name="loopback", daemon=True))
        for thread in self._threads:
            thread.start()

    def _start_mic(self) -> None:
        import sounddevice as sd

        device = None if int(self.mic_device) < 0 else int(self.mic_device)
        stream = None
        last_error: Exception | None = None
        for rate in (MIC_RATE, 48000, 44100):
            try:
                stream = sd.InputStream(
                    device=device,
                    channels=1,
                    samplerate=rate,
                    dtype="float32",
                    blocksize=BLOCK,
                    callback=self._mic_callback,
                )
                stream.start()
                self.mic_rate = rate
                break
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                stream = None
        if stream is None:
            raise RuntimeError(f"无法打开麦克风：{last_error}")
        self._mic_stream = stream
        self.started_sources.append("mic")

    def _mic_callback(self, indata, frames, time_info, status) -> None:  # noqa: ANN001
        if status:
            log.debug("mic status: %s", status)
        if self._stop.is_set() or self._pause.is_set():
            return
        samples = np.asarray(indata, dtype=np.float32).reshape(-1)
        self._update_level(samples)
        self._queue.put(("mic", samples))

    def _start_loopback(self) -> None:
        import soundcard as sc

        name = self.loopback_device or default_loopback_name()
        if not name:
            raise RuntimeError("未找到系统声音回环设备（需要 Windows 10/11 与已启用的扬声器）")
        mic = sc.get_microphone(id=name, include_loopback=True)
        self._loopback = mic
        self.started_sources.append("system")

    def _loopback_worker(self) -> None:
        block = int(LOOPBACK_RATE * 0.1)
        try:
            with self._loopback.recorder(samplerate=LOOPBACK_RATE, channels=2) as rec:
                while not self._stop.is_set():
                    if self._pause.is_set():
                        time.sleep(0.05)
                        continue
                    data = rec.record(numframes=block)
                    if data is None or len(data) == 0:
                        continue
                    samples = np.asarray(data, dtype=np.float32)
                    if samples.ndim > 1:
                        samples = samples.mean(axis=1)
                    self._update_level(samples)
                    self._queue.put(("sys", samples))
        except Exception as exc:  # noqa: BLE001
            log.warning("loopback stopped: %s", exc)
            if self.on_error:
                self.on_error(f"系统声音采集已停止：{exc}")

    def _writer_worker(self) -> None:
        writers: dict[str, StreamingWav] = {}
        while not self._stop.is_set() or not self._queue.empty():
            try:
                kind, samples = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            writer = writers.get(kind)
            if writer is None:
                try:
                    if kind == "mic":
                        writer = StreamingWav(self.mic_path, self.mic_rate, 1)
                    elif kind == "sys":
                        writer = StreamingWav(self.sys_path, LOOPBACK_RATE, 1)
                    else:
                        continue
                except OSError as exc:
                    log.warning("cannot open %s track: %s", kind, exc)
                    continue
                writers[kind] = writer
            if samples.dtype.kind == "f":
                payload = (samples * 32767.0).astype(np.int16)
            else:
                payload = samples.astype(np.int16)
            writer.write(payload)
            if kind == "mic":
                preview = samples if samples.dtype.kind == "f" else samples.astype(np.float32) / 32768.0
                if self.mic_rate != SAMPLE_RATE:
                    preview = resample(preview, self.mic_rate, SAMPLE_RATE)
                with self._preview_lock:
                    self._preview.append(np.ascontiguousarray(preview, dtype=np.float32))
        for writer in writers.values():
            writer.close()

    def pause(self) -> None:
        if not self._pause.is_set():
            self._pause_started = time.time()
            self._pause.set()

    def resume(self) -> None:
        if self._pause.is_set():
            self._paused_total += time.time() - self._pause_started
            self._pause.clear()

    @property
    def paused(self) -> bool:
        return self._pause.is_set()

    @property
    def elapsed(self) -> float:
        if not self._started_at:
            return 0.0
        total = time.time() - self._started_at - self._paused_total
        if self._pause.is_set():
            total -= time.time() - self._pause_started
        return max(0.0, total)

    def level(self) -> float:
        with self._level_lock:
            return self._level

    def take_preview(self, overlap: float = 0.6) -> tuple[np.ndarray | None, float]:
        """Return (16 kHz samples since last call, start offset in seconds)."""
        with self._preview_lock:
            if not self._preview:
                return None, self._preview_start
            data = np.concatenate(self._preview)
            self._preview.clear()
        offset = self._preview_start
        keep = int(overlap * SAMPLE_RATE)
        if len(data) > keep > 0:
            tail = data[-keep:]
            with self._preview_lock:
                if not self._preview:
                    self._preview.append(tail.copy())
            self._preview_start += (len(data) - keep) / SAMPLE_RATE
        else:
            self._preview_start += len(data) / SAMPLE_RATE
        return data, offset

    def _update_level(self, samples: np.ndarray) -> None:
        if samples.size == 0:
            return
        rms = float(np.sqrt(np.mean(np.square(samples), dtype=np.float64) + 1e-12))
        dbfs = 20.0 * math.log10(max(rms, 1e-6))
        # map -60..0 dBFS to 0..1
        value = max(0.0, min(1.0, (dbfs + 60.0) / 60.0))
        with self._level_lock:
            self._level = max(value, self._level * 0.75)

    # ----------------------------------------------------------------- stop
    def stop(self) -> dict:
        self._stop.set()
        try:
            if getattr(self, "_mic_stream", None) is not None:
                self._mic_stream.stop()
                self._mic_stream.close()
                self._mic_stream = None
        except Exception:
            pass
        for thread in self._threads:
            thread.join(timeout=5.0)
        for path in (self.mic_path, self.sys_path):
            if path.exists():
                repair_wav(path)
        return {
            "mic": self.mic_path if self.mic_path.exists() else None,
            "sys": self.sys_path if self.sys_path.exists() else None,
            "mic_rate": self.mic_rate,
            "sys_rate": self.sys_rate,
            "sources": list(self.started_sources),
        }



def mix_to_16k(
    mic_path: Path | None,
    sys_path: Path | None,
    out_path: Path,
    mic_rate: int = MIC_RATE,
    sys_rate: int = LOOPBACK_RATE,
    sys_gain: float = 0.9,
) -> dict:
    """Mix the recorded tracks into a single 16 kHz mono wav used by the ASR."""
    tracks: list[np.ndarray] = []
    if mic_path and Path(mic_path).exists():
        data = read_wav_mono(mic_path)
        tracks.append(resample(data, mic_rate, SAMPLE_RATE))
    if sys_path and Path(sys_path).exists():
        data = read_wav_mono(sys_path)
        data = resample(data, sys_rate, SAMPLE_RATE)
        tracks.append(data * sys_gain)
    if not tracks:
        raise RuntimeError("没有可用的录音数据")
    length = max(len(t) for t in tracks)
    mixed = np.zeros(length, dtype=np.float32)
    for track in tracks:
        mixed[: len(track)] += track
    peak = float(np.max(np.abs(mixed)) if mixed.size else 0.0)
    if peak > 0.98:
        mixed = mixed * (0.98 / peak)
    write_wav_int16(out_path, mixed, SAMPLE_RATE)
    return {"seconds": length / SAMPLE_RATE, "peak": peak, "tracks": len(tracks)}


def read_wav_mono(path: str | Path) -> np.ndarray:
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        frames = handle.readframes(handle.getnframes())
    if width != 2:
        raise ValueError(f"unsupported sample width {width}")
    data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return np.ascontiguousarray(data, dtype=np.float32)


def write_wav_int16(path: str | Path, samples: np.ndarray, rate: int = SAMPLE_RATE) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = np.ascontiguousarray(np.clip(samples, -1.0, 1.0) * 32767.0, dtype="<i2")
    with StreamingWav(path, rate, 1) as writer:
        writer.write(payload)


