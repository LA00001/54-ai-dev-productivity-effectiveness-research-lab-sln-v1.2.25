import unittest
from pathlib import Path

from ai_productivity_effectiveness_lab.yql import analyze_query, catalog, read_example


ROOT = Path(__file__).resolve().parents[1]


class YqlTests(unittest.TestCase):
    def test_catalog_and_read(self):
        rows = catalog(ROOT)
        self.assertGreaterEqual(len(rows), 6)
        q = read_example(ROOT, rows[0]["name"])
        self.assertIn("SELECT", q["query"].upper())

    def test_lint_flags_expensive_patterns(self):
        bad = analyze_query("SELECT * FROM huge ORDER BY event_date")
        codes = {x["code"] for x in bad["findings"]}
        self.assertIn("SELECT_STAR", codes)
        self.assertIn("NO_FILTER", codes)
        self.assertIn("GLOBAL_SORT", codes)
        self.assertLess(bad["score"], 70)

    def test_lint_accepts_staged_query(self):
        q = '$filtered = SELECT a,b FROM `//t` WHERE event_date >= "2026-01-01"; SELECT a, COUNT(*) FROM $filtered GROUP BY a;'
        r = analyze_query(q)
        self.assertGreaterEqual(r["score"], 90)
