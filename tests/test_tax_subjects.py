import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.t003.tax_subjects import _valid_name, extract_tax_subjects


class TaxSubjectTest(unittest.TestCase):
    def test_table_rows(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tax.pdf"
            doc = pymupdf.open()
            page = doc.new_page()
            page.insert_text((50, 60), "企业所得税税率", fontname="china-s")
            page.insert_text((50, 90), "海南测试食品有限公司 15%", fontname="china-s")
            page.insert_text((50, 115), "海南测试销售有限公司 25%", fontname="china-s")
            page.insert_text((50, 140), "湖北测试有限公司 25%", fontname="china-s")
            doc.save(path)
            doc.close()
            rows = extract_tax_subjects(str(path), "doc")
            names = {(r["name"], r["rate"]) for r in rows}
            self.assertIn(("海南测试食品有限公司", 15), names)
            self.assertIn(("海南测试销售有限公司", 25), names)
            self.assertTrue(next(r for r in rows if r["name"] == "海南测试食品有限公司")["is_hainan"])

    def test_non_tax_page(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "plain.pdf"
            doc = pymupdf.open()
            page = doc.new_page()
            page.insert_text((50, 60), "本页只有财务数据 15% 25%")
            doc.save(path)
            doc.close()
            self.assertEqual(extract_tax_subjects(str(path), "doc"), [])

    def test_noise_names_rejected(self):
        for bad in ("金额单位", "本集团子公司", "享受高新技术企业", "翔教育"):
            self.assertFalse(_valid_name(bad), bad)
        self.assertTrue(_valid_name("海南达川食品有限公司"))
        self.assertTrue(_valid_name("三亚凤凰岭文化"))
        self.assertTrue(_valid_name("交控石化", allow_short=True))


if __name__ == "__main__":
    unittest.main()
