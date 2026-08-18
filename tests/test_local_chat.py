import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ai_productivity_effectiveness_lab.local_chat import LocalModelChatManager, PRESETS
from ai_productivity_effectiveness_lab.repository import Repository


class FakeRuntime:
    def __init__(self):
        self.jobs = {}
        self.started = []
        self.counter = 0

    def start(self, action, params):
        self.counter += 1
        job_id = f'runtime-{self.counter}'
        self.started.append((action, dict(params)))
        self.jobs[job_id] = {
            'job_id': job_id, 'action': action, 'status': 'running', 'progress': 25,
            'message': 'starting', 'result': None, 'error': None,
        }
        return dict(self.jobs[job_id])

    def get_job(self, job_id):
        return dict(self.jobs[job_id])

    def _lmstudio_local_models(self, lms, timeout_s=20):
        return [
            {'modelKey': 'ai-effectiveness-lab/Qwen2.5-Coder-7B-Instruct-GGUF/Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf', 'displayName': 'Qwen2.5-Coder 7B'},
            {'modelKey': 'ai-effectiveness-lab/Qwen2.5-Coder-3B-Instruct-GGUF/Qwen2.5-Coder-3B-Instruct-Q4_K_M.gguf', 'displayName': 'Qwen2.5-Coder 3B'},
        ]

    @staticmethod
    def _lmstudio_model_key(row):
        return row.get('modelKey', '')


class LocalModelChatTests(unittest.TestCase):
    def make(self):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        repo = Repository(root)
        runtime = FakeRuntime()
        mgr = LocalModelChatManager(root, repo, runtime)
        return td, mgr, runtime

    def test_proven_50_percent_preset_is_14_layers_kv_ram(self):
        p = PRESETS['7b-50']
        self.assertEqual(p['n_gpu_layers'], 14)
        self.assertEqual(p['context_length'], 2048)
        self.assertEqual(p['eval_batch_size'], 128)
        self.assertEqual(p['ubatch_size'], 64)
        self.assertEqual(p['parallel'], 1)
        self.assertFalse(p['offload_kv_cache_to_gpu'])

    @patch('ai_productivity_effectiveness_lab.local_chat._find_lms', return_value='lms.exe')
    def test_model_discovery_prefers_qwen_coder_7b(self, _find):
        td, mgr, runtime = self.make()
        try:
            row = mgr.models()
            self.assertTrue(row['available'])
            self.assertIn('7B', row['models'][0]['label'])
            self.assertIn('7B', row['recommended'])
        finally:
            td.cleanup()

    def test_start_uses_dedicated_port_and_does_not_isolate_managed_lmstudio(self):
        td, mgr, runtime = self.make()
        try:
            row = mgr.start({
                'model_key': 'qwen-7b.gguf', 'n_gpu_layers': 14, 'context_length': 2048,
                'eval_batch_size': 128, 'ubatch_size': 64, 'parallel': 1, 'threads': 4,
                'flash_attention': True, 'offload_kv_cache_to_gpu': False, 'port': 12345,
            })
            self.assertEqual(row['status'], 'loading')
            action, params = runtime.started[-1]
            self.assertEqual(action, 'lmstudio_direct_load_model')
            self.assertEqual(params['n_gpu_layers'], 14)
            self.assertEqual(params['port'], 12345)
            self.assertFalse(params['isolate_lmstudio'])
            self.assertEqual(params['stale_alias_prefix'], 'chat-')
        finally:
            td.cleanup()

    def test_completed_load_becomes_running_and_send_preserves_history(self):
        td, mgr, runtime = self.make()
        try:
            mgr.start({'model_key': 'qwen-7b.gguf', 'n_gpu_layers': 14})
            job_id = runtime.started and mgr._state['job_id']
            runtime.jobs[job_id].update({
                'status': 'completed', 'progress': 100, 'message': 'done',
                'result': {
                    'base_url': 'http://127.0.0.1:12345/v1', 'process_pid': 321,
                    'identifier': 'chat-test', 'actual_load_config': {'n_gpu_layers': 14, 'ctx_size': 2048, 'kv_offload': False},
                },
            })
            calls = []
            def fake_http(url, payload=None, timeout=15):
                calls.append((url, payload))
                if url.endswith('/health'):
                    return {'status': 'ok'}
                return {'choices': [{'message': {'content': 'Привет!'}, 'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 8, 'completion_tokens': 3, 'total_tokens': 11}}
            with patch('ai_productivity_effectiveness_lab.local_chat._http_json', side_effect=fake_http):
                status = mgr.status()
                self.assertTrue(status['healthy'])
                result = mgr.send({'message': 'Привет', 'system_prompt': 'Отвечай по-русски', 'temperature': .2, 'top_p': .9, 'max_tokens': 64})
                self.assertEqual(result['message']['content'], 'Привет!')
                self.assertEqual(len(result['status']['messages']), 2)
                request = next(payload for url, payload in calls if url.endswith('/chat/completions'))
                self.assertEqual(request['messages'][0]['role'], 'system')
                self.assertEqual(request['messages'][-1]['content'], 'Привет')
        finally:
            td.cleanup()

    def test_stop_scans_only_chat_aliases(self):
        td, mgr, runtime = self.make()
        try:
            mgr._state.update({'status': 'running', 'process_pid': 777, 'base_url': 'http://127.0.0.1:12345/v1'})
            row = mgr.stop()
            self.assertEqual(row['status'], 'stopping')
            action, params = runtime.started[-1]
            self.assertEqual(action, 'lmstudio_direct_stop')
            self.assertEqual(params['pid'], 777)
            self.assertEqual(params['stale_alias_prefix'], 'chat-')
        finally:
            td.cleanup()


if __name__ == '__main__':
    unittest.main()
