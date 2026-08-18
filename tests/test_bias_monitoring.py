import unittest

from ai_productivity_effectiveness_lab.bias import composition_report, developer_heterogeneity
from ai_productivity_effectiveness_lab.data import generate_synthetic_dataset
from ai_productivity_effectiveness_lab.monitoring import monitoring_snapshot


class BiasMonitoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = generate_synthetic_dataset(3500, 44)

    def test_composition_report(self):
        r = composition_report(self.rows)
        self.assertIn("standardized_segment_uplift_pct", r)
        self.assertEqual(len(r["segments"]), 3)

    def test_developer_heterogeneity(self):
        r = developer_heterogeneity(self.rows)
        self.assertGreater(r["developers"], 50)
        self.assertGreaterEqual(r["share_negative"], 0)
        self.assertLessEqual(r["share_negative"], 1)

    def test_monitoring(self):
        m = monitoring_snapshot(self.rows)
        self.assertGreaterEqual(len(m["windows"]), 15)
        self.assertGreaterEqual(m["complexity_psi"], 0)
