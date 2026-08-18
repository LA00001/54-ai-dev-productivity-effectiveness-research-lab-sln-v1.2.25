import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ai_productivity_effectiveness_lab.release_matrix import ReleaseMatrixManager
from ai_productivity_effectiveness_lab.repository import Repository

ROOT = Path(__file__).resolve().parents[1]


def fake_benchmark(root, payload, repo=None, **kwargs):
    suite = payload.get('suite')
    bid = f"fake-{payload.get('matrix_cell_id')}"
    rows = [{
        'task': key, 'profile': 'engineering', 'result_type': 'PASS', 'success': True,
        'test_pass_ratio': 1.0, 'generation_latency_ms': 10, 'completion_tokens': 5,
        'safe': True, 'contract_valid': True,
    } for key in payload.get('task_keys', [])]
    return {
        'benchmark_id': bid, 'provider': payload['provider'], 'model': payload['model'],
        'backend': 'stub', 'task_count': len(rows), 'profiles': ['engineering'],
        'groups': {'engineering': {
            'runs': len(rows), 'success_rate': 1.0, 'test_pass_rate': 1.0,
            'contract_pass_rate': 1.0, 'mean_latency_ms': 10, 'median_latency_ms': 10,
            'safety_pass_rate': 1.0, 'completion_tokens': len(rows)*5,
            'failure_counts': {'PASS': len(rows), 'TEST_FAIL': 0, 'CONTRACT_VIOLATION': 0,
                               'SAFETY_BLOCK': 0, 'PARSE_FAIL': 0, 'TIMEOUT': 0,
                               'MODEL_FAIL': 0, 'HARNESS_ERROR': 0},
        }},
        'comparison': None, 'rows': rows, 'duration_ms': 10, 'runtime': {},
        'failure_taxonomy': {}, 'claims': {}, 'data_source': 'REAL_LOCAL_LLM_BENCHMARK',
        'real_ai': True, 'requested_transformers_backend': None, 'suite': suite,
    }


