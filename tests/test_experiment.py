import unittest

from ai_productivity_effectiveness_lab.data import generate_synthetic_dataset
from ai_productivity_effectiveness_lab.experiment import analyze_metric, balance_diagnostics, decision_report, segmented_effects


class ExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = generate_synthetic_dataset(4000, 20260814)

    def test_cycle_time_improves(self):
        result = analyze_metric(self.rows, "cycle_time_minutes", iterations=500)
        self.assertGreater(result["directional_uplift_pct"], 3)
        self.assertLess(result["permutation_p_value"], 0.05)
        self.assertIn("cuped", result)

    def test_balance_is_reasonable(self):
        b = balance_diagnostics(self.rows)
        self.assertFalse(b["srm"]["alert"])
        self.assertLess(abs(b["covariates"]["pre_cycle_minutes"]["smd"]), 0.15)

    def test_segments_exist(self):
        rows = segmented_effects(self.rows, "cycle_time_minutes", "complexity")
        self.assertEqual({r["segment"] for r in rows}, {"low", "medium", "high"})

    def test_decision_report_has_guardrails(self):
        report = decision_report(self.rows, iterations=400)
        self.assertIn(report["verdict"], {"SHIP_WITH_MONITORING", "STOP_OR_INVESTIGATE", "INCONCLUSIVE"})
        self.assertEqual(set(report["guardrails"]), {"review_minutes", "defects_7d", "quality_score"})
