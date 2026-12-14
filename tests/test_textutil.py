"""Unit tests for text utilities (no audio or GUI required)."""

from __future__ import annotations

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from appmeeting.textutil import (  # noqa: E402
    apply_glossary,
    extract_due,
    extract_owner,
    normalize_text,
    resolve_date,
    split_sentences,
    to_simplified,
)


class TextUtilTests(unittest.TestCase):
    def test_to_simplified(self):
        self.assertEqual(to_simplified("我們現在開始開會"), "我们现在开始开会")

    def test_normalize_punctuation_and_spacing(self):
        text = normalize_text("大家好 ,  我們現在 開始 開會。")
        self.assertEqual(text, "大家好，我们现在开始开会。")

    def test_split_sentences_merges_fragments(self):
        pieces = split_sentences("好。第一版在本月底上线。这个需求下周三完成。")
        self.assertEqual(len(pieces), 2)
        self.assertEqual(pieces[0], "好，第一版在本月底上线")

    def test_keywords_are_chinese(self):
        from appmeeting.textutil import keywords

        found = keywords("我们需要支持导出 Word 和 Markdown，并且数据必须保存在本地。", 5)
        self.assertTrue(any("导出" in w or "本地" in w or "数据" in w for w in found), found)

    def test_resolve_relative_dates(self):
        base = date(2026, 12, 14)  # Monday
        self.assertEqual(resolve_date("下周三", base), "2026-12-23")
        self.assertEqual(resolve_date("本周五", base), "2026-12-18")
        self.assertEqual(resolve_date("本月底", base), "2026-12-31")
        self.assertEqual(resolve_date("明天", base), "2026-12-15")
        self.assertEqual(resolve_date("12月25日", base), "2026-12-25")
        self.assertEqual(resolve_date("尽快", base), "")

    def test_extract_due_and_owner(self):
        due, iso = extract_due("这个需求我们下周三之前完成", date(2026, 12, 14))
        self.assertEqual(due, "下周三")
        self.assertEqual(iso, "2026-12-23")
        self.assertEqual(extract_owner("由张伟负责整体进度", ["张伟"]), "张伟")
        self.assertEqual(extract_owner("李娜负责界面设计", ["李娜", "王强"]), "李娜")

    def test_apply_glossary(self):
        self.assertEqual(apply_glossary("增加代办事项", "代办=待办"), "增加待办事项")
        self.assertEqual(apply_glossary("没有匹配", "代办=待办"), "没有匹配")


if __name__ == "__main__":
    unittest.main()