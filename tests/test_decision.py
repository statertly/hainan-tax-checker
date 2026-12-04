import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.t003.annual import evaluate_annual, parse_annual_report
from app.t003.fixtures import COMPANIES
from app.t003.rules import evaluate_company


class DecisionSyntheticTest(unittest.TestCase):
    def test_three_states(self):
        by_id = {c["id"]: evaluate_company(c) for c in COMPANIES}
        self.assertEqual(by_id["A"]["decision"], "eligible")
        self.assertEqual(by_id["A"]["probability"], 95)
        self.assertEqual(by_id["B"]["decision"], "not_eligible")
        self.assertEqual(by_id["B"]["probability"], 0)
        self.assertEqual(by_id["C"]["decision"], "likely")
        self.assertEqual(by_id["C"]["probability"], 65)


@unittest.skipUnless(Path(r"C:/Users/state/Desktop/海南航空.pdf").exists(), "真实年报不存在")
class DecisionAnnualTest(unittest.TestCase):
    def test_hna(self):
        r = evaluate_annual(parse_annual_report(r"C:/Users/state/Desktop/海南航空.pdf", "X"))
        self.assertEqual(r["decision"], "eligible")
        self.assertEqual(r["decision_confidence"], "中")
        self.assertEqual(r["probability"], 85)

    def test_strait(self):
        r = evaluate_annual(parse_annual_report(r"C:/Users/state/Desktop/海峡航运.pdf", "X"))
        self.assertEqual(r["decision"], "not_eligible")
        self.assertEqual(r["decision_confidence"], "高")
        self.assertEqual(r["probability"], 0)


if __name__ == "__main__":
    unittest.main()
