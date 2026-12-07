import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import qcc


class QCCTest(unittest.TestCase):
    def setUp(self):
        self._old_call = qcc._call
        self._old_avail = qcc.available
        qcc._call = self.fake_call
        qcc.available = lambda: True

    def tearDown(self):
        qcc._call = self._old_call
        qcc.available = self._old_avail

    @staticmethod
    def fake_call(server, name, args):
        if name == "get_company_registration_info":
            return {
                "企业名称": "测试（海口）有限公司",
                "统一社会信用代码": "91460000TEST000001",
                "登记状态": "存续（在营、开业、在册）",
                "成立日期": "2020-01-01",
                "注册资本": "500万元", "实缴资本": "500万元",
                "注册地址": "海南省海口市美兰区测试路1号",
                "核准日期": "2026-01-01",
            }
        if name == "get_annual_reports":
            return {"企业年报信息": [{
                "年报年度": "2025年度报告",
                "企业基本信息": {"从业人数": "企业选择不公示"},
                "社保信息": {"城镇职工基本养老保险": "4人"},
            }]}
        if name == "get_tax_invoice_info":
            return {"开户行": "中国农业银行海口江东分行", "地址": "海南省海口市美兰区测试路1号"}
        if name == "get_branches":
            return {"搜索结果": "未发现任何记录"}
        return {}

    def test_supplement_maps_qcc_facts(self):
        checks = [{"id": x} for x in ("REG", "ADDRESS", "CAPITAL", "PERSONNEL", "ACCOUNTS", "PRODUCTION")]
        items = qcc.supplement_for_checks(checks, "测试（海口）有限公司")
        by_id = {x["check"]: x for x in items}
        self.assertEqual(set(by_id), {"REG", "ADDRESS", "CAPITAL", "PERSONNEL", "ACCOUNTS", "PRODUCTION"})
        self.assertEqual(by_id["PERSONNEL"]["value"], "4人")
        self.assertIn("从业人数 企业选择不公示", by_id["PERSONNEL"]["note"])
        self.assertIn("参保 4人", by_id["PERSONNEL"]["note"])
        self.assertIn("农业银行", by_id["ACCOUNTS"]["value"])
        self.assertTrue(all(x["sources"][0]["url"].startswith("https://www.qcc.com/firm/") for x in items))

    def test_no_name_or_token_returns_empty(self):
        checks = [{"id": "REG"}]
        self.assertEqual(qcc.supplement_for_checks(checks, ""), [])
        qcc.available = self._old_avail
        with patch.dict(os.environ, {"QCC_TOKEN": ""}, clear=False), patch.object(
            qcc, "CACHE_DIR", Path("/nonexistent")
        ):
            self.assertEqual(qcc.supplement_for_checks(checks, ""), [])


if __name__ == "__main__":
    unittest.main()
