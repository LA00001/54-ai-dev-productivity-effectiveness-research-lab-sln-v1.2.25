import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from ai_productivity_effectiveness_lab.ai_providers import GenerationResult
from ai_productivity_effectiveness_lab.coding_benchmark import run_benchmark
from ai_productivity_effectiveness_lab.repository import Repository

ROOT = Path(__file__).resolve().parents[1]


class DeepObservabilityTests(unittest.TestCase):
    def _repo(self, td: str) -> Repository:
        home = Path(td) / 'home'
        session = Path(td) / 'session'
        self.env = patch.dict(os.environ, {
            'AI_TOOL_EFFECTIVENESS_HOME': str(home),
            'AI_TOOL_EFFECTIVENESS_RUN_LOG_DIR': str(session),
            'AI_TOOL_EFFECTIVENESS_RUN_ID': 'test-session',
            'AI_TOOL_EFFECTIVENESS_APP_VERSION': '1.2.2',
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        return Repository(ROOT)

    def test_structured_streams_are_persisted(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            repo.write_log('domain_event', value=7)
            repo.write_http(request_id='r1', method='GET', path='/api/x', status=200, duration_ms=1.2)
            repo.write_ui_event('tab_open', details={'tab': 'logs'})
            repo.write_runtime_event(job_id='j1', progress=10)
            try:
                raise RuntimeError('boom')
            except RuntimeError as exc:
                repo.write_error('test_error', exc)
            status = repo.logging_status()['streams']
            self.assertGreaterEqual(status['application_events'], 1)
            self.assertGreaterEqual(status['http_requests'], 1)
            self.assertGreaterEqual(status['ui_events'], 1)
            self.assertGreaterEqual(status['runtime_events'], 1)
            self.assertGreaterEqual(status['errors'], 1)
            self.assertTrue((repo.errors_dir / 'errors.jsonl').read_text(encoding='utf-8').find('traceback') >= 0)

    def test_benchmark_creates_full_artifact_tree(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            fake = [GenerationResult(
                'def normalize_username(value):\n    return value.strip().lower()',
                11, 'ollama', 'stub', prompt_tokens=10, completion_tokens=20,
                runtime={'engine': 'Ollama', 'backend': 'managed_by_ollama'},
            )]
            with patch('ai_productivity_effectiveness_lab.coding_benchmark.generate_many', return_value=fake):
                result = run_benchmark(ROOT, {'provider': 'ollama', 'model': 'stub', 'tasks': 1, 'ab': False, 'profile': 'engineering'}, repo)
            repo.append_ai_benchmark(result)
            bdir = repo.benchmarks_dir / result['benchmark_id']
            self.assertTrue((bdir / 'configuration.json').exists())
            self.assertTrue((bdir / 'inference.jsonl').exists())
            self.assertTrue((bdir / 'task-traces.jsonl').exists())
            self.assertTrue((bdir / 'statistics.json').exists())
            self.assertTrue(any((bdir / 'generated_code').glob('*.py')))
            inference = json.loads((bdir / 'inference.jsonl').read_text(encoding='utf-8').splitlines()[0])
            self.assertIn('prompt', inference)
            self.assertIn('raw_response', inference)
            trace = json.loads((bdir / 'task-traces.jsonl').read_text(encoding='utf-8').splitlines()[0])
            self.assertIn('hidden_test_cases', trace)

    def test_handoff_zip_has_manifest_and_session_tree(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            repo.write_log('hello', answer=42)
            extra = Path(td) / 'extra.json'
            extra.write_text('{"ok":true}', encoding='utf-8')
            archive = repo.build_handoff([(extra, 'extra/extra.json')])
            self.assertTrue(archive.exists())
            with zipfile.ZipFile(archive) as zf:
                names = set(zf.namelist())
                self.assertIn('HANDOFF_MANIFEST.json', names)
                self.assertIn('session/application.jsonl', names)
                self.assertIn('session/system/environment.json', names)
                self.assertIn('extra/extra.json', names)
                manifest = json.loads(zf.read('HANDOFF_MANIFEST.json'))
                self.assertEqual(manifest['format'], 'AI_EFFECTIVENESS_HANDOFF_V1')
                self.assertGreater(manifest['file_count'], 0)


if __name__ == '__main__':
    unittest.main()
