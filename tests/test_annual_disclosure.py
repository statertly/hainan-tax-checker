from pathlib import Path
import tempfile
import unittest

import pymupdf

from app.t003.annual import evaluate_annual, parse_annual_report


class AnnualDisclosureTest(unittest.TestCase):
    def test_disclosure_stays_separate_from_eligibility_and_taxable_income(self):
        for rate in (15, 25):
            with self.subTest(rate=rate):
                result = evaluate_annual({
                    "id": "A",
                    "name": "test",
                    "fields": {"registered_in_hainan": True},
                    "refs": {"registered_in_hainan": [], "main_business": [], "disclosed_rate": []},
                    "annual": {
                        "report_year": 2024,
                        "disclosed_rate": rate,
                        "main_business": "transport",
                        "pretax_profit": 100_000,
                    },
                })
                checks = {check["id"]: check for check in result["checks"]}
                self.assertEqual(result["annual"]["disclosed_rate"], rate)
                self.assertEqual(checks["RATE"]["status"], "reported")
                self.assertNotEqual(checks["PRODUCTION"]["status"], "pass")
                self.assertEqual(result["verdict"], "pending")
                self.assertIsNone(result["tax"])

    def test_subsidiary_tax_rate_does_not_become_parent_rate(self):
        lines = [
            "测试股份有限公司 2025 年年度报告",
            "企业所得税",
            "本公司之子公司下属服务公司本年度适用 15% 的企业所得税税率。",
        ]
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "report.pdf"
            with pymupdf.open() as report:
                page = report.new_page()
                for index, line in enumerate(lines):
                    page.insert_text((50, 60 + 22 * index), line, fontname="china-s", fontsize=11)
                report.save(source)
            result = parse_annual_report(str(source), "test-parent")
        self.assertIsNone(result["annual"]["disclosed_rate"])
        self.assertFalse(result["refs"]["disclosed_rate"])
