import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import facts, qcc


class FactsTest(unittest.TestCase):
    def setUp(self):
        self._old = {
            "registration": qcc.registration,
            "annual_reports": qcc.annual_reports,
            "tax_invoice": qcc.tax_invoice,
            "branches": qcc.branches,
        }
        qcc.registration = lambda name: {
            "企业名称": "测试（海口）有限公司",
            "统一社会信用代码": "91460000TEST000001",
            "登记状态": "存续", "注册地址": "海南省海口市美兰区",
            "注册资本": "500万元", "实缴资本": "500万元",
            "成立日期": "2020-01-01", "核准日期": "2026-01-01",
        }
        qcc.annual_reports = lambda name: {"企业年报信息": [{
            "年报年度": "2025年度报告", "发布日期": "2026-06-18",
            "企业基本信息": {"从业人数": "企业选择不公示", "企业主营业务活动": "航材销售"},
            "社保信息": {"城镇职工基本养老保险": "4人"},
        }]}
        qcc.tax_invoice = lambda name: {"开户行": "农行海口江东分行", "地址": "海南省海口市"}
        qcc.branches = lambda name: {"搜索结果": "未发现任何记录"}

    def tearDown(self):
        qcc.registration = self._old["registration"]
        qcc.annual_reports = self._old["annual_reports"]
        qcc.tax_invoice = self._old["tax_invoice"]
        qcc.branches = self._old["branches"]

    def test_facts_separate_insured_and_total(self):
        data = facts.qcc_facts("测试（海口）有限公司", year="2025")
        by_key = {f["key"]: f for f in data["facts"]}
        self.assertEqual(by_key["insured_employees"]["value"], "4人")
        self.assertEqual(by_key["employees_total"]["value"], "企业选择不公示")
        self.assertEqual(by_key["insured_employees"]["period"], "2025")
        self.assertTrue(by_key["insured_employees"]["as_of"])
        self.assertEqual(data["entity"]["source"], "qcc")
        self.assertTrue(data["entity"]["credit_code"])


if __name__ == "__main__":
    unittest.main()
