"""Tests for storage, WAV handling and crash recovery."""

from __future__ import annotations

import json
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from appmeeting.audio import StreamingWav, read_wav_mono, repair_wav, wav_info  # noqa: E402
from appmeeting.config import Config  # noqa: E402
from appmeeting.minutes import analyze  # noqa: E402
from appmeeting.store import Store  # noqa: E402


class WavTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_streaming_wav_roundtrip(self):
        path = self.tmp / "a.wav"
        samples = (np.sin(np.linspace(0, 100, 16000)) * 0.5 * 32767).astype(np.int16)
        with StreamingWav(path, 16000, 1) as writer:
            writer.write(samples)
        info = wav_info(path)
        self.assertEqual(info["rate"], 16000)
        self.assertAlmostEqual(info["seconds"], 1.0, places=2)
        data = read_wav_mono(path)
        self.assertEqual(len(data), 16000)
        self.assertGreater(float(np.max(np.abs(data))), 0.4)

    def test_repair_broken_header(self):
        path = self.tmp / "broken.wav"
        with StreamingWav(path, 16000, 1) as writer:
            writer.write(np.zeros(8000, dtype=np.int16))
        raw = path.read_bytes()
        broken = raw[:4] + struct.pack("<I", 0) + raw[8:40] + struct.pack("<I", 0) + raw[44:]
        path.write_bytes(broken)
        self.assertAlmostEqual(wav_info(path)["seconds"], 0.0, places=2)
        self.assertTrue(repair_wav(path))
        self.assertAlmostEqual(wav_info(path)["seconds"], 0.5, places=2)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = Config(self.tmp)
        self.cfg.set("data_dir", str(self.tmp))
        self.store = Store(self.cfg)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _demo(self, title="周会"):
        meta = self.store.new(title, source="mic", model="small")
        segments = [
            {"start": 0.0, "end": 4.0, "text": "大家好，今天同步一下进度。"},
            {"start": 4.0, "end": 9.0, "text": "张伟说，导出功能本周五之前完成。"},
            {"start": 9.0, "end": 14.0, "text": "最后我们决定，下周一开始灰度发布。"},
        ]
        self.store.save_transcript(meta["id"], {"segments": segments, "language": "zh", "duration": 14, "model": "small",
                                                "text": "".join(s["text"] for s in segments)})
        minutes = analyze(segments, meta)
        self.store.save_minutes(meta["id"], minutes)
        self.store.mark_ready(meta["id"], 14.0)
        path = self.store.audio_path(meta["id"])
        with StreamingWav(path, 16000, 1) as writer:
            writer.write(np.zeros(16000, dtype=np.int16))
        return meta["id"]

    def test_create_list_search(self):
        meeting_id = self._demo("产品周会")
        items = self.store.list()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["status"], "ready")
        self.assertEqual(items[0]["title"], "产品周会")
        self.assertEqual(len(self.store.list("导出")), 1)  # matches transcript text
        self.assertEqual(len(self.store.list("不存在的关键词")), 0)

    def test_save_minutes_updates_meta(self):
        meeting_id = self._demo()
        meta = self.store.get(meeting_id)
        self.assertGreater(meta["action_count"], 0)
        self.assertTrue(meta["summary"])

    def test_export_markdown_and_html(self):
        meeting_id = self._demo()
        md = self.store.export(meeting_id, "md", self.tmp / "out" / "a.md")
        text = md.read_text(encoding="utf-8")
        self.assertIn("## 待办事项", text)
        html = self.store.export(meeting_id, "html", self.tmp / "out" / "a.html")
        self.assertIn("<table>", html.read_text(encoding="utf-8"))
        txt = self.store.export(meeting_id, "txt", self.tmp / "out" / "a.txt")
        self.assertIn("【会议决议】", txt.read_text(encoding="utf-8"))

    def test_delete_moves_to_trash(self):
        meeting_id = self._demo()
        self.store.delete(meeting_id)
        self.assertIsNone(self.store.get(meeting_id))
        self.assertTrue(any(self.store.trash_dir.iterdir()))

    def test_recover_interrupted_recording(self):
        meeting_id = self._demo()
        self.store.update(meeting_id, status="recording")
        self.store.audio_path(meeting_id).unlink()
        # leave a raw source track behind, as a crashed recorder would
        source = self.store.dir(meeting_id) / "source_mic.wav"
        with StreamingWav(source, 16000, 1) as writer:
            writer.write(np.zeros(32000, dtype=np.int16))
        recovered = self.store.recover()
        self.assertIn(meeting_id, recovered)
        self.assertTrue(self.store.audio_path(meeting_id).exists())
        self.assertEqual(self.store.get(meeting_id)["status"], "interrupted")

    def test_suggested_name_is_safe(self):
        meeting_id = self._demo('例会/评审: "第一版"')
        name = self.store.suggested_name(meeting_id, "md")
        self.assertTrue(name.endswith(".md"))
        for bad in '\\/:*?"<>|':
            self.assertNotIn(bad, name)


if __name__ == "__main__":
    unittest.main()