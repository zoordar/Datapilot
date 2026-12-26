from dataclasses import replace
import unittest
import tempfile
import json
import duckdb
from data import Ledger, ROOT, sample, parse
from analysis import (
    intention,
    answer,
    narrative,
    values,
    verify,
    execute,
    arithmetic,
    Clarify,
)
from models import train


class Verification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.ledger = Ledger(sample(), cls.tmp.name + "/retail.db")
        cls.q = "Which regions are driving the revenue decline in 2025?"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_benchmark_against_saved_oracle(self):
        examples = json.loads((ROOT / "questions.json").read_text())
        self.assertEqual(len(examples), 60)
        for case in examples:
            with self.subTest(q=case["question"]):
                a = answer(self.ledger, case["question"])
                self.assertEqual(
                    {r["label"]: r["value"] for r in a["records"]}, case["expected"]
                )
                self.assertTrue(all(a["checks"].values()))

    def test_corruptions(self):
        p = intention(self.q, self.ledger)
        with self.ledger.reader() as db:
            result = execute(db, p)
        story = narrative(values(result, p), p)

        def caught(plan, res, claim):
            self.assertFalse(
                all(verify(self.ledger, self.q, plan, res, claim).values())
            )

        for edit in [
            dict(scope="two snapshot dates"),
            dict(text="Revenue fell by ₹1.00."),
            dict(chart="stacked"),
        ]:
            caught(p, result, dict(story, **edit))
        for edit in [
            dict(start="2025-02-01"),
            dict(region="North"),
            dict(metric="units"),
        ]:
            caught(replace(p, **edit), result, story)
        for val in [(1, 365), (result["North", "current"][0], 1)]:
            bad = result.copy()
            bad["North", "current"] = val
            caught(p, bad, story)

    def test_ranges(self):
        a = answer(self.ledger, "Compare units in East from 2025-02-01 to 2025-02-28")
        self.assertEqual(a["count"], 56)
        self.assertEqual(a["plan"]["region"], "East")

    def test_ambiguity(self):
        for q in [
            "what was profit?",
            "revenue in Atlantis",
            "Revenue by product",
            "revenue decline 2024",
            "revenue in Q1",
        ]:
            with self.assertRaises(Clarify):
                answer(self.ledger, q)

    def test_read_only(self):
        with self.ledger.reader() as db:
            with self.assertRaises(duckdb.Error):
                db.execute("CREATE TABLE nope (x INTEGER)")
            with self.assertRaises(duckdb.Error):
                db.execute("SELECT * FROM read_csv('questions.json')")

    def test_sandbox(self):
        for s in [
            'open("file")',
            "u.real",
            "u**99",
            "u[0]",
            "[u for u in []]",
            "other",
        ]:
            with self.assertRaises(ValueError):
                arithmetic(s)

    def test_quality(self):
        data = sample().splitlines()
        rows, info = parse("\n".join(data + [data[1], "invalid"]))
        self.assertEqual(info["duplicates"], 1)
        self.assertEqual(info["invalid"], 1)
        self.assertLess(info["score"], 100)

    def test_models(self):
        report, scenario = train(self.ledger)
        self.assertEqual(len(report["scores"]), 3)
        self.assertLess(report["test"]["mae"], report["test"]["baseline"])
        self.assertEqual(sum(report["size"]), len(self.ledger.rows))
        a = scenario("North", 0, 0, "net profit")
        self.assertEqual(a["baseline"], a["estimate"])
        b = scenario("North", 200, -5, "net profit")
        self.assertTrue(b["warnings"])
        self.assertLessEqual(b["band"][0], b["estimate"])
        self.assertLessEqual(b["estimate"], b["band"][1])
        (ROOT / "model-report.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    unittest.main()
