import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.pipeline import _evaluate_document


class SubjectCardTest(unittest.TestCase):
    def test_one_document_expands_to_subjects(self):
        item = {
            "id": "doc-1",
            "name": "上市母公司股份有限公司",
            "kind": "annual_report",
            "fields": {"registered_in_hainan": True, "main_business": "食品加工"},
            "refs": {},
            "annual": {
                "report_year": 2025,
                "main_business": "食品加工",
                "catalog_match": {"matched": False, "reason": "测试"},
                "ratio_proxy": None,
            },
            "tax_subjects": [
                {"name": "海南达川食品有限公司", "rate": 15, "is_hainan": True,
                 "doc_id": "doc-1", "page": 82, "bbox": [1, 2, 3, 4], "quote": "15%"},
                {"name": "海南田野果饮食品销售有限公司", "rate": 25, "is_hainan": True,
                 "doc_id": "doc-1", "page": 82, "bbox": [1, 2, 3, 4], "quote": "25%"},
                {"name": "湖北测试有限公司", "rate": 25, "is_hainan": False,
                 "doc_id": "doc-1", "page": 82, "bbox": [1, 2, 3, 4], "quote": "25%"},
            ],
        }
        out = _evaluate_document(item)
        self.assertEqual(len(out), 2)
        self.assertEqual([r["name"] for r in out],
                         ["海南达川食品有限公司", "海南田野果饮食品销售有限公司"])
        self.assertEqual([r["decision"] for r in out], ["insufficient", "not_eligible"])
        self.assertEqual([r["annual"]["disclosed_rate"] for r in out], [15, 25])
        self.assertIsNone(out[0]["annual"]["consolidated_revenue"])
        self.assertTrue(out[0]["annual"]["group_total_note"])
        self.assertEqual(out[0]["document_id"], "doc-1")
        self.assertEqual(next(c for c in out[0]["checks"] if c["id"] == "REG")["status"], "missing")


if __name__ == "__main__":
    unittest.main()
