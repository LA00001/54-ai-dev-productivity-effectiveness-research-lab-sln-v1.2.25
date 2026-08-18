import tempfile
import unittest
from pathlib import Path

from ai_productivity_effectiveness_lab.application import Application
from ai_productivity_effectiveness_lab.version import PROJECT_ID, VERSION


class ApplicationTests(unittest.TestCase):
    def test_health_and_export(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(__file__).resolve().parents[1]
            app = Application(root)
            h = app.health()
            self.assertEqual(h["project"], PROJECT_ID)
            self.assertEqual(h["version"], VERSION)
            report = app.export_report()
            self.assertTrue(report.exists())

    def test_experiment_envelope(self):
        root = Path(__file__).resolve().parents[1]
        app = Application(root)
        x = app.run_experiment({"mode": "metric", "metric": "cycle_time_minutes", "iterations": 250})
        self.assertTrue(x["experiment_id"].startswith("exp-"))
        self.assertEqual(x["result"]["metric"]["key"], "cycle_time_minutes")
    def test_maturity_roadmap_and_runtime_contract(self):
        root = Path(__file__).resolve().parents[1]
        app = Application(root)
        maturity = app.maturity()
        self.assertEqual(maturity['version'], VERSION)
        self.assertEqual(len(maturity['levels']), 8)
        self.assertEqual(maturity['next_gate'], 5)
        acceptance = app.acceptance()
        self.assertEqual(acceptance['closed_count'], 4)
        self.assertTrue(acceptance['evidence_integrity_ok'])
        self.assertTrue(maturity['history'])
        self.assertTrue(maturity['plan'])
        self.assertIn('operational_now', maturity)
        self.assertIn('local_chat_status', maturity['operational_now'])
        status = app.ai_status()
        self.assertTrue(status['control']['no_command_line_required'])
        self.assertIn('transformers_install', status['control']['actions'])
        self.assertEqual(app.runtime_jobs(), [])

    def test_unknown_runtime_action_is_rejected(self):
        root = Path(__file__).resolve().parents[1]
        app = Application(root)
        with self.assertRaises(ValueError):
            app.runtime_action({'action': 'unknown_action'})

