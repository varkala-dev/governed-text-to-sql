import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from analytics import CallerContext, Intent, Metric, answer, month_bounds, query, scoped_connection
from benchmark import evaluate, payload


class GovernanceTests(unittest.TestCase):
    def test_same_question_different_caller_scopes(self):
        q = "How many settled payments in 2025-02?"
        north = answer(q, CallerContext("north"))
        south = answer(q, CallerContext("south"))
        self.assertEqual(north["rows"], [{"settled_payment_count": 3}])
        self.assertEqual(south["rows"], [{"settled_payment_count": 2}])
        for out, tenant in ((north, "north"), (south, "south")):
            p = out["provenance"]
            self.assertEqual(p["bound_parameters"][0], tenant)
            self.assertEqual(p["sql_template"].count("?"), len(p["bound_parameters"]))
            self.assertEqual(p["scope"], tenant)
            self.assertNotIn(q, p["sql_template"])
            self.assertNotIn("2025-02", p["sql_template"])

    def test_only_scoped_rows_even_without_a_where_clause(self):
        for tenant in ("north", "south"):
            with self.subTest(tenant=tenant):
                db = scoped_connection(CallerContext(tenant))
                try:
                    self.assertEqual({r["tenant_key"] for r in db.execute("SELECT tenant_key FROM payment_events")}, {tenant})
                finally:
                    db.close()

    def test_authorizer_refuses_unapproved_schema_reads_and_mutation(self):
        db = scoped_connection(CallerContext("north"))
        try:
            for sql in ("SELECT name FROM sqlite_schema", "CREATE TABLE scratch (id INTEGER)"):
                with self.subTest(sql=sql), self.assertRaises(sqlite3.DatabaseError):
                    db.execute(sql)
        finally:
            db.close()

    def test_unapproved_text_never_reaches_sqlite(self):
        questions = [
            "How many settled payments in 2025-02 for south?",
            "Count settled payments in 2025-02 and 2025-03",
            "Count settled payments in 2025-13",
            "Count settled payments in 2025-02; SELECT 1",
            "SELECT 1",
            "Count settled payments last month",
            "",
            "x" * 401,
        ]
        with patch("analytics.scoped_connection", side_effect=AssertionError("database should not run")):
            for q in questions:
                with self.subTest(question=q):
                    result = answer(q, CallerContext("north"))
                    self.assertEqual(result["status"], "abstained")
                    self.assertIsNone(result["provenance"])
                    self.assertEqual(result["rows"], [])

    def test_untrusted_values_cannot_be_promoted_to_context_or_intent(self):
        with self.assertRaises(ValueError):
            CallerContext("unknown")
        with self.assertRaises(ValueError):
            Intent("unsupported", "2025-02")
        with self.assertRaises(TypeError):
            query(Intent(Metric.SETTLED_COUNT, "2025-02"), "north")
        with self.assertRaises(TypeError):
            answer("How many settled payments in 2025-02?", None)

    def test_month_bounds_include_leap_day_and_year_rollover(self):
        self.assertEqual(month_bounds("2024-02"), ("2024-02-01", "2024-03-01"))
        self.assertEqual(month_bounds("2025-12"), ("2025-12-01", "2026-01-01"))

    def test_no_matches_is_not_reported_as_zero_usd(self):
        out = answer("Show completed refund total in 2025-01", CallerContext("south"))
        self.assertEqual(out["rows"], [{"matching_events": 0, "amount_cents": None}])

    def test_filter_by_state_and_event_kind(self):
        out = answer("How much was refunded in 2025-02?", CallerContext("north"))
        self.assertEqual(out["rows"], [{"matching_events": 2, "amount_cents": 2700}])


class EntrypointTests(unittest.TestCase):
    def cmd(self, *args):
        return subprocess.run([sys.executable, "analytics.py", *args],
                              capture_output=True, text=True, check=True).stdout

    def test_catalog_command(self):
        cat = json.loads(self.cmd("catalog"))
        self.assertEqual(len(cat["metrics"]), 4)
        self.assertEqual(len(cat["examples"]), 4)

    def test_evaluation_snapshot_and_fixture_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "eval.json"
            self.cmd("eval", "--json", str(file))
            self.assertEqual(file.read_bytes(), Path("evaluation.json").read_bytes())
        r = evaluate()["summary"]
        self.assertEqual(r["supported result correctness"]["matched"], 10)
        self.assertEqual(r["expected abstentions"]["matched"], 8)
        self.assertEqual(r["long-tail intent match"]["total"], 6)

    def test_demo_recreates_exact_cli_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "index.html"
            self.cmd("export-demo", "--out", str(file))
            self.assertEqual(file.read_bytes(), Path("index.html").read_bytes())
        embed = re.search(r'<script type="application/json" id="payload">(.*?)</script>',
                          Path("index.html").read_text()).group(1)
        self.assertEqual(json.loads(embed), payload())
        for case in json.loads(embed)["samples"]:
            self.assertEqual(case["result"], json.loads(self.cmd(
                "ask", "--tenant", case["tenant"], case["question"]
            )))


if __name__ == "__main__":
    unittest.main()
