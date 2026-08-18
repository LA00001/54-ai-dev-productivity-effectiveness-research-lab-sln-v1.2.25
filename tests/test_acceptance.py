from pathlib import Path
import unittest

from ai_productivity_effectiveness_lab.acceptance import acceptance_state, evidence_index

ROOT = Path(__file__).resolve().parents[1]


class AcceptanceCenterTests(unittest.TestCase):
    def test_embedded_evidence_integrity(self):
        idx = evidence_index(ROOT)
        self.assertTrue(idx['artifacts'])
        self.assertTrue(idx['integrity_ok'])
        self.assertTrue(all(a['exists'] and a['integrity_ok'] for a in idx['artifacts']))

    def test_level_4_revalidated_but_level_5_requires_fresh_real_run(self):
        state = acceptance_state(ROOT, 'test')
        levels = {x['level']: x for x in state['levels']}
        for level in range(1, 5):
            self.assertTrue(levels[level]['closed'])
            self.assertGreater(levels[level]['evidence_count'], 0)
            self.assertTrue(levels[level]['evidence_integrity_ok'])
        self.assertFalse(levels[5]['closed'])
        self.assertEqual(levels[5]['computed_status'], 'REVALIDATION_REQUIRED')
        self.assertEqual(state['next_gate'], 5)

    def test_dependent_levels_are_blocked_by_revalidation_gate(self):
        state = acceptance_state(ROOT, 'test')
        levels = {x['level']: x for x in state['levels']}
        self.assertTrue(levels[6]['computed_status'].startswith('BLOCKED_BY_LEVEL_5'))
        self.assertTrue(levels[7]['computed_status'].startswith('BLOCKED_BY_LEVEL_5'))
        self.assertFalse(levels[8]['closed'])


if __name__ == '__main__':
    unittest.main()
