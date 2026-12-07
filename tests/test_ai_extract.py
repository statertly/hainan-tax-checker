import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.t003 import ai_extract

BLOB = Path(os.environ.get("T003_PROSPECTUS_PDF", ""))


@unittest.skipUnless(bool(os.environ.get("T003_PROSPECTUS_PDF")) and BLOB.is_file(), "未设置 T003_PROSPECTUS_PDF 或文件不存在")
class AIExtractTest(unittest.TestCase):
    def test_quote_must_exist_and_gets_bbox(self):
        old = ai_extract.chat_json
        ai_extract.chat_json = lambda *a, **k: {"items": [{
            "field": "main_business",
            "value": "航材分销（报告期内无实际经营）",
            "page": 71,
            "quote": "目前无实际经营",
        }]}
        try:
            out = ai_extract.extract_fields(str(BLOB), "B", ["main_business"])
        finally:
            ai_extract.chat_json = old
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["source"], "ai_fallback")
        self.assertEqual(out[0]["page"], 71)
        self.assertEqual(len(out[0]["bbox"]), 4)

    def test_hallucinated_quote_dropped(self):
        old = ai_extract.chat_json
        ai_extract.chat_json = lambda *a, **k: {"items": [{
            "field": "revenue",
            "value": "999",
            "page": 71,
            "quote": "这句话在原文里不存在",
        }]}
        try:
            out = ai_extract.extract_fields(str(BLOB), "B", ["revenue"])
        finally:
            ai_extract.chat_json = old
        self.assertEqual(out, [])


if __name__ == "__main__":
    unittest.main()
