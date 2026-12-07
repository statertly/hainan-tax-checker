import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.t003 import review
from app.t003.disclosures import evaluate_prospectus, parse_prospectus

BLOB = Path(os.environ.get("T003_PROSPECTUS_PDF", ""))


def resolve(doc_id):
    return BLOB


@unittest.skipUnless(bool(os.environ.get("T003_PROSPECTUS_PDF")) and BLOB.is_file(), "未设置 T003_PROSPECTUS_PDF 或文件不存在")
class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.result = evaluate_prospectus(parse_prospectus(str(BLOB), "B"))

    def test_conflict_with_real_quote(self):
        old = review.chat_json
        review.chat_json = lambda *a, **k: {"issues": [{
            "check": "SUBSTANCE", "verdict": "conflict",
            "issue": "工具状态与原文不一致", "quote": "目前无实际经营", "page": 71,
        }]}
        try:
            out = review.review_result(self.result, resolve)
        finally:
            review.chat_json = old
        self.assertEqual(out["status"], "conflict")
        self.assertEqual(out["issues"][0]["check"], "SUBSTANCE")
        self.assertEqual(out["issues"][0]["page"], 71)

    def test_hallucinated_quote_dropped(self):
        old = review.chat_json
        review.chat_json = lambda *a, **k: {"issues": [{
            "check": "SUBSTANCE", "verdict": "conflict",
            "issue": "编的", "quote": "这句原文不存在", "page": 71,
        }]}
        try:
            out = review.review_result(self.result, resolve)
        finally:
            review.chat_json = old
        self.assertEqual(out["status"], "agree")
        self.assertEqual(out["issues"], [])


if __name__ == "__main__":
    unittest.main()
