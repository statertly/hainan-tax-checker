import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.t003.audit import NotCompanyDocument, classify_document, evaluate_audit, parse_audit_report

FOLDER = Path(os.environ.get("T003_CORPUS_DIR", ""))
P9 = FOLDER / "九号有限公司-2025审计与财报.pdf"
HN = FOLDER / "海南橡胶-2025审计与财报.pdf"
HQ = FOLDER / "海汽集团-2025审计与财报.pdf"
SH = FOLDER / "上海税务-游艇维修企业税额算例.pdf"


@unittest.skipUnless(bool(os.environ.get("T003_CORPUS_DIR")) and FOLDER.is_dir(), "未设置 T003_CORPUS_DIR 或目录不存在")
class AuditParserTest(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(classify_document(str(P9)), "audit_report")
        self.assertEqual(classify_document(str(HN)), "audit_report")
        self.assertEqual(classify_document(str(HQ)), "audit_report")
        self.assertEqual(classify_document(str(SH)), "policy")

    def test_policy_is_not_company(self):
        with self.assertRaises(NotCompanyDocument):
            parse_audit_report(str(SH), "X")

    def test_ninebot(self):
        r = parse_audit_report(str(P9), "X")
        a = r["annual"]
        self.assertEqual(r["name"], "九号有限公司")
        self.assertEqual(a["report_year"], 2025)
        self.assertAlmostEqual(a["consolidated_revenue"], 21_277_876_666.95)
        self.assertAlmostEqual(a["pretax_profit"], 2_161_319_425.64)
        self.assertAlmostEqual(a["tax_expense"], 399_009_328.74)
        self.assertIsNone(a["disclosed_rate"])
        self.assertTrue(a["non_hainan"])
        self.assertTrue(r["refs"]["total_revenue"])
        self.assertEqual(evaluate_audit(r)["verdict"], "pending")
        self.assertEqual(evaluate_audit(r)["decision"], "not_applicable")
        self.assertEqual(evaluate_audit(r)["probability"], 0)
        self.assertTrue(evaluate_audit(r)["disqualifiers"])

    def test_hainan_rubber(self):
        r = parse_audit_report(str(HN), "X")
        a = r["annual"]
        self.assertEqual(r["name"], "海南天然橡胶产业集团股份有限公司")
        self.assertAlmostEqual(a["consolidated_revenue"], 42_237_151_922.96)
        self.assertAlmostEqual(a["pretax_profit"], -128_768_747.45)
        self.assertAlmostEqual(a["tax_expense"], 184_527_253.02)
        self.assertEqual(a["disclosed_rate"], 15)
        self.assertTrue(r["fields"]["registered_in_hainan"])
        self.assertTrue(r["refs"]["disclosed_rate"])
        self.assertEqual(evaluate_audit(r)["decision"], "eligible")
        self.assertEqual(evaluate_audit(r)["probability"], 85)

    def test_haqi(self):
        r = parse_audit_report(str(HQ), "X")
        a = r["annual"]
        self.assertEqual(r["name"], "海南海汽运输集团股份有限公司")
        self.assertAlmostEqual(a["consolidated_revenue"], 620_685_736.80)
        self.assertAlmostEqual(a["pretax_profit"], -56_813_704.44)
        self.assertAlmostEqual(a["tax_expense"], 4_243_024.38)
        self.assertIsNone(a["disclosed_rate"])
        self.assertTrue(r["fields"]["registered_in_hainan"])
        self.assertEqual(evaluate_audit(r)["decision"], "likely")
        self.assertEqual(evaluate_audit(r)["probability"], 60)


if __name__ == "__main__":
    unittest.main()
