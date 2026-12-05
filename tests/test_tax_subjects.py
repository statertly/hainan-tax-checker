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

    def test_tax_note_fragments_are_not_subjects(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tax.pdf"
            with pymupdf.open() as doc:
                page = doc.new_page()
                for line_index, line in enumerate((
                    "企业所得税税率",
                    "以上的企业，可减按15%缴纳企业所得税",
                    "贸港企业适用15%",
                    "本公司之子公司适用15%",
                    "适用的企业所得税税率均为25%",
                    "由航空公司按20%",
                    "将航空公司按20%",
                    "本公司的孙公司嘉诚国际科技供应链（海南）有限公司适用15%",
                    "海南测试食品有限公司 15%",
                    "上海顺龙货滚航运有限公司 20%",
                )):
                    page.insert_text((50, 60 + line_index * 25), line, fontname="china-s")
                doc.save(path)
            rows = extract_tax_subjects(str(path), "doc")
            self.assertEqual({(row["name"], row["rate"]) for row in rows}, {
                ("海南测试食品有限公司", 15), ("上海顺龙货滚航运有限公司", 20),
                ("嘉诚国际科技供应链（海南）有限公司", 15),
            })

    def test_nearby_invalid_subject_does_not_assign_rate_to_other_company(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tax.pdf"
            with pymupdf.open() as doc:
                page = doc.new_page()
                page.insert_text((50, 60), "企业所得税税率", fontname="china-s")
                page.insert_text((50, 90), "上海测试物流科技有限公司、海南跨页主体", fontname="china-s")
                page.insert_text((50, 103), "有限公司、海南另一主体", fontname="china-s")
                page.insert_text((50, 111), "15%", fontname="china-s")
                doc.save(path)
            self.assertEqual(extract_tax_subjects(str(path), "doc"), [])


if __name__ == "__main__":
    unittest.main()
