import unittest
from unittest.mock import patch, MagicMock

from ai_productivity_effectiveness_lab.runtime_control import RuntimeControlManager, RuntimeJobCancelled, RuntimeHTTPError, _http_json


class RuntimeControlDownloadTests(unittest.TestCase):
    def test_strict_direct_llama_command_removes_aggressive_lmstudio_defaults(self):
        cmd = RuntimeControlManager._direct_llama_command(
            'llama-server.exe', 'model.gguf', 'capacity-test', port=1234, context=2048,
            n_gpu_layers=1, batch_size=128, ubatch_size=64, parallel=1,
            flash_attention=True, kv_offload=False,
        )
        self.assertEqual(cmd[cmd.index('--n-gpu-layers')+1], '1')
        self.assertEqual(cmd[cmd.index('--batch-size')+1], '128')
        self.assertEqual(cmd[cmd.index('--ubatch-size')+1], '64')
        self.assertEqual(cmd[cmd.index('--parallel')+1], '1')
        self.assertIn('--no-kv-offload', cmd)
        self.assertNotIn('--kv-offload', cmd)
        self.assertNotIn('--mlock', cmd)
        self.assertIn('--no-ui', cmd)
        self.assertNotIn('--no-webui', cmd)
        self.assertEqual(cmd[cmd.index('--fit')+1], 'off')
        self.assertEqual(cmd[cmd.index('--threads')+1], '4')
        chat_cmd = RuntimeControlManager._direct_llama_command(
            'llama-server.exe', 'model.gguf', 'chat-test', port=12345, context=1024,
            n_gpu_layers=14, batch_size=64, ubatch_size=32, parallel=1,
            flash_attention=False, kv_offload=True, threads=6, mlock=True, fit='on',
        )
        self.assertEqual(chat_cmd[chat_cmd.index('--threads')+1], '6')
        self.assertEqual(chat_cmd[chat_cmd.index('--fit')+1], 'on')
        self.assertIn('--mlock', chat_cmd)
        self.assertIn('--kv-offload', chat_cmd)
        self.assertIn('--flash-attn', chat_cmd)
        self.assertEqual(chat_cmd[chat_cmd.index('--flash-attn')+1], 'off')

    def test_direct_llama_failure_classifier_distinguishes_vulkan_oom_and_fast_fail(self):
        self.assertEqual(RuntimeControlManager._direct_llama_failure_class(
            'ggml_vulkan: Failed to allocate pinned memory\nvk::Device::allocateMemory: ErrorOutOfDeviceMemory',
            3221226505,
        ), 'VULKAN_DEVICE_OOM')
        self.assertEqual(RuntimeControlManager._direct_llama_failure_class('', 3221226505), 'ENGINE_FAST_FAIL_0xC0000409')
        self.assertEqual(RuntimeControlManager._direct_llama_failure_class('', 1), 'ENGINE_EXIT_1')


    def test_lmstudio_hf_fallback_uses_explicit_huggingface_url_and_quant(self):
        spec = RuntimeControlManager._lmstudio_hf_url(
            'lmstudio-community/Qwen2.5-Coder-3B-Instruct-GGUF', 'Q4_K_M'
        )
        self.assertEqual(
            spec,
            'https://huggingface.co/lmstudio-community/Qwen2.5-Coder-3B-Instruct-GGUF@q4_k_m',
        )

    def test_lmstudio_hf_fallback_preserves_explicit_url(self):
        spec = RuntimeControlManager._lmstudio_hf_url(
            'https://huggingface.co/lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF', 'Q4_K_M'
        )
        self.assertEqual(
            spec,
            'https://huggingface.co/lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF@q4_k_m',
        )


    def test_heavy_model_prefers_verified_cache_registration_before_native(self):
        mgr = RuntimeControlManager.__new__(RuntimeControlManager)
        mgr._event = MagicMock(); mgr.repo = MagicMock()
        mgr._download_hf_resumable = MagicMock(return_value={
            'path': r'C:\cache\Qwen2.5-Coder-3B-Instruct-Q4_K_M.gguf',
            'bytes': 1930000000, 'sha256_verified': True, 'transport': 'verified_local_cache'
        })
        model={'modelKey':'lmstudio-community/Qwen2.5-Coder-3B-Instruct-GGUF/Qwen2.5-Coder-3B-Instruct-Q4_K_M.gguf'}
        mgr._register_verified_gguf = MagicMock(return_value={'method':'direct_catalog_hardlink','model':model,'model_key':model['modelKey']})
        mgr._lmstudio_local_models = MagicMock(return_value=[])
        with patch('ai_productivity_effectiveness_lab.runtime_control._find_lms', return_value='lms.exe'), \
             patch('ai_productivity_effectiveness_lab.runtime_control._http_json') as http_mock:
            out = mgr._action_lmstudio_download_model('job-1', {
                'source': 'lmstudio-community/Qwen2.5-Coder-3B-Instruct-GGUF',
                'quantization': 'Q4_K_M', 'filename': 'Qwen2.5-Coder-3B-Instruct-Q4_K_M.gguf',
                'expected_download_bytes': 1930000000,
                'expected_sha256': '16fddf54a0b8212b0d36d6797fdfeb12da5ee6b2864383df4a74d861ab6ec915',
                'revision': '1f377998982c267a9364c3ff286d69e40af953fe',
                'match_hints': ['qwen2.5','coder','3b','instruct'], 'prefer_direct': True,
            })
        self.assertEqual(out['acquisition_method'], 'verified_cache+direct_catalog_hardlink')
        mgr._download_hf_resumable.assert_called_once(); mgr._register_verified_gguf.assert_called_once()
        http_mock.assert_not_called()

    def test_curl_download_args_are_resume_retry_and_http11_safe(self):
        from pathlib import Path
        args = RuntimeControlManager._curl_download_args(
            r'C:\Windows\System32\curl.exe',
            'https://huggingface.co/repo/resolve/main/model.gguf?download=true',
            Path(r'C:\cache\model.gguf'),
        )
        self.assertIn('--continue-at', args)
        self.assertEqual(args[args.index('--continue-at') + 1], '-')
        self.assertIn('--retry-all-errors', args)
        self.assertIn('--http1.1', args)
        self.assertIn('--output', args)

    def test_resilient_download_uses_range_chunks_first(self):
        from pathlib import Path
        import tempfile
        mgr = RuntimeControlManager.__new__(RuntimeControlManager)
        mgr._event = MagicMock()
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'model.gguf'
            mgr._download_cache_path = MagicMock(return_value=dest)
            mgr._download_hf_curl = MagicMock(side_effect=AssertionError('curl must be fallback only'))
            mgr._download_hf_range_chunks = MagicMock(return_value={
                'transport': 'range_chunks', 'url': 'u', 'remote_bytes': 4, 'resumed': False, 'chunks': 1
            })
            mgr._verify_hf_download = MagicMock(return_value={
                'path': str(dest), 'bytes': 4, 'sha256': None, 'sha256_verified': False
            })
            out = mgr._download_hf_resumable('job-1', 'org/repo', 'model.gguf', 4, '')
        self.assertEqual(out['transport'], 'range_chunks')
        self.assertEqual(out['attempts'], 'range-first')
        mgr._download_hf_range_chunks.assert_called_once()
        mgr._download_hf_curl.assert_not_called()

    def test_complete_verified_cache_is_reused_without_network(self):
        from pathlib import Path
        import tempfile, hashlib
        mgr = RuntimeControlManager.__new__(RuntimeControlManager)
        mgr._event = MagicMock()
        payload = b'valid-current-artifact'
        digest = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'model.gguf'
            dest.write_bytes(payload)
            mgr._download_cache_path = MagicMock(return_value=dest)
            mgr._download_hf_range_chunks = MagicMock(side_effect=AssertionError('network must not run'))
            mgr._download_hf_curl = MagicMock(side_effect=AssertionError('network must not run'))
            out = mgr._download_hf_resumable('job-cache', 'org/repo', 'model.gguf', len(payload), digest, 'deadbeef')
        self.assertEqual(out['transport'], 'verified_local_cache')
        self.assertTrue(out['sha256_verified'])
        mgr._download_hf_range_chunks.assert_not_called()
        mgr._download_hf_curl.assert_not_called()

    def test_hf_resolve_url_pins_immutable_revision(self):
        url = RuntimeControlManager._hf_resolve_url('org/repo', 'model.gguf', 'abc123')
        self.assertIn('/resolve/abc123/model.gguf', url)

    def test_verified_gguf_registration_failure_does_not_enqueue_native_download(self):
        mgr = RuntimeControlManager.__new__(RuntimeControlManager)
        mgr._event = MagicMock(); mgr.repo = MagicMock()
        mgr._download_hf_resumable = MagicMock(return_value={
            'path': r'C:\cache\model.gguf', 'bytes': 100, 'sha256_verified': True, 'transport': 'verified_local_cache'
        })
        mgr._register_verified_gguf = MagicMock(side_effect=RuntimeError('lmstudio_verified_gguf_registration_failed'))
        mgr._lmstudio_local_models = MagicMock(return_value=[])
        with patch('ai_productivity_effectiveness_lab.runtime_control._find_lms', return_value='lms.exe'), \
             patch('ai_productivity_effectiveness_lab.runtime_control._http_json') as http_mock:
            with self.assertRaisesRegex(RuntimeError, 'registration_failed'):
                mgr._action_lmstudio_download_model('job-import', {
                    'source':'org/repo','quantization':'Q4_K_M','filename':'model.gguf',
                    'expected_download_bytes':100,'expected_sha256':'a'*64,'prefer_direct':True,
                })
        mgr._download_hf_resumable.assert_called_once(); mgr._register_verified_gguf.assert_called_once()
        http_mock.assert_not_called()

    def test_verified_gguf_registration_uses_isolated_direct_catalog_hardlink(self):
        from pathlib import Path
        import tempfile
        mgr = RuntimeControlManager.__new__(RuntimeControlManager)
        mgr._event = MagicMock(); mgr.repo = MagicMock()
        mgr._run_command_heartbeat = MagicMock(side_effect=TimeoutError('import timeout'))
        with tempfile.TemporaryDirectory() as td:
            td=Path(td); src=td/'cache'/'model.gguf'; src.parent.mkdir(); src.write_bytes(b'gguf-data')
            root=td/'models'; mgr._lmstudio_models_roots=MagicMock(return_value=[root])
            model={'modelKey':'org/repo/model.gguf','path':'org/repo/model.gguf'}
            mgr._discover_lmstudio_match=MagicMock(return_value=model)
            out=mgr._register_verified_gguf('job-reg','lms.exe',{'path':str(src),'verification':'cached_receipt','sha256':'a'*64},'org/repo','model.gguf',['model'])
            target=root/'ai-effectiveness-lab'/'repo'/'model.gguf'
            self.assertTrue(target.exists()); self.assertTrue(Path(src).exists())
            self.assertEqual(out['method'],'direct_catalog_hardlink')
            self.assertEqual(out['registration_source'],'ai-effectiveness-lab/repo')
            self.assertTrue(Path(src).samefile(target))
            mgr._run_command_heartbeat.assert_not_called()
            self.assertTrue(mgr.repo.write_lmstudio_import_event.called)

    def test_range_chunks_survive_connection_reset_and_retry_only_chunk(self):
        from pathlib import Path
        import tempfile
        import urllib.error

        class FakeResponse:
            status = 206
            def __init__(self, data):
                self._data = data
                self._pos = 0
                self.headers = {'Content-Range': 'bytes 0-9/10', 'Content-Length': '10'}
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, n=-1):
                if self._pos >= len(self._data): return b''
                if n < 0: n = len(self._data) - self._pos
                out = self._data[self._pos:self._pos+n]
                self._pos += len(out)
                return out

        mgr = RuntimeControlManager.__new__(RuntimeControlManager)
        mgr._event = MagicMock()
        mgr._probe_hf_size = MagicMock(return_value=10)
        with tempfile.TemporaryDirectory() as td, \
             patch('ai_productivity_effectiveness_lab.runtime_control.time.sleep', return_value=None), \
             patch('ai_productivity_effectiveness_lab.runtime_control.urllib.request.urlopen',
                   side_effect=[urllib.error.URLError(ConnectionResetError(10054, 'reset')), FakeResponse(b'abcdefghij')]):
            dest = Path(td) / 'model.gguf'
            out = mgr._download_hf_range_chunks('job-1', 'https://example/model.gguf', dest, 10)
            self.assertEqual(dest.read_bytes(), b'abcdefghij')
        self.assertEqual(out['transport'], 'range_chunks')
        self.assertEqual(out['chunks'], 1)
        self.assertTrue(any('Range chunk retry' in c.args[2] for c in mgr._event.call_args_list))


    def test_range_chunks_keep_retrying_beyond_old_eight_attempt_limit(self):
        from pathlib import Path
        import tempfile
        import urllib.error

        class FakeResponse:
            status = 206
            def __init__(self, data):
                self._data=data; self._pos=0
                self.headers={'Content-Range':'bytes 0-9/10','Content-Length':'10'}
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self,n=-1):
                if self._pos >= len(self._data): return b''
                if n < 0: n=len(self._data)-self._pos
                out=self._data[self._pos:self._pos+n]; self._pos += len(out); return out

        mgr=RuntimeControlManager.__new__(RuntimeControlManager)
        mgr._event=MagicMock(); mgr._probe_hf_size=MagicMock(return_value=10)
        mgr._control_gate=MagicMock(); mgr._retry_wait=MagicMock()
        failures=[urllib.error.URLError(ConnectionResetError(10054,'reset')) for _ in range(12)]
        with tempfile.TemporaryDirectory() as td, \
             patch('ai_productivity_effectiveness_lab.runtime_control.urllib.request.urlopen', side_effect=failures+[FakeResponse(b'abcdefghij')]):
            dest=Path(td)/'model.gguf'
            out=mgr._download_hf_range_chunks('job-retry','https://example/model.gguf',dest,10)
            self.assertEqual(dest.read_bytes(),b'abcdefghij')
        self.assertEqual(out['retries'],12)
        self.assertEqual(out['chunks'],1)
        self.assertTrue(any('RETRYING #12' in c.args[2] for c in mgr._event.call_args_list))

    def test_lmstudio_memory_tuned_rest_load_echoes_actual_config(self):
        from types import SimpleNamespace
        mgr=RuntimeControlManager.__new__(RuntimeControlManager)
        mgr._event=MagicMock()
        rest={'status':'loaded','instance_id':'inst-7b-tuned','load_config':{
            'context_length':1024,'eval_batch_size':128,'flash_attention':True,'offload_kv_cache_to_gpu':False
        }}
        procs=[
            SimpleNamespace(returncode=0,stdout='',stderr=''),
            SimpleNamespace(returncode=0,stdout='[{"identifier":"inst-7b-tuned","config":{"context_length":1024}}]',stderr=''),
        ]
        with patch('ai_productivity_effectiveness_lab.runtime_control._find_lms',return_value='lms.exe'), \
             patch('ai_productivity_effectiveness_lab.runtime_control._http_json',return_value=rest) as http_mock, \
             patch('ai_productivity_effectiveness_lab.runtime_control.subprocess.run',side_effect=procs):
            out=mgr._action_lmstudio_load_model('job-tuned',{
                'model_key':'qwen2.5-coder-7b-instruct','gpu':'auto','context_length':1024,
                'identifier':'capacity-7b-tuned','load_strategy':'rest_advanced',
                'eval_batch_size':128,'flash_attention':True,'offload_kv_cache_to_gpu':False,
            })
        body=http_mock.call_args.args[1]
        self.assertEqual(body['model'],'qwen2.5-coder-7b-instruct')
        self.assertEqual(body['context_length'],1024)
        self.assertEqual(body['eval_batch_size'],128)
        self.assertTrue(body['flash_attention']);self.assertFalse(body['offload_kv_cache_to_gpu'])
        self.assertTrue(body['echo_load_config'])
        self.assertEqual(out['identifier'],'inst-7b-tuned')
        self.assertEqual(out['actual_load_config'],rest['load_config'])


    def test_http_json_preserves_lmstudio_http_error_body(self):
        import io
        import urllib.error
        err=urllib.error.HTTPError('http://127.0.0.1:1234/api/v1/models/load',500,'Internal Server Error',{},io.BytesIO(b'{"error":"llama-server crashed during load"}'))
        with patch('ai_productivity_effectiveness_lab.runtime_control.urllib.request.urlopen',side_effect=err):
            with self.assertRaises(RuntimeHTTPError) as ctx:
                _http_json('http://127.0.0.1:1234/api/v1/models/load',{'model':'qwen'},timeout=1)
        self.assertIn('llama-server crashed during load',str(ctx.exception))
        self.assertEqual(ctx.exception.status,500)

    def test_lmstudio_auto_estimate_omits_gpu_flag_for_target_cli_compatibility(self):
        mgr=RuntimeControlManager.__new__(RuntimeControlManager)
        mgr._event=MagicMock()
        mgr._run_command=MagicMock(return_value={'stdout_tail':'Model: qwen\nGPU Offload: 42%\nEstimated GPU Memory: 3.10 GiB\nEstimated Total Memory: 5.00 GiB\nConfidence: LOW\nEstimate: This model may be loaded','stderr_tail':''})
        with patch('ai_productivity_effectiveness_lab.runtime_control._find_lms',return_value='lms.exe'):
            out=mgr._action_lmstudio_estimate_model('job-auto',{'model_key':'qwen','gpu':'auto','context_length':2048})
        cmd=mgr._run_command.call_args.args[1]
        self.assertNotIn('--gpu',cmd)
        self.assertTrue(out['gpu_flag_omitted'])
        self.assertEqual(out['gpu'],'auto')
        self.assertEqual(out['confidence'],'LOW')
        self.assertEqual(out['reported_gpu_offload'],'42%')

    def test_lmstudio_explicit_low_gpu_estimate_keeps_numeric_ratio(self):
        mgr=RuntimeControlManager.__new__(RuntimeControlManager)
        mgr._event=MagicMock()
        mgr._run_command=MagicMock(return_value={'stdout_tail':'GPU Offload: 5%\nEstimated GPU Memory: 1.00 GiB\nEstimated Total Memory: 5.00 GiB\nConfidence: HIGH\nEstimate: This model may be loaded','stderr_tail':''})
        with patch('ai_productivity_effectiveness_lab.runtime_control._find_lms',return_value='lms.exe'):
            out=mgr._action_lmstudio_estimate_model('job-low',{'model_key':'qwen','gpu':'0.05','context_length':2048})
        cmd=mgr._run_command.call_args.args[1]
        self.assertIn('--gpu',cmd)
        self.assertEqual(cmd[cmd.index('--gpu')+1],'0.05')
        self.assertFalse(out['gpu_flag_omitted'])

    def test_lmstudio_auto_cli_load_omits_gpu_flag(self):
        from types import SimpleNamespace
        mgr=RuntimeControlManager.__new__(RuntimeControlManager)
        mgr._event=MagicMock()
        mgr._run_lms_load_command=MagicMock(return_value={'stdout_tail':'loaded','stderr_tail':'','load_progress_max':100,'command_pid':1234})
        procs=[
            SimpleNamespace(returncode=0,stdout='',stderr=''),
            SimpleNamespace(returncode=0,stdout='[{"identifier":"capacity-auto","config":{"context_length":2048}}]',stderr=''),
        ]
        with patch('ai_productivity_effectiveness_lab.runtime_control._find_lms',return_value='lms.exe'), \
             patch('ai_productivity_effectiveness_lab.runtime_control.subprocess.run',side_effect=procs):
            out=mgr._action_lmstudio_load_model('job-auto-load',{'model_key':'qwen','gpu':'auto','context_length':2048,'identifier':'capacity-auto','load_strategy':'cli'})
        cmd=mgr._run_lms_load_command.call_args.args[1]
        self.assertNotIn('--gpu',cmd)
        self.assertTrue(out['gpu_flag_omitted'])
        self.assertEqual(out['gpu_requested'],'auto')

    def test_control_gate_cancel_is_terminal_and_preserves_partial_file_contract(self):
        import threading
        mgr=RuntimeControlManager.__new__(RuntimeControlManager)
        mgr._lock=threading.RLock(); mgr._pause_condition=threading.Condition(mgr._lock)
        mgr._paused_jobs=set(); mgr._cancelled_jobs={'job-stop'}
        with self.assertRaises(RuntimeJobCancelled):
            mgr._control_gate('job-stop')



if __name__ == '__main__':
    unittest.main()
