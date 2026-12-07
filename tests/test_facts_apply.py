import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.t003.facts_apply import apply_facts


def result():
    return {
        "name": "测试公司", "basis": "annual_report",
        "checks": [
            {"id": "REG", "label": "注册在海南", "status": "missing", "detail": ""},
            {"id": "ADDRESS", "label": "地址", "status": "missing", "detail": ""},
            {"id": "PERSONNEL", "label": "人员", "status": "missing", "detail": ""},
            {"id": "ACCOUNTS", "label": "账务", "status": "missing", "detail": ""},
            {"id": "PRODUCTION", "label": "经营", "status": "missing", "detail": ""},
            {"id": "SUBSTANCE", "label": "实质经营", "status": "fail",
             "detail": "招股书披露目前无实际经营"},
            {"id": "TAX", "label": "税率", "status": "reported", "detail": "报告期披露 15%"},
        ],
        "annual": {"disclosed_rate": 15},
        "decision": "not_eligible", "decision_label": "不能享受 15%",
        "probability": 0,
    }


def bundle():
    return {
        "registered_address": [{"value": "海南省海口市美兰区", "source": "qcc", "as_of": "2026-01-01"}],
        "insured_employees": [{"value": "4人", "source": "qcc_annual", "as_of": "2026-06-18", "period": "2025"}],
        "employees_total": [{"value": "企业选择不公示", "source": "qcc_annual", "as_of": "2026-06-18"}],
        "bank_name": [{"value": "中国农业银行海口江东分行", "source": "qcc_tax", "as_of": "2026-01-01"}],
        "registered_capital": [{"value": "500万元", "source": "qcc", "as_of": "2026-01-01"}],
    }


class FactsApplyTest(unittest.TestCase):
    def test_current_qcc_facts_preserve_historical_no_ops(self):
        out = apply_facts(result(), bundle(), year="2025")
        checks = {c["id"]: c for c in out["checks"]}
        self.assertEqual(checks["SUBSTANCE"]["status"], "fail")
        self.assertIn("参保 4人", checks["SUBSTANCE"]["current_status"])
        self.assertIn("中国农业银行海口江东分行", checks["SUBSTANCE"]["current_status"])
        self.assertEqual(out["conflicts"][0]["key"], "actual_operation")
        self.assertEqual(out["conflicts"][0]["resolution"], "keep_both")
        self.assertEqual(checks["PERSONNEL"]["status"], "reported")
        self.assertEqual(checks["ACCOUNTS"]["status"], "pass")
        self.assertEqual(out["decision"], "eligible")

    def test_rate_20_is_not_treated_as_25(self):
        r = result()
        r["annual"] = {"disclosed_rate": 20}
        out = apply_facts(r, bundle(), year="2025")
        self.assertEqual(out["decision"], "not_eligible")
        self.assertIn("20%", out["decision_label"])


if __name__ == "__main__":
    unittest.main()
