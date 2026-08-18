import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class UiContractTests(unittest.TestCase):
    def test_tabs_and_api_paths_present(self):
        html = (ROOT / 'ui' / 'index.html').read_text(encoding='utf-8')
        js = (ROOT / 'ui' / 'app.js').read_text(encoding='utf-8')
        for tab in ['ai', 'dashboard', 'experiment', 'metrics', 'segments', 'power', 'yql', 'monitoring', 'data', 'evidence', 'acceptance', 'maturity', 'logs', 'matrix', 'capacity', 'chat', 'resources']:
            self.assertIn(f'tab-{tab}', html)
        for endpoint in ['/api/capacity/', '/api/ai/status', '/api/ai/benchmark/run', '/api/runtime/action', '/api/runtime/jobs', '/api/acceptance', '/api/maturity', '/api/dashboard', '/api/experiments/run', '/api/yql/analyze', '/api/power', '/api/logging/status', '/api/matrix/3x3', '/api/capacity', '/api/local-chat/status', '/api/local-chat/models', '/api/local-chat/model/start', '/api/local-chat/send', '/api/resources/status']:
            self.assertIn(endpoint, js)
        for marker in ['Evaluator diagnostics', 'ai-detail-modal', '12 · full suite', 'Acceptance Center', 'Pyramid & Guide', 'Runtime control events', 'Logs & Diagnostics', '3×3 Release Matrix', 'Hardware Capacity Lab', 'Local Model Chat', 'Resource Supervisor', 'capacity-pause', '7B RECOVERY MATRIX', '3B CONTROL BASELINE', 'MEMORY TUNED']:
            self.assertIn(marker, html)
        for marker in ["paused?'resume':'pause'", 'result_type', 'showAIDetail', 'Ollama-managed', 'paired sign-flip p', 'loadAcceptance', 'loadMaturity', 'runtime-action', 'loadLogging', 'loadMatrix', 'loadCapacity', 'loadLocalChat', 'loadLocalChatModels', 'loadResources', 'Evidence →', '7B Recovery Matrix', "capacity_group==='7B_RECOVERY'"]:
            self.assertIn(marker, js)
        self.assertNotIn('Собрать HANDOFF ZIP', html)
        self.assertIn('RECOVERING', js)
        self.assertIn('STRICT LOW-VRAM', js)
        self.assertIn('GPU utilization', js)
        self.assertIn('GPU LAYERS', js)
        self.assertNotIn("buttons.push(['lmstudio_stop'", js)

    def test_release_has_no_project_cmd_files(self):
        cmd_files = list(ROOT.rglob('*.cmd'))
        self.assertEqual(cmd_files, [], f'Unexpected .cmd files: {cmd_files}')


if __name__ == '__main__':
    unittest.main()
