import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from ai_productivity_effectiveness_lab.repository import Repository
from ai_productivity_effectiveness_lab.resource_supervisor import ResourceSupervisor

ROOT = Path(__file__).resolve().parents[1]


class ResourceSupervisorTests(unittest.TestCase):
    def _repo(self, td: str) -> Repository:
        env = {
            'AI_TOOL_EFFECTIVENESS_HOME': str(Path(td) / 'home'),
            'AI_TOOL_EFFECTIVENESS_RUN_LOG_DIR': str(Path(td) / 'session'),
            'AI_TOOL_EFFECTIVENESS_RUN_ID': 'resource-test',
        }
        patcher = patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        return Repository(ROOT)

    def test_ram_pressure_is_nonblocking_but_temperature_can_still_be_critical(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            sup = ResourceSupervisor(ROOT, repo)
            self.addCleanup(sup.close)
            sample = {
                'system': {
                    'memory': {'used_percent': 96.0, 'available_mb': 400, 'pagefile_free_mb': 2000},
                    'disk': {'volumes': [{'drive': 'C:', 'size_bytes': 100 * 1024**3, 'free_bytes': 20 * 1024**3}]},
                    'thermal': {'source': 'LibreHardwareMonitor', 'sensors': [
                        {'name': 'GPU Core', 'hardware': 'GPU', 'sensor_type': 'Temperature', 'value': 93.0}
                    ]},
                }
            }
            result = sup._evaluate_safety(sample)
            self.assertEqual(result['state'], 'CRITICAL')
            self.assertFalse(any('RAM' in x for x in result['critical']))
            self.assertTrue(any('RAM pressure' in x for x in result['warning']))
            self.assertTrue(any('Temperature' in x for x in result['critical']))



    def test_legacy_disk_blocking_policy_keys_are_removed_on_upgrade(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            repo.data_dir.mkdir(parents=True, exist_ok=True)
            (repo.data_dir / 'resource-policy.json').write_text(
                '{"disk_min_free_percent":5.0,"disk_min_free_gb":5.0,"ram_warning_percent":88.0}',
                encoding='utf-8',
            )
            sup = ResourceSupervisor(ROOT, repo)
            self.addCleanup(sup.close)
            self.assertNotIn('disk_min_free_percent', sup.policy)
            self.assertNotIn('disk_min_free_gb', sup.policy)
            self.assertEqual(sup.policy.get('disk_telemetry_warning_gb'), 5.0)

    def test_legacy_ram_headroom_thresholds_are_forced_to_zero_on_upgrade(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            repo.data_dir.mkdir(parents=True, exist_ok=True)
            (repo.data_dir / 'resource-policy.json').write_text(
                '{"ram_critical_percent":95.0,"ram_min_available_mb":512,"pagefile_min_free_mb":512,"pagefile_critical_free_mb":128}',
                encoding='utf-8',
            )
            sup = ResourceSupervisor(ROOT, repo)
            self.addCleanup(sup.close)
            self.assertFalse(sup.policy.get('ram_blocking_enabled'))
            self.assertNotIn('ram_critical_percent', sup.policy)
            self.assertEqual(sup.policy.get('ram_min_available_mb'), 0)
            self.assertFalse(sup.policy.get('pagefile_blocking_enabled'))
            self.assertEqual(sup.policy.get('pagefile_min_free_mb'), 0)
            self.assertEqual(sup.policy.get('pagefile_critical_free_mb'), 0)

    def test_347mb_available_ram_does_not_block_workload(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            sup = ResourceSupervisor(ROOT, repo)
            self.addCleanup(sup.close)
            sample = {
                'system': {
                    'memory': {'used_percent': 95.6, 'available_mb': 347, 'pagefile_total_bytes': 8*1024**3, 'pagefile_free_mb': 64},
                    'disk': {'volumes': []},
                    'thermal': {'source': 'UNAVAILABLE', 'available': False, 'sensors': []},
                }
            }
            result = sup._evaluate_safety(sample)
            self.assertEqual(result['critical'], [])
            self.assertNotEqual(result['state'], 'CRITICAL')
            self.assertTrue(any('347 MB' in x for x in result['informational']))

    def test_provider_preflight_does_not_reject_347mb_available_ram(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            sup = ResourceSupervisor(ROOT, repo)
            self.addCleanup(sup.close)
            sample = {
                'sample_id': 'ram347',
                'safety': sup._evaluate_safety({
                    'system': {
                        'memory': {'used_percent': 95.6, 'available_mb': 347, 'pagefile_total_bytes': 8*1024**3, 'pagefile_free_mb': 64},
                        'disk': {'volumes': []},
                        'thermal': {'source': 'UNAVAILABLE', 'available': False, 'sensors': []},
                    }
                }),
            }
            with patch.object(sup, 'active_runtime_jobs', return_value=[]), \
                 patch('ai_productivity_effectiveness_lab.ai_providers.provider_status', return_value={
                     'lmstudio': {'available': True, 'models': ['qwen-test']}
                 }):
                receipt = sup.provider_preflight('lmstudio', 'qwen-test', snapshot=sample)
            self.assertTrue(receipt['ok'])
            self.assertFalse(any(str(x).startswith('resource:RAM') for x in receipt['reasons']))

    def test_low_disk_percentage_never_blocks_cached_model_workload(self):
        """Regression: 23.4 GiB free on a large C: volume must not abort Capacity Lab."""
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            sup = ResourceSupervisor(ROOT, repo)
            self.addCleanup(sup.close)
            total = 468 * 1024**3
            free = int(23.4 * 1024**3)
            sample = {
                'system': {
                    'memory': {'used_percent': 67.0, 'available_mb': 2700, 'pagefile_free_mb': 4096},
                    'disk': {'volumes': [{'drive': 'C:', 'size_bytes': total, 'free_bytes': free}]},
                    'thermal': {'source': 'UNAVAILABLE', 'available': False, 'sensors': []},
                }
            }
            with patch.object(sup, '_protected_drives', return_value={'C:'}):
                result = sup._evaluate_safety(sample)
            self.assertEqual(result['critical'], [])
            self.assertNotEqual(result['state'], 'CRITICAL')
            self.assertFalse(any('Disk C:' in x for x in result['critical']))
            self.assertFalse(any('5.0%' in x for x in result['informational']))

    def test_unmanaged_recovery_volume_does_not_block_workload(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            sup = ResourceSupervisor(ROOT, repo)
            self.addCleanup(sup.close)
            sample = {
                'system': {
                    'memory': {'used_percent': 40.0, 'available_mb': 4096, 'pagefile_free_mb': 4096},
                    'disk': {'volumes': [
                        {'drive': 'C:', 'size_bytes': 500 * 1024**3, 'free_bytes': 30 * 1024**3},
                        {'drive': 'D:', 'size_bytes': 4 * 1024**3, 'free_bytes': 1 * 1024**3},
                    ]},
                    'thermal': {'source': 'UNAVAILABLE', 'available': False, 'sensors': []},
                }
            }
            with patch.object(sup, '_protected_drives', return_value={'C:'}):
                result = sup._evaluate_safety(sample)
            self.assertEqual(result['state'], 'OK')
            self.assertEqual(result['critical'], [])
            self.assertTrue(any('Unmanaged disk D:' in x for x in result['informational']))

    def test_unavailable_temperature_is_not_fabricated(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            sup = ResourceSupervisor(ROOT, repo)
            self.addCleanup(sup.close)
            sample = {
                'system': {
                    'memory': {'used_percent': 20.0, 'available_mb': 4096, 'pagefile_free_mb': 4096},
                    'disk': {'volumes': [{'drive': 'C:', 'size_bytes': 100 * 1024**3, 'free_bytes': 50 * 1024**3}]},
                    'thermal': {'source': 'UNAVAILABLE', 'available': False, 'sensors': []},
                }
            }
            result = sup._evaluate_safety(sample)
            self.assertEqual(result['state'], 'OK')
            self.assertFalse(result['temperature_available'])

    def test_resource_streams_and_scope_summary_exist(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            sup = ResourceSupervisor(ROOT, repo)
            self.addCleanup(sup.close)
            with patch.object(sup, '_capture_generic', return_value={
                'platform': 'test',
                'system': {'memory': {'used_percent': 10.0, 'available_mb': 8000}, 'disk': {'volumes': []}, 'thermal': {'source': 'UNAVAILABLE', 'available': False, 'sensors': []}},
                'related_processes': [],
            }):
                scope = sup.begin_scope('unit_test', scope_id='scope-test')
                sup.stage(scope, 'running')
                sup.end_scope(scope, 'completed')
            self.assertTrue(repo.resource_samples_path.exists())
            self.assertTrue(repo.resource_events_path.exists())
            self.assertTrue((repo.resource_scopes_dir / 'scope-test' / 'summary.json').exists())


    def test_pagefile_and_extreme_ram_pressure_are_telemetry_only(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            sup = ResourceSupervisor(ROOT, repo)
            self.addCleanup(sup.close)
            sample = {
                'system': {
                    'memory': {'used_percent': 99.9, 'available_mb': 1, 'pagefile_total_bytes': 4*1024**3, 'pagefile_free_mb': 0},
                    'disk': {'volumes': []},
                    'thermal': {'source': 'UNAVAILABLE', 'available': False, 'sensors': []},
                }
            }
            result = sup._evaluate_safety(sample)
            self.assertNotEqual(result['state'], 'CRITICAL')
            self.assertEqual(result['critical'], [])
            self.assertTrue(any('RAM pressure' in x for x in result['warning']))
            self.assertTrue(any('Pagefile free' in x for x in result['informational']))

    def test_command_line_redacts_credential_like_values(self):
        raw = 'python worker.py --api-key=sk-secret --token tok123 PASSWORD=hunter2 --model qwen'
        clean = ResourceSupervisor._redact_command_line(raw)
        self.assertNotIn('sk-secret', clean)
        self.assertNotIn('tok123', clean)
        self.assertNotIn('hunter2', clean)
        self.assertIn('<REDACTED>', clean)
        self.assertIn('--model qwen', clean)

    def test_process_owner_classification(self):
        self.assertEqual(ResourceSupervisor._classify_process({'name':'python.exe','command_line':'python scripts/transformers_worker.py'}), 'legacy_local_transformers_worker')
        self.assertEqual(ResourceSupervisor._classify_process({'name':'python.exe','command_line':'python C:/repo/52-local-transformers-hot-server-sln-v1.0.0/scripts/model_worker.py'}), 'local_transformers_hot_worker')
        self.assertEqual(ResourceSupervisor._classify_process({'name':'ollama.exe','command_line':'ollama serve'}), 'ollama')
        self.assertEqual(ResourceSupervisor._classify_process({'name':'llama-server.exe','command_line':'llama-server --model x'}), 'lmstudio_llama_server')



    def test_lmstudio_scope_gpu_memory_is_pid_scoped_not_host_total(self):
        sample={
            'system':{'cpu':{},'memory':{},'disk':{'io':{}},'network':{'adapters':[]},'thermal':{},'gpu':{'processes':[
                {'pid':111,'dedicated_bytes':0,'shared_bytes':256*1024**2},
                {'pid':999,'dedicated_bytes':0,'shared_bytes':3*1024**3},
            ]}},
            'related_processes':[
                {'pid':111,'resource_owner':'lmstudio_llama_server','gpu_dedicated_bytes':0,'gpu_shared_bytes':256*1024**2,'working_set_bytes':1024},
                {'pid':222,'resource_owner':'ollama','gpu_dedicated_bytes':0,'gpu_shared_bytes':128*1024**2,'working_set_bytes':1024},
            ],
        }
        metrics=ResourceSupervisor._scope_metrics(sample,{'provider':'lmstudio'})
        self.assertEqual(metrics['model_process_gpu_memory_bytes'],256*1024**2)
        self.assertEqual(metrics['tracked_gpu_memory_bytes'],256*1024**2)
        self.assertGreater(metrics['host_gpu_counter_memory_bytes'],3*1024**3)

    def test_llama_server_command_line_is_parsed_as_observed_actual_config(self):
        cmd=r'C:\\Users\\AS\\.lmstudio\\extensions\\backends\\llama.cpp-win-x86_64-vulkan-avx2-2.28.2\\llama-server.exe --model x.gguf --ctx-size 1024 --n-gpu-layers 15 --batch-size 128 --ubatch-size 64 --threads 4 --parallel 4 --flash-attn on --no-kv-offload --split-mode layer --mlock'
        cfg=ResourceSupervisor._parse_llama_server_config(cmd)
        self.assertEqual(cfg['n_gpu_layers'],15)
        self.assertEqual(cfg['ctx_size'],1024)
        self.assertEqual(cfg['batch_size'],128)
        self.assertEqual(cfg['flash_attention'],'on')
        self.assertFalse(cfg['kv_offload'])
        self.assertEqual(cfg['runtime'],'llama.cpp-win-x86_64-vulkan-avx2-2.28.2')

    def test_lmstudio_cleanup_keeps_server_hot_and_only_unloads_models(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            sup = ResourceSupervisor(ROOT, repo)
            self.addCleanup(sup.close)
            fake = type('P', (), {'returncode':0,'stdout':'','stderr':'ok'})()
            with patch('ai_productivity_effectiveness_lab.resource_supervisor._find_lms', return_value='lms.exe'), \
                 patch('ai_productivity_effectiveness_lab.resource_supervisor.subprocess.run', return_value=fake) as run:
                result = sup._release_lmstudio(stop_server=False, escalate=False)
            calls=[c.args[0] for c in run.call_args_list]
            self.assertIn(['lms.exe','unload','--all'],calls)
            self.assertNotIn(['lms.exe','server','stop'],calls)
            self.assertEqual(result['escalated'],[])
            self.assertTrue(result['server_kept_hot'])

    def test_default_policy_keeps_lmstudio_server_hot(self):
        from ai_productivity_effectiveness_lab.resource_supervisor import DEFAULT_POLICY
        self.assertTrue(DEFAULT_POLICY['lmstudio_keep_server_hot'])
        self.assertFalse(DEFAULT_POLICY['lmstudio_stop_server_between_rows'])
        self.assertFalse(DEFAULT_POLICY['lmstudio_final_process_escalation'])

    def test_matrix_preflight_provider_status_regression(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            sup = ResourceSupervisor(ROOT, repo)
            self.addCleanup(sup.close)
            snap={'sample_id':'s1','safety':{'critical':[]},'system':{'memory':{},'disk':{'volumes':[]},'thermal':{'source':'UNAVAILABLE','available':False,'sensors':[]}}}
            status={
                'transformers':{'server_ready':True,'runtime_ready':True,'directml':True,'default_model_cached':True},
                'ollama':{'available':True,'models':['qwen2.5-coder:1.5b']},
                'lmstudio':{'available':True,'models':['qwen2.5-1.5b-instruct']},
            }
            models=[
                {'provider':'transformers','model':'HuggingFaceTB/SmolLM2-135M-Instruct','backend':'directml'},
                {'provider':'ollama','model':'qwen2.5-coder:1.5b'},
                {'provider':'lmstudio','model':'qwen2.5-1.5b-instruct'},
            ]
            with patch.object(sup,'snapshot',return_value=snap), patch('ai_productivity_effectiveness_lab.ai_providers.provider_status',return_value=status):
                result=sup.matrix_preflight(models)
            self.assertTrue(result['ok'])
            self.assertEqual(len(result['providers']),3)

    def test_atomic_json_concurrent_writes(self):
        with tempfile.TemporaryDirectory() as td:
            repo = self._repo(td)
            target = repo.session_dir / 'race' / 'matrix.json'
            errors = []
            def writer(i):
                try:
                    for n in range(20):
                        repo.write_json(target, {'writer': i, 'n': n})
                except Exception as exc:
                    errors.append(exc)
            threads = [threading.Thread(target=writer, args=(i,)) for i in range(6)]
            for t in threads: t.start()
            for t in threads: t.join()
            self.assertEqual(errors, [])
            self.assertTrue(target.exists())

    def test_lmstudio_ps_json_is_source_of_loaded_model_truth(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td); sup=ResourceSupervisor(ROOT,repo); self.addCleanup(sup.close)
            fake=type('P',(),{'returncode':0,'stdout':'[{"identifier":"qwen-test"}]','stderr':''})()
            with patch('ai_productivity_effectiveness_lab.resource_supervisor._find_lms',return_value='lms.exe'), \
                 patch('ai_productivity_effectiveness_lab.resource_supervisor.subprocess.run',return_value=fake):
                result=sup._lmstudio_loaded_models()
            self.assertTrue(result['available'])
            self.assertEqual(result['models'][0]['identifier'],'qwen-test')


if __name__ == '__main__':
    unittest.main()
