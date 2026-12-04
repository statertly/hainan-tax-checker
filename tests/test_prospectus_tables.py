import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.t003.disclosures import parse_prospectus
from app.t003.tables import extract_schema_tables

BLOB = Path(
    "C:/Users/state/AppData/Local/Packages/OpenAI.Codex_2p2nqsd0c76g0/"
    "LocalCache/Local/agent-collaboration/cccc-home/groups/g_813683eb1b2e/"
    "state/blobs/51281add549bb24e61815bdae1c8928e4d94fdf013dc74201da2240d72611df1"
)


@unittest.skipUnless(BLOB.exists(), "润贝招股书不在本机")
class TableSchemaTest(unittest.TestCase):
    def test_entity_and_capital_tables(self):
        tables = extract_schema_tables(str(BLOB))
        schemas = {t["schema"] for t in tables}
        self.assertIn("entity", schemas)
        self.assertIn("capital", schemas)

        entity_rows = [r for t in tables if t["schema"] == "entity" for r in t["rows"]]
        hit = [r for r in entity_rows if "无实际经营" in r.get("status", "")]
        self.assertTrue(hit)
        self.assertIn("提前布局", hit[0]["status"])

        capital_rows = [r for t in tables if t["schema"] == "capital" for r in t["rows"]]
        self.assertGreaterEqual(len(capital_rows), 6)
        self.assertTrue(any(r.get("ref") for r in capital_rows))

    def test_parse_uses_table_rows(self):
        p = parse_prospectus(str(BLOB), "test-prospectus")
        self.assertTrue(p["no_ops"])
        self.assertEqual(p["no_ops"][0]["page"], 71)
        self.assertIn("无实际经营", p["no_ops"][0]["text"])
        self.assertGreaterEqual(len(p["capital_history"]), 6)
        self.assertTrue(any("2019年12月" in x for x in p["capital_history"]))

    def test_decision_is_binary_and_capital_complete(self):
        from app.t003.disclosures import evaluate_prospectus
        p = parse_prospectus(str(BLOB), "test-prospectus")
        r = evaluate_prospectus(p)
        self.assertEqual(r["decision"], "not_eligible")
        self.assertEqual(r["decision_label"], "不能享受 15%")
        self.assertEqual(r["probability"], 0)
        cap = next(c for c in r["checks"] if c["id"] == "CAPITAL")
        self.assertIn("验资", cap["detail"])
        self.assertIn("2020年8月", cap["detail"])
        self.assertGreaterEqual(len(cap["evidence_refs"]), 8)


if __name__ == "__main__":
    unittest.main()