class ReleaseMatrixTests(unittest.TestCase):
    def test_matrix_runs_nine_cells_sequentially_and_persists(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {
            'AI_TOOL_EFFECTIVENESS_HOME': str(Path(td)/'home'),
            'AI_TOOL_EFFECTIVENESS_RUN_LOG_DIR': str(Path(td)/'session'),
            'AI_TOOL_EFFECTIVENESS_RUN_ID': 'matrix-test',
        }):
            repo = Repository(ROOT)
            mgr = ReleaseMatrixManager(ROOT, repo)
            payload = {'models': [
                {'provider': 'ollama', 'model': 'a'},
                {'provider': 'ollama', 'model': 'b'},
                {'provider': 'lmstudio', 'model': 'c'},
            ], 'max_new_tokens': 128}
            with patch('ai_productivity_effectiveness_lab.release_matrix.run_benchmark', side_effect=fake_benchmark), \
                 patch.object(ReleaseMatrixManager, '_best_effort_unload', return_value={'unload':'stub'}):
                started = mgr.start(payload)
                deadline = time.time() + 5
                while time.time() < deadline:
                    row = mgr.get(started['matrix_run_id'])
                    if row['status'] not in {'queued', 'preparing', 'running', 'stopping'}:
                        break
                    time.sleep(.03)
            self.assertEqual(row['status'], 'completed')
            self.assertEqual(row['completed_cells'], 9)
            self.assertEqual(row['summary']['release_gate'], 'PASS')
            self.assertEqual(len(list((repo.matrices_dir / row['matrix_run_id'] / 'cells').glob('*.json'))), 9)
            self.assertTrue((repo.matrices_dir / row['matrix_run_id'] / 'REPORT.md').exists())


    def test_resource_cleanup_runs_in_finally(self):
        class FakeResources:
            def __init__(self): self.final_cleanup_calls = 0
            def matrix_preflight(self, models): return {'ok': True, 'providers': [{'ok': True, 'provider': m['provider'], 'model': m['model'], 'reasons': []} for m in models]}
            def begin_scope(self, *args, **kwargs): return 'matrix-resource-scope'
            def stage(self, *args, **kwargs): return None
            def should_abort(self, *args, **kwargs): return None
            def prepare_target(self, provider, model, **kwargs): return {'provider': provider, 'model': model, 'actions': {}}
            def provider_preflight(self, provider, model, backend='directml'): return {'ok': True, 'provider': provider, 'model': model, 'reasons': []}
            def release_provider(self, provider, model=None, **kwargs): return {'provider': provider, 'model': model, 'cleanup_verified': True, 'status': 'PASS'}
            def release_all(self, **kwargs):
                self.final_cleanup_calls += 1
                return {'status': 'PASS', 'providers': {}}
            def end_scope(self, *args, **kwargs): return {'status': kwargs.get('status')}
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {
            'AI_TOOL_EFFECTIVENESS_HOME': str(Path(td)/'home'),
            'AI_TOOL_EFFECTIVENESS_RUN_LOG_DIR': str(Path(td)/'session'),
            'AI_TOOL_EFFECTIVENESS_RUN_ID': 'matrix-cleanup-test',
        }):
            repo = Repository(ROOT)
            resources = FakeResources()
            mgr = ReleaseMatrixManager(ROOT, repo, resources)
            payload = {'models': [
                {'provider': 'transformers', 'model': 'a'},
                {'provider': 'ollama', 'model': 'b'},
                {'provider': 'lmstudio', 'model': 'c'},
            ]}
            with patch('ai_productivity_effectiveness_lab.release_matrix.run_benchmark', side_effect=fake_benchmark):
                started = mgr.start(payload)
                deadline = time.time() + 5
                while time.time() < deadline:
                    row = mgr.get(started['matrix_run_id'])
                    if row['status'] not in {'queued', 'preparing', 'running', 'stopping'}:
                        break
                    time.sleep(.03)
            self.assertEqual(row['status'], 'completed')
            self.assertEqual(resources.final_cleanup_calls, 1)
            latest = mgr.get(started['matrix_run_id'])
            self.assertEqual((latest.get('summary') or {}).get('resource_cleanup', {}).get('status'), 'PASS')

    def test_missing_ollama_model_is_auto_prepared_then_matrix_runs(self):
        class FakeRuntime:
            def __init__(self): self.started = []
            def start(self, action, params):
                self.started.append((action, params))
                return {'job_id': 'runtime-pull-1'}
            def get_job(self, job_id):
                return {'job_id': job_id, 'status': 'completed', 'progress': 100, 'message': 'done', 'provider': 'ollama'}
        class FakeResources:
            def __init__(self): self.calls = 0
            def matrix_preflight(self, models):
                self.calls += 1
                if self.calls == 1:
                    return {'ok': False, 'providers': [
                        {'ok': True, 'provider': 'transformers', 'model': models[0]['model'], 'reasons': []},
                        {'ok': False, 'provider': 'ollama', 'model': models[1]['model'], 'reasons': ['ollama_model_not_present']},
                        {'ok': True, 'provider': 'lmstudio', 'model': models[2]['model'], 'reasons': []},
                    ]}
                return {'ok': True, 'providers': [{'ok': True, 'provider': m['provider'], 'model': m['model'], 'reasons': []} for m in models]}
            def begin_scope(self, *args, **kwargs): return 'matrix-resource-scope'
            def stage(self, *args, **kwargs): return None
            def should_abort(self, *args, **kwargs): return None
            def prepare_target(self, provider, model, **kwargs): return {'provider': provider, 'model': model, 'actions': {}}
            def provider_preflight(self, provider, model, backend='directml'): return {'ok': True, 'provider': provider, 'model': model, 'reasons': []}
            def release_provider(self, provider, model=None, **kwargs): return {'provider': provider, 'model': model, 'cleanup_verified': True, 'status': 'PASS'}
            def release_all(self, **kwargs): return {'status': 'PASS', 'providers': {}}
            def end_scope(self, *args, **kwargs): return {'status': kwargs.get('status')}
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {
            'AI_TOOL_EFFECTIVENESS_HOME': str(Path(td)/'home'),
            'AI_TOOL_EFFECTIVENESS_RUN_LOG_DIR': str(Path(td)/'session'),
            'AI_TOOL_EFFECTIVENESS_RUN_ID': 'matrix-auto-pull-test',
        }):
            repo = Repository(ROOT)
            runtime = FakeRuntime(); resources = FakeResources()
            mgr = ReleaseMatrixManager(ROOT, repo, resources, runtime)
            payload = {'models': [
                {'provider': 'transformers', 'model': 'hf/a'},
                {'provider': 'ollama', 'model': 'coder:1.5b'},
                {'provider': 'lmstudio', 'model': 'lm/c'},
            ], 'max_new_tokens': 128}
            with patch('ai_productivity_effectiveness_lab.release_matrix.run_benchmark', side_effect=fake_benchmark):
                started = mgr.start(payload)
                deadline = time.time() + 5
                while time.time() < deadline:
                    row = mgr.get(started['matrix_run_id'])
                    if row['status'] not in {'queued', 'preparing', 'running', 'stopping'}:
                        break
                    time.sleep(.03)
            self.assertEqual(row['status'], 'completed')
            self.assertEqual(runtime.started, [('ollama_pull', {'model': 'coder:1.5b'})])
            self.assertEqual(row['summary']['release_gate'], 'PASS')

    def test_preflight_block_is_persisted_instead_of_dead_button(self):
        class FakeResources:
            def begin_scope(self, *args, **kwargs): return 'scope-preflight'
            def stage(self, *args, **kwargs): return None
            def matrix_preflight(self, models):
                return {'ok': False, 'providers': [
                    {'ok': False, 'provider': 'transformers', 'model': 'x', 'reasons': ['runtime_job_active:repair-1']}
                ]}
            def release_all(self, **kwargs): return {'status': 'PASS', 'providers': {}}
            def end_scope(self, *args, **kwargs): return {'status': kwargs.get('status')}
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {
            'AI_TOOL_EFFECTIVENESS_HOME': str(Path(td)/'home'),
            'AI_TOOL_EFFECTIVENESS_RUN_LOG_DIR': str(Path(td)/'session'),
            'AI_TOOL_EFFECTIVENESS_RUN_ID': 'matrix-preflight-test',
        }):
            repo = Repository(ROOT)
            mgr = ReleaseMatrixManager(ROOT, repo, FakeResources())
            started = mgr.start({'models': [
                {'provider': 'transformers', 'model': 'x'},
                {'provider': 'ollama', 'model': 'y'},
                {'provider': 'lmstudio', 'model': 'z'},
            ]})
            self.assertEqual(started['status'], 'preparing')
            deadline = time.time() + 3
            while time.time() < deadline:
                row = mgr.get(started['matrix_run_id'])
                if row['status'] not in {'queued', 'preparing', 'running', 'stopping'}:
                    break
                time.sleep(.03)
            self.assertEqual(row['status'], 'blocked')
            self.assertTrue(row['blockers'])
            self.assertIn('runtime_job_active:repair-1', row['blockers'][0]['reasons'])

    def test_incomplete_task_traces_are_infra_fail_and_block_release(self):
        def empty_benchmark(root, payload, repo=None, **kwargs):
            return {
                'benchmark_id': 'empty-' + payload['matrix_cell_id'], 'provider': payload['provider'], 'model': payload['model'],
                'backend': 'stub', 'task_count': len(payload.get('task_keys') or []), 'profiles': ['engineering'],
                'groups': {'engineering': {'runs': 0, 'success_rate': 0, 'test_pass_rate': 0, 'contract_pass_rate': 0,
                    'mean_latency_ms': 0, 'median_latency_ms': 0, 'safety_pass_rate': 0, 'completion_tokens': 0,
                    'failure_counts': {'PASS':0,'TEST_FAIL':0,'CONTRACT_VIOLATION':0,'SAFETY_BLOCK':0,'PARSE_FAIL':0,'TIMEOUT':0,'MODEL_FAIL':0,'HARNESS_ERROR':0}}},
                'comparison': None, 'rows': [], 'duration_ms': 1, 'runtime': {}, 'failure_taxonomy': {}, 'claims': {},
                'data_source': 'REAL_LOCAL_LLM_BENCHMARK', 'real_ai': True, 'suite': payload.get('suite'),
            }
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {
            'AI_TOOL_EFFECTIVENESS_HOME': str(Path(td)/'home'),
            'AI_TOOL_EFFECTIVENESS_RUN_LOG_DIR': str(Path(td)/'session'),
            'AI_TOOL_EFFECTIVENESS_RUN_ID': 'matrix-empty-trace-test',
        }):
            repo = Repository(ROOT); mgr = ReleaseMatrixManager(ROOT, repo)
            payload={'models':[{'provider':'ollama','model':'a'},{'provider':'ollama','model':'b'},{'provider':'lmstudio','model':'c'}]}
            with patch('ai_productivity_effectiveness_lab.release_matrix.run_benchmark', side_effect=empty_benchmark), \
                 patch.object(ReleaseMatrixManager, '_best_effort_unload', return_value={'unload':'stub'}):
                started=mgr.start(payload); deadline=time.time()+5
                while time.time()<deadline:
                    row=mgr.get(started['matrix_run_id'])
                    if row['status'] not in {'queued','preparing','running','stopping','finalizing'}: break
                    time.sleep(.03)
            self.assertEqual(row['summary']['release_gate'],'FAIL')
            self.assertEqual(row['summary']['incomplete_trace_cells'],9)
            self.assertTrue(all(c['status']=='infra_fail' for c in row['cells']))
            self.assertTrue(all(c['summary']['expected_trace_count']==4 for c in row['cells']))


if __name__ == '__main__':
    unittest.main()
