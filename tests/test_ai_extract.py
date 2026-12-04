import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.t003 import ai_extract

BLOB = Path(
    "C:/Users/state/AppData/Local/Packages/OpenAI.Codex_2p2nqsd0c76g0/"
    "LocalCache/Local/agent-collaboration/cccc-home/groups/g_813683eb1b2e/"
    "state/blobs/51281add549bb24e61815bdae1c8928e4d94fdf013dc74201da2240d72611df1"
)


@unittest.skipUnless(BLOB.exists(), "润贝招股书不在本机")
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
