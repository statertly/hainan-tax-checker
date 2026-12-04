import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.t003.fixtures import COMPANIES
from app.t003.rules import evaluate_all, evaluate_company, personnel_requirement


def company(**overrides):
    fields = dict(COMPANIES[0]["fields"])
    fields.update(overrides)
    return {"id": "T", "name": "边界测试", "fields": fields, "refs": {}}


def status(result, check_id):
    return next(c["status"] for c in result["checks"] if c["id"] == check_id)


class T003RulesTest(unittest.TestCase):
    def test_three_companies(self):
        results = {r["company_id"]: r for r in evaluate_all(COMPANIES)}
        self.assertEqual(results["A"]["verdict"], "pass")
        self.assertEqual(results["B"]["verdict"], "fail")
        self.assertEqual(results["C"]["verdict"], "pending")
        self.assertEqual(results["A"]["tax"]["t15"], 300_000)
        self.assertEqual(results["A"]["tax"]["t25"], 500_000)
        self.assertEqual(results["B"]["tax"]["delta"], 100_000)
        self.assertEqual(results["C"]["missing_evidence"], ["实质性运营·人员在海南（183 天阶梯）"])

    def test_revenue_exactly_60_passes(self):
        r = evaluate_company(company(main_business_revenue=6_000_000, total_revenue=10_000_000))
        self.assertEqual(status(r, "CATALOG"), "pass")
        self.assertEqual(r["verdict"], "pass")

    def test_revenue_below_60_fails(self):
        r = evaluate_company(company(main_business_revenue=5_990_000, total_revenue=10_000_000))
        self.assertEqual(status(r, "CATALOG"), "fail")
        self.assertEqual(r["verdict"], "fail")

    def test_personnel_thresholds(self):
        self.assertEqual(personnel_requirement(9), 3)
        self.assertEqual(personnel_requirement(10), 3)
        self.assertEqual(personnel_requirement(11), 4)
        self.assertEqual(personnel_requirement(99), 30)
        self.assertEqual(personnel_requirement(100), 30)

        self.assertEqual(status(evaluate_company(company(employees_total=9, employees_hainan_183d=3)), "PERSONNEL"), "pass")
        self.assertEqual(status(evaluate_company(company(employees_total=9, employees_hainan_183d=2)), "PERSONNEL"), "fail")
        self.assertEqual(status(evaluate_company(company(employees_total=11, employees_hainan_183d=3)), "PERSONNEL"), "fail")
        self.assertEqual(status(evaluate_company(company(employees_total=11, employees_hainan_183d=4)), "PERSONNEL"), "pass")
        self.assertEqual(status(evaluate_company(company(employees_total=100, employees_hainan_183d=30)), "PERSONNEL"), "pass")

    def test_payroll_outside_hainan_fails(self):
        r = evaluate_company(company(payroll_via_hainan_bank=False))
        self.assertEqual(status(r, "PERSONNEL"), "fail")
        self.assertEqual(r["verdict"], "fail")

    def test_negative_shell_fails(self):
        r = evaluate_company(company(negative_shell=True))
        self.assertEqual(status(r, "NEGATIVE"), "fail")
        self.assertEqual(r["verdict"], "fail")

    def test_missing_personnel_is_pending(self):
        r = evaluate_company(company(employees_hainan_183d=None))
        self.assertEqual(status(r, "PERSONNEL"), "missing")
        self.assertEqual(r["verdict"], "pending")
        self.assertTrue(r["tax"]["provisional"])

    def test_scope_is_declared(self):
        r = evaluate_company(company())
        self.assertIn("assumptions", r["scope"])
        self.assertIn("结论按已提供材料自查", r["scope"]["note"])


if __name__ == "__main__":
    unittest.main()
