import unittest

from ai_productivity_effectiveness_lab.data import dataset_summary, generate_synthetic_dataset


class DataTests(unittest.TestCase):
    def test_generation_is_deterministic(self):
        a = generate_synthetic_dataset(1000, 123)
        b = generate_synthetic_dataset(1000, 123)
        self.assertEqual(a[0].to_dict(), b[0].to_dict())
        self.assertEqual(a[-1].to_dict(), b[-1].to_dict())

    def test_dataset_has_both_cohorts(self):
        rows = generate_synthetic_dataset(1200, 7)
        summary = dataset_summary(rows)
        self.assertGreater(summary["cohorts"].get("control", 0), 400)
        self.assertGreater(summary["cohorts"].get("ai", 0), 400)
        self.assertEqual(summary["teams"], 5)

    def test_ai_has_nonzero_ai_fields(self):
        rows = generate_synthetic_dataset(900, 9)
        ai = [r for r in rows if r.cohort == "ai"]
        control = [r for r in rows if r.cohort == "control"]
        self.assertTrue(all(r.ai_suggestions > 0 for r in ai))
        self.assertTrue(all(r.ai_suggestions == 0 for r in control))
