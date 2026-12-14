"""Unit tests for the local minutes analyser."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from appmeeting.minutes import (  # noqa: E402
    analyze,
    build_sentences,
    merge_minutes,
    normalize_minutes,
    to_markdown,
    to_plain_text,
)

SEGMENTS = [
    {"start": 0.0, "end": 5.0, "text": "大家好，我们现在开始今天的产品评审会议。"},
    {"start": 5.0, "end": 12.0, "text": "张伟说，目前我们已经完成了录音和离线转写的核心功能，测试准确率大概百分之九十。"},
    {"start": 12.0, "end": 20.0, "text": "李娜说，我建议在纪要页面增加待办事项的负责人和截止时间，这样会后跟进更方便。"},
    {"start": 20.0, "end": 26.0, "text": "张伟说，可以，这个需求我们下周三之前完成。"},
    {"start": 26.0, "end": 33.0, "text": "王强说，还需要支持导出成 Word 和 Markdown，另外数据必须保存在本地，不能上传到云端。"},
    {"start": 33.0, "end": 41.0, "text": "最后我们决定，第一版在本月底上线，由张伟负责整体进度，李娜负责界面设计，王强负责测试。"},
]

META = {"title": "产品评审会议", "created_at": "2026-12-14T10:00:00", "duration": 41.0}


class MinutesTests(unittest.TestCase):
    def setUp(self):
        self.minutes = analyze(SEGMENTS, META, ["张伟", "李娜", "王强"])

    def test_summary_not_empty(self):
        self.assertTrue(self.minutes["summary"])
        self.assertLess(len(self.minutes["summary"]), 900)

    def test_participants_detected(self):
        self.assertIn("张伟", self.minutes["participants"])

    def test_speakers_have_ratio(self):
        speakers = self.minutes["speakers"]
        self.assertTrue(speakers)
        for speaker in speakers:
            self.assertGreater(speaker["seconds"], 0)
            self.assertLessEqual(speaker["ratio"], 1.0)

    def test_decisions(self):
        texts = [d["text"] for d in self.minutes["decisions"]]
        self.assertTrue(any("月底上线" in t for t in texts), texts)

    def test_requirements_filter_reports(self):
        texts = [r["text"] for r in self.minutes["requirements"]]
        self.assertFalse(any("测试准确率" in t for t in texts), texts)
        self.assertTrue(any("不能上传到云端" in t for t in texts), texts)
        for item in self.minutes["requirements"]:
            self.assertIn(item["priority"], ("高", "中", "低"))
            self.assertTrue(item["id"].startswith("R"))

    def test_actions_have_owner_or_due(self):
        self.assertTrue(self.minutes["actions"])
        for item in self.minutes["actions"]:
            self.assertTrue(item["owner"] or item["due"])
            self.assertIn("done", item)

    def test_topic_span(self):
        self.assertTrue(self.minutes["topics"])
        for topic in self.minutes["topics"]:
            self.assertLessEqual(topic["start"], topic["end"])

    def test_build_sentences_extracts_speaker(self):
        sentences = build_sentences(SEGMENTS)
        speakers = {s["speaker"] for s in sentences if s["speaker"]}
        self.assertIn("张伟", speakers)
        # the "张伟说，" prefix must not remain in the sentence text
        self.assertFalse(any(s["text"].startswith("张伟说") for s in sentences))

    def test_duplicate_segments_collapse(self):
        repeated = SEGMENTS + [dict(SEGMENTS[1])]
        sentences = build_sentences(repeated)
        self.assertEqual(sum(1 for s in sentences if "核心功能" in s["text"]), 1)

    def test_export_formats(self):
        md = to_markdown(self.minutes, META, True, SEGMENTS)
        self.assertIn("# 产品评审会议", md)
        self.assertIn("## 需求与约束", md)
        self.assertIn("## 逐字稿", md)
        txt = to_plain_text(self.minutes, META, SEGMENTS)
        self.assertIn("【会议摘要】", txt)

    def test_normalize_llm_payload(self):
        data = {
            "summary": "会议确定了第一版范围。",
            "decisions": ["第一版本月底上线"],
            "requirements": [{"text": "支持导出 Word", "kind": "功能", "owner": "张伟", "due": "下周三", "priority": "高"}],
            "actions": [{"task": "完成导出功能", "owner": "张伟", "due": "下周三"}],
            "unknown_field": "ignored",
        }
        minutes = normalize_minutes(data)
        self.assertEqual(minutes["requirements"][0]["id"], "R1")
        self.assertEqual(minutes["actions"][0]["task"], "完成导出功能")
        self.assertFalse(minutes["actions"][0]["done"])
        self.assertEqual(minutes["generated_by"], "llm")

    def test_merge_prefers_llm(self):
        refined = normalize_minutes({"summary": "AI 摘要"})
        merged = merge_minutes(self.minutes, refined)
        self.assertEqual(merged["summary"], "AI 摘要")
        self.assertEqual(merged["generated_by"], "llm")

    def test_empty_transcript(self):
        minutes = analyze([], META)
        self.assertEqual(minutes["actions"], [])
        self.assertEqual(minutes["summary"], "")


if __name__ == "__main__":
    unittest.main()