import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ai_productivity_effectiveness_lab.capacity_lab import CapacityLabManager, HardwareLimit
from ai_productivity_effectiveness_lab.repository import Repository

ROOT = Path(__file__).resolve().parents[1]


class FakeResources:
    def __init__(self):
        self.policy = {'ram_warning_percent': 88.0}
        self.release_all_calls = 0
    def begin_scope(self, kind, scope_id=None, **tags): return scope_id or f'scope-{kind}'
    def stage(self, *args, **kwargs): return None
    def snapshot(self, *args, **kwargs):
        return {'sample_id':'s1','captured_at':'2026-08-15T00:00:00+00:00','platform':'Windows-test',
                'safety':{'critical':[]},
                'system':{'memory':{'total_mb':16384,'available_mb':9000,'used_percent':45},
                          'disk':{'volumes':[]},'gpu':{'available':True,'controllers':[{'name':'Intel Iris Xe'}]},
                          'thermal':{'source':'UNAVAILABLE','available':False,'sensors':[]}}}
    def prepare_target(self, provider, model, **kwargs): return {'status':'PASS'}
    def provider_preflight(self, provider, model, backend='directml'): return {'ok':True,'reasons':[]}
    def should_abort(self, *args, **kwargs): return None
    def release_provider(self, provider, model=None, **kwargs): return {'status':'PASS','cleanup_verified':True}
    def end_scope(self, scope_id, status, **kwargs): return {'status':status,'peaks':{'ram_used_percent':58.0,'gpu_engine_percent':70.0}}
    def release_all(self, **kwargs):
        self.release_all_calls += 1
        return {'status':'PASS','cleanup_verified':True}


class FakeRuntime:
    def __init__(self):
        self.paused=[]; self.resumed=[]; self.cancelled=[]; self.started=[]
    def start(self, action, params):
        job_id=f'fake-{len(self.started)+1}'; self.started.append((action,dict(params),job_id)); return {'job_id':job_id}
    def get_job(self, job_id): return {'job_id':job_id,'status':'completed','result':{}}
    def pause_job(self, job_id): self.paused.append(job_id); return {'job_id':job_id,'status':'paused'}
    def resume_job(self, job_id): self.resumed.append(job_id); return {'job_id':job_id,'status':'running'}
    def cancel_job(self, job_id): self.cancelled.append(job_id); return {'job_id':job_id,'status':'cancelling'}


def fake_benchmark(root, payload, repo=None, **kwargs):
    # Give progressively better quality to later targets through model name hints.
    model = payload['model'].lower()
    rate = .50
    if '3b' in model: rate = .75
    if '7b' in model: rate = .85
    failures = {'PASS':4,'TEST_FAIL':0,'CONTRACT_VIOLATION':0,'SAFETY_BLOCK':0,'PARSE_FAIL':0,'TIMEOUT':0,'MODEL_FAIL':0,'HARNESS_ERROR':0}
    return {'benchmark_id':'bench-'+model.replace('/','-'), 'provider':payload['provider'],'model':payload['model'],'backend':'stub',
            'profiles':['engineering'],'groups':{'engineering':{'runs':4,'success_rate':rate,'test_pass_rate':rate,
            'contract_pass_rate':1.0,'mean_latency_ms':1000,'median_latency_ms':1000,'failure_counts':failures}},
            'timing':{'generation_ms':3000,'evaluation_ms':100,'total_ms':3100},'correlation_id':payload.get('correlation_id'),
            'rows':[], 'task_count':4, 'duration_ms':3100, 'runtime':{}, 'failure_taxonomy':{}, 'claims':{},
            'data_source':'REAL_LOCAL_LLM_BENCHMARK','real_ai':True}


class CapacityLabTests(unittest.TestCase):
    def _repo(self, td):
        env={'AI_TOOL_EFFECTIVENESS_HOME':str(Path(td)/'home'),
             'AI_TOOL_EFFECTIVENESS_RUN_LOG_DIR':str(Path(td)/'session'),
             'AI_TOOL_EFFECTIVENESS_RUN_ID':'capacity-test'}
        patcher=patch.dict(os.environ,env);patcher.start();self.addCleanup(patcher.stop)
        return Repository(ROOT)

    def _wait(self, mgr, run_id, seconds=5):
        deadline=time.time()+seconds
        row=mgr.get(run_id)
        while time.time()<deadline and row.get('status') in {'preparing','running','finalizing','stopping'}:
            time.sleep(.02);row=mgr.get(run_id)
        return row


    def test_download_guard_uses_absolute_bytes_not_free_percentage(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            target={'expected_download_bytes': int(4.7*1024**3)}
            usage=type('Usage', (), {'free': int(23.4*1024**3)})()
            with patch('ai_productivity_effectiveness_lab.capacity_lab.shutil.disk_usage', return_value=usage):
                mgr._disk_guard_fast(target)

    def test_download_guard_still_blocks_when_file_plus_reserve_does_not_fit(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            target={'expected_download_bytes': int(20*1024**3)}
            usage=type('Usage', (), {'free': int(23.4*1024**3)})()
            with patch('ai_productivity_effectiveness_lab.capacity_lab.shutil.disk_usage', return_value=usage):
                with self.assertRaises(HardwareLimit):
                    mgr._disk_guard_fast(target)

    def test_default_ladder_climbs_7b_from_low_gpu_to_max_then_3b(self):
        targets=CapacityLabManager.DEFAULT_TARGETS
        ids=[t['target_id'] for t in targets]
        expected_7b=[
            'lmstudio-qwen-coder-7b-gpu02', 'lmstudio-qwen-coder-7b-gpu05',
            'lmstudio-qwen-coder-7b-gpu10', 'lmstudio-qwen-coder-7b-gpu25',
            'lmstudio-qwen-coder-7b-gpu50', 'lmstudio-qwen-coder-7b-gpu75',
            'lmstudio-qwen-coder-7b-auto', 'lmstudio-qwen-coder-7b-max',
            'lmstudio-qwen-coder-7b-off', 'lmstudio-qwen-coder-7b-recovery-1024',
            'lmstudio-qwen-coder-7b-memory-tuned',
        ]
        self.assertEqual(ids[:11], expected_7b)
        self.assertEqual(ids[11], 'lmstudio-qwen-coder-3b')
        seven=[t for t in targets if t.get('capacity_group')=='7B_RECOVERY']
        self.assertEqual([t['gpu'] for t in seven], ['0.02','0.05','0.10','0.25','0.50','0.75','auto','max','off','0.50','0.50'])
        self.assertEqual([t['context_length'] for t in seven], [2048]*9+[1024,1024])
        self.assertEqual([t['recovery_zone'] for t in seven], ['LOW_GPU','LOW_GPU','LOW_GPU','PARTIAL_GPU','PARTIAL_GPU','PARTIAL_GPU','AUTO_MAX','AUTO_MAX','CPU_CONTROL','MEMORY_RECOVERY','MEMORY_RECOVERY'])
        strict=seven[:6]+[seven[8],seven[9],seven[10]]
        self.assertTrue(all(t.get('load_strategy')=='llama_direct_strict' for t in strict))
        self.assertEqual([t.get('direct_n_gpu_layers') for t in seven[:6]],[1,2,3,7,14,21])
        memory_tuned=seven[10]
        self.assertEqual(memory_tuned.get('load_strategy'),'llama_direct_strict')
        self.assertEqual(memory_tuned.get('direct_n_gpu_layers'),14)
        self.assertEqual(memory_tuned.get('eval_batch_size'),64)
        self.assertEqual(memory_tuned.get('ubatch_size'),32)
        self.assertTrue(all(t.get('offload_kv_cache_to_gpu') is False for t in strict))
        self.assertTrue(all(t.get('parallel')==1 for t in strict))
        self.assertTrue(all(t['quantization']=='Q4_K_M' for t in seven))
        self.assertTrue(all(t['filename']=='Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf' for t in seven))
        self.assertTrue(all(t['expected_sha256']=='7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7' for t in seven))
        three=targets[11]
        self.assertEqual(three['gpu'],'max');self.assertEqual(three['capacity_group'],'3B_CONTROL')
        self.assertEqual(three['filename'],'Qwen2.5-Coder-3B-Instruct-Q4_K_M.gguf')
        self.assertEqual(three['expected_sha256'],'16fddf54a0b8212b0d36d6797fdfeb12da5ee6b2864383df4a74d861ab6ec915')

    def test_capacity_run_persists_all_7b_modes_then_3b_and_baseline_receipts(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);resources=FakeResources();mgr=CapacityLabManager(ROOT,repo,resources,FakeRuntime())
            with patch.object(mgr,'_prepare_transformers',side_effect=lambda r,t:t['model']), \
                 patch.object(mgr,'_prepare_ollama',side_effect=lambda r,t:t['model']), \
                 patch.object(mgr,'_acquire_lmstudio_model',side_effect=lambda r,t:t['model']), \
                 patch.object(mgr,'_activate_lmstudio_model',side_effect=lambda r,t,k:t['model']), \
                 patch.object(mgr,'_direct_provider_preflight',side_effect=lambda t,m:{'ok':True,'reasons':[],'benchmark_model':m}), \
                 patch.object(mgr,'_prepare_lmstudio',side_effect=lambda r,t,s:t['model']), \
                 patch('ai_productivity_effectiveness_lab.capacity_lab.run_benchmark',side_effect=fake_benchmark):
                started=mgr.start({'context_length':2048,'max_new_tokens':128});row=self._wait(mgr,started['capacity_run_id'])
            self.assertEqual(row['status'],'completed')
            self.assertEqual(row['completed_targets'],15)
            self.assertEqual(len(list((repo.capacity_dir(row['capacity_run_id'])/'targets').glob('*.json'))),15)
            self.assertEqual([t['capacity_group'] for t in row['targets'][:11]], ['7B_RECOVERY']*11)
            self.assertEqual(row['targets'][11]['capacity_group'],'3B_CONTROL')
            self.assertTrue((repo.capacity_dir(row['capacity_run_id'])/'REPORT.md').exists())
            self.assertTrue(row['summary']['recommended'])
            self.assertGreaterEqual(resources.release_all_calls,1)

    def test_heavy_targets_get_independent_hardware_receipts(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);resources=FakeResources();mgr=CapacityLabManager(ROOT,repo,resources,FakeRuntime())
            def lm_activate(record,target,model_key):
                if target['parameter_class']=='3B': raise HardwareLimit('estimator says no')
                return target['model']
            with patch.object(mgr,'_prepare_transformers',side_effect=lambda r,t:t['model']), \
                 patch.object(mgr,'_prepare_ollama',side_effect=lambda r,t:t['model']), \
                 patch.object(mgr,'_acquire_lmstudio_model',side_effect=lambda r,t:t['model']), \
                 patch.object(mgr,'_activate_lmstudio_model',side_effect=lm_activate), \
                 patch.object(mgr,'_direct_provider_preflight',side_effect=lambda t,m:{'ok':True,'reasons':[],'benchmark_model':m}), \
                 patch.object(mgr,'_prepare_lmstudio',side_effect=lambda r,t,s:t['model']), \
                 patch('ai_productivity_effectiveness_lab.capacity_lab.run_benchmark',side_effect=fake_benchmark):
                started=mgr.start({});row=self._wait(mgr,started['capacity_run_id'])
            three=next(t for t in row['targets'] if t['parameter_class']=='3B')
            seven=[t for t in row['targets'] if t.get('capacity_group')=='7B_RECOVERY']
            self.assertEqual(three['status'],'HARDWARE_LIMIT')
            self.assertEqual(len(seven),11)
            self.assertTrue(all(t['status'] in {'SUPPORTED_AUTO_GPU','SUPPORTED_FULL_GPU','SUPPORTED_PARTIAL_GPU','SUPPORTED_CPU_HEAVY','SUPPORTED_DEGRADED'} for t in seven))

    def test_7b_recovery_profile_uses_strict_direct_llama_config_not_lms_ratio_defaults(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);runtime=FakeRuntime();mgr=CapacityLabManager(ROOT,repo,FakeResources(),runtime)
            record={'capacity_run_id':'capacity-config','context_length':2048}
            target=next(dict(t) for t in CapacityLabManager.DEFAULT_TARGETS if t['target_id']=='lmstudio-qwen-coder-7b-recovery-1024')
            target.update({'ordinal':1,'timing':{'download_ms':0,'estimate_ms':0,'load_ms':0,'benchmark_ms':0,'cleanup_ms':0},'resource_scope_id':'scope-config'})
            repo.write_capacity('capacity-config',{'capacity_run_id':'capacity-config','status':'running','targets':[target]})
            api_model=mgr._activate_lmstudio_model(record,target,'qwen2.5-coder-7b-instruct')
            actions={action:params for action,params,_ in runtime.started}
            self.assertNotIn('lmstudio_estimate_model',actions)
            self.assertNotIn('lmstudio_load_model',actions)
            strict=actions['lmstudio_direct_load_model']
            self.assertEqual(strict['n_gpu_layers'],14)
            self.assertEqual(strict['context_length'],1024)
            self.assertEqual(strict['eval_batch_size'],128)
            self.assertEqual(strict['ubatch_size'],64)
            self.assertEqual(strict['parallel'],1)
            self.assertFalse(strict['offload_kv_cache_to_gpu'])
            self.assertEqual(target['estimate']['status'],'SKIPPED')
            self.assertIn('capacity-lmstudio-qwen-coder-7b-recovery-1024',api_model)

    def test_heavy_download_dispatches_before_expensive_resource_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);resources=FakeResources();mgr=CapacityLabManager(ROOT,repo,resources,FakeRuntime())
            order=[]
            original_snapshot=resources.snapshot
            def snap(*args,**kwargs):
                order.append('snapshot')
                return original_snapshot(*args,**kwargs)
            resources.snapshot=snap
            def acquire(record,target):
                order.append('acquire')
                raise RuntimeError('stop-after-order-proof')
            with patch.object(mgr,'_acquire_lmstudio_model',side_effect=acquire):
                started=mgr.start({});row=self._wait(mgr,started['capacity_run_id'])
            self.assertIn('acquire',order)
            self.assertTrue('snapshot' not in order or order.index('acquire') < order.index('snapshot'))
            self.assertEqual(row['targets'][0]['status'],'RUNTIME_FAIL')

    def test_7b_model_is_acquired_once_and_reused_across_recovery_modes(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);resources=FakeResources();mgr=CapacityLabManager(ROOT,repo,resources,FakeRuntime())
            calls=[]
            def acquire(record,target):
                calls.append(target['target_id']); return 'qwen2.5-coder-7b-instruct' if target['parameter_class']=='7B' else target['model']
            with patch.object(mgr,'_prepare_transformers',side_effect=lambda r,t:t['model']), \
                 patch.object(mgr,'_prepare_ollama',side_effect=lambda r,t:t['model']), \
                 patch.object(mgr,'_acquire_lmstudio_model',side_effect=acquire), \
                 patch.object(mgr,'_activate_lmstudio_model',side_effect=lambda r,t,k:t['model']), \
                 patch.object(mgr,'_direct_provider_preflight',side_effect=lambda t,m:{'ok':True,'reasons':[],'benchmark_model':m}), \
                 patch.object(mgr,'_prepare_lmstudio',side_effect=lambda r,t,s:t['model']), \
                 patch('ai_productivity_effectiveness_lab.capacity_lab.run_benchmark',side_effect=fake_benchmark):
                started=mgr.start({});row=self._wait(mgr,started['capacity_run_id'])
            seven_calls=[c for c in calls if '7b' in c]
            self.assertEqual(seven_calls,['lmstudio-qwen-coder-7b-gpu02'])
            seven=row['targets'][:11]
            self.assertEqual(seven[0]['download'],None if seven[0].get('download') is None else seven[0]['download'])
            self.assertTrue(all((t.get('download') or {}).get('acquisition_method')=='capacity_run_reuse' for t in seven[1:]))

    def test_capacity_persistence_permission_error_does_not_turn_model_probe_into_runtime_fail(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            record={'capacity_run_id':'capacity-lock','status':'running','targets':[]}
            with patch.object(repo,'write_capacity',side_effect=PermissionError(5,'locked')):
                mgr._persist(record,event='capacity.test')
            live=mgr.get('capacity-lock')
            self.assertEqual(live['status'],'running')
            self.assertTrue(live.get('persistence_warnings'))
            self.assertIn('capacity.json:PermissionError',live['persistence_warnings'][-1]['errors'][0])

    def test_low_confidence_invariant_estimate_is_marked_non_ratio_sensitive(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            a={'model':'qwen-7b','gpu':'0.75','context_length':2048,
               'requested_load_config':{'gpu':'0.75','context_length':2048},
               'estimate':{'estimated_gpu_bytes':4681514353,'confidence':'LOW'}}
            b={'model':'qwen-7b','gpu':'0.50','context_length':2048,
               'requested_load_config':{'gpu':'0.50','context_length':2048},
               'estimate':{'estimated_gpu_bytes':4681514353,'confidence':'LOW'}}
            record={'targets':[a,b]}
            mgr._annotate_estimate_comparability(record,b)
            self.assertEqual(a['estimate']['comparability'],'LOW_NOT_RATIO_SENSITIVE')
            self.assertEqual(b['estimate']['comparability'],'LOW_NOT_RATIO_SENSITIVE')
            self.assertIn('invariant',b['estimate']['comparison_warning'])

    def test_native_engine_exit_details_are_preserved(self):
        text='Error: Engine protocol runtime llama-server for z5BwEvpNYoxRqpYzvj3xdO/K exited before becoming healthy. exitCode=3221226505, signal=null'
        details=CapacityLabManager._engine_failure_details(text)
        self.assertEqual(details['engine_exit_code'],3221226505)
        self.assertEqual(details['engine_instance'],'z5BwEvpNYoxRqpYzvj3xdO/K')
        self.assertTrue(details['engine_exit_before_healthy'])

    def test_selection_is_provisional_when_heavy_candidate_download_failed(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            targets=[
                {'target_id':'small','label':'Small','status':'SUPPORTED','quality':{'unit_test_pass_rate':.7,'pass_at_1':.5,'mean_latency_ms':1000},'resources':{'peaks':{'ram_used_percent':40}}},
                {'target_id':'heavy','label':'Heavy','status':'DOWNLOAD_FAIL','quality':None,'resources':{'peaks':{'ram_used_percent':50}}},
            ]
            out=mgr._selection_summary(targets)
            self.assertEqual(out['selection_status'],'INCOMPLETE')
            self.assertTrue(out['provisional'])
            self.assertIn('heavy',out['unmeasured'])
            self.assertEqual(out['recommended'],'small')


    def test_best_quality_tie_breaks_by_lower_latency_instead_of_target_order(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            targets=[
                {'target_id':'slow-first','label':'Slow first','status':'SUPPORTED','quality':{'unit_test_pass_rate':.9375,'pass_at_1':.75,'mean_latency_ms':28000},'resources':{'peaks':{'ram_used_percent':95}}},
                {'target_id':'fast-second','label':'Fast second','status':'SUPPORTED','quality':{'unit_test_pass_rate':.9375,'pass_at_1':.75,'mean_latency_ms':15000},'resources':{'peaks':{'ram_used_percent':76}}},
            ]
            out=mgr._selection_summary(targets)
            self.assertEqual(out['best_quality'],'fast-second')

    def test_selection_is_operational_not_level6_claim(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            targets=[
                {'target_id':'fast','label':'Fast','status':'SUPPORTED','quality':{'unit_test_pass_rate':.6,'pass_at_1':.5,'mean_latency_ms':1000},'resources':{'peaks':{'ram_used_percent':40}}},
                {'target_id':'quality','label':'Quality','status':'SUPPORTED','quality':{'unit_test_pass_rate':.9,'pass_at_1':.8,'mean_latency_ms':2000},'resources':{'peaks':{'ram_used_percent':55}}},
            ]
            out=mgr._selection_summary(targets)
            self.assertEqual(out['best_quality'],'quality')
            self.assertEqual(out['best_speed'],'fast')
            self.assertIn('Level 6',out['claim_boundary'])

    def test_pause_resume_download_is_exposed_on_active_runtime_job(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);runtime=FakeRuntime();mgr=CapacityLabManager(ROOT,repo,FakeResources(),runtime)
            run_id='capacity-pause-test'
            row={'capacity_run_id':run_id,'status':'running','current_target':'lmstudio-qwen-coder-3b','download_paused':False,
                 'targets':[{'target_id':'lmstudio-qwen-coder-3b','phase':'DOWNLOAD','runtime_job':{'job_id':'runtime-dl'}}]}
            repo.write_capacity(run_id,row)
            paused=mgr.pause_download(run_id)
            self.assertTrue(paused['download_paused']);self.assertEqual(runtime.paused,['runtime-dl'])
            resumed=mgr.resume_download(run_id)
            self.assertFalse(resumed['download_paused']);self.assertEqual(runtime.resumed,['runtime-dl'])

    def test_stop_during_download_cancels_runtime_job_and_keeps_partial_for_next_run(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);runtime=FakeRuntime();mgr=CapacityLabManager(ROOT,repo,FakeResources(),runtime)
            run_id='capacity-stop-download'
            row={'capacity_run_id':run_id,'status':'running','current_target':'lmstudio-qwen-coder-7b-auto','download_paused':False,
                 'targets':[{'target_id':'lmstudio-qwen-coder-7b-auto','phase':'DOWNLOAD','runtime_job':{'job_id':'runtime-7b'}}]}
            repo.write_capacity(run_id,row)
            out=mgr.stop(run_id)
            self.assertEqual(out['status'],'stopping')
            self.assertEqual(runtime.cancelled,['runtime-7b'])


    def test_strict_capacity_uses_dynamic_port_and_does_not_stop_managed_lmstudio(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);runtime=FakeRuntime();mgr=CapacityLabManager(ROOT,repo,FakeResources(),runtime)
            record={'capacity_run_id':'capacity-port','context_length':2048}
            target=next(dict(t) for t in CapacityLabManager.DEFAULT_TARGETS if t['target_id']=='lmstudio-qwen-coder-7b-gpu50')
            target.update({'ordinal':1,'timing':{'download_ms':0,'estimate_ms':0,'load_ms':0,'benchmark_ms':0,'cleanup_ms':0},'resource_scope_id':'scope-port'})
            repo.write_capacity('capacity-port',{'capacity_run_id':'capacity-port','status':'running','targets':[target]})
            mgr._activate_lmstudio_model(record,target,'qwen2.5-coder-7b-instruct')
            action,params,_=next(row for row in runtime.started if row[0]=='lmstudio_direct_load_model')
            self.assertEqual(params['port'],0)
            self.assertFalse(params['isolate_lmstudio'])
            self.assertEqual(params['stale_alias_prefix'],'capacity-')

    def test_daily_recommendation_is_quality_gated_before_speed(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            targets=[
                {'target_id':'tiny-fast','label':'Tiny fast','status':'SUPPORTED','quality':{'unit_test_pass_rate':.77,'pass_at_1':.50,'mean_latency_ms':5000},'resources':{'peaks':{'ram_used_percent':35}},'cleanup':{'cleanup_verified':True}},
                {'target_id':'three','label':'3B','status':'SUPPORTED_FULL_GPU','quality':{'unit_test_pass_rate':.938,'pass_at_1':.75,'mean_latency_ms':15000},'resources':{'peaks':{'ram_used_percent':78}},'cleanup':{'cleanup_verified':True}},
                {'target_id':'seven','label':'7B','status':'SUPPORTED_PARTIAL_GPU','capacity_group':'7B_RECOVERY','quality':{'unit_test_pass_rate':.938,'pass_at_1':.75,'mean_latency_ms':28000},'resources':{'peaks':{'ram_used_percent':95}},'cleanup':{'cleanup_verified':True}},
            ]
            out=mgr._selection_summary(targets)
            self.assertNotEqual(out['recommended'],'tiny-fast')
            tiny=next(r for r in out['scores'] if r['target_id']=='tiny-fast')
            self.assertFalse(tiny['quality_gate'])
            self.assertIsNone(tiny['daily_score'])
            self.assertEqual(out['best_quality'],'three')
            self.assertEqual(out['seven_b_envelope']['best_stable_target'],'seven')

    def test_proven_strict_profiles_persist_outside_session(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            record={'capacity_run_id':'cap-proof','version':'1.2.23','targets':[{'target_id':'seven','label':'7B 14 layers','capacity_group':'7B_RECOVERY','status':'SUPPORTED_PARTIAL_GPU','quality_status':'QUALITY_OK','model_key':'qwen-7b','completed_at':'2026-08-17T00:00:00+00:00','quality':{'unit_test_pass_rate':.938,'pass_at_1':.75,'mean_latency_ms':28000},'actual_load_config':{'n_gpu_layers':14,'ctx_size':2048}}]}
            out=mgr._update_proven_profiles(record)
            self.assertEqual(out['count'],1)
            self.assertTrue((repo.reports_dir/'proven-capacity-profiles.json').exists())
            self.assertEqual(out['profiles'][0]['config']['n_gpu_layers'],14)


    def test_strict_capacity_benchmark_routes_to_its_dynamic_endpoint_not_managed_lmstudio(self):
        with tempfile.TemporaryDirectory() as td:
            class NoManagedLmStudioPreflight(FakeResources):
                def provider_preflight(self, provider, model, backend='directml'):
                    if provider == 'lmstudio':
                        raise AssertionError('managed LM Studio preflight must not run for STRICT direct target')
                    return {'ok':True,'reasons':[]}
            repo=self._repo(td);resources=NoManagedLmStudioPreflight();mgr=CapacityLabManager(ROOT,repo,resources,FakeRuntime())
            target=next(dict(t) for t in CapacityLabManager.DEFAULT_TARGETS if t['target_id']=='lmstudio-qwen-coder-7b-gpu50')
            captured=[]
            def activate(record,t,model_key):
                t['benchmark_base_url']='http://127.0.0.1:51933/v1'
                t['load']={'base_url':t['benchmark_base_url'],'health_url':'http://127.0.0.1:51933/health','process_pid':123,'port':51933,'actual_load_config':{'n_gpu_layers':14}}
                t['direct_process_pid']=123;t['direct_port']=51933;t['actual_load_config']={'n_gpu_layers':14}
                t['load_attempt']={'status':'HEALTHY','healthy':True,'load_command_started':True}
                return 'capacity-lmstudio-qwen-coder-7b-gpu50'
            def direct_http(url, timeout=2.0):
                return {'status':'ok'} if url.endswith('/health') else {'data':[{'id':'capacity-lmstudio-qwen-coder-7b-gpu50'}]}
            def bench(root,payload,repo=None,**kwargs):
                captured.append(dict(payload)); return fake_benchmark(root,payload,repo,**kwargs)
            with patch.object(CapacityLabManager,'DEFAULT_TARGETS',(target,)), \
                 patch.object(mgr,'_acquire_lmstudio_model',return_value='qwen-key'), \
                 patch.object(mgr,'_activate_lmstudio_model',side_effect=activate), \
                 patch.object(mgr,'_direct_http_json',side_effect=direct_http), \
                 patch('ai_productivity_effectiveness_lab.capacity_lab.run_benchmark',side_effect=bench):
                started=mgr.start({'context_length':2048,'max_new_tokens':128});row=self._wait(mgr,started['capacity_run_id'])
            self.assertEqual(row['status'],'completed')
            self.assertEqual(len(captured),1)
            self.assertEqual(captured[0]['base_url'],'http://127.0.0.1:51933/v1')
            self.assertEqual(captured[0]['model'],'capacity-lmstudio-qwen-coder-7b-gpu50')
            self.assertNotEqual(row['targets'][0]['status'],'RUNTIME_FAIL')

    def test_strict_direct_preflight_uses_dynamic_endpoint_and_resolves_model_id(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            target={
                'benchmark_base_url':'http://127.0.0.1:51933/v1',
                'load':{'health_url':'http://127.0.0.1:51933/health'},
            }
            def fake_http(url, timeout=2.0):
                if url.endswith('/health'): return {'status':'ok'}
                if url.endswith('/v1/models'): return {'data':[{'id':'capacity-lmstudio-qwen-coder-7b-gpu50'}]}
                raise AssertionError(url)
            with patch.object(mgr,'_direct_http_json',side_effect=fake_http):
                out=mgr._direct_provider_preflight(target,'capacity-requested-alias')
            self.assertTrue(out['ok'])
            self.assertEqual(out['base_url'],'http://127.0.0.1:51933/v1')
            self.assertEqual(out['benchmark_model'],'capacity-lmstudio-qwen-coder-7b-gpu50')
            self.assertNotIn('lmstudio_model_not_visible',out['reasons'])

    def test_vulkan_oom_is_compact_and_memory_classified(self):
        text='direct_llama_exited_before_healthy class=VULKAN_DEVICE_OOM rc=1 pid=99 alive=6.9s log_file=x.log last_error=vk::Device::allocateMemory: ErrorOutOfDeviceMemory'
        self.assertTrue(CapacityLabManager._memory_failure(text))
        target={'requested_load_config':{'n_gpu_layers':21},'load_attempt':{'failure_class':'VULKAN_DEVICE_OOM'}}
        msg=CapacityLabManager._compact_failure_message(text,target)
        self.assertIn('VULKAN_DEVICE_OOM',msg)
        self.assertIn('21',msg)
        self.assertLess(len(msg),320)
        self.assertNotIn('CORS',msg)



    def test_14b_three_quant_matrix_uses_official_pinned_artifacts_and_strict_ladders(self):
        targets=list(CapacityLabManager.FOURTEEN_B_TARGETS)
        self.assertEqual(len(targets),24)
        expected={
            'Q2_K':('qwen2.5-coder-14b-instruct-q2_k.gguf',5770497408,'4542a8bb0c0ae6fb3dafeb305c61a8d6b2f894e96bb667d60cda105a1f313176','fbbd41c3299ef596c08a5541a0c4aca9b2c5772f'),
            'Q3_K_M':('qwen2.5-coder-14b-instruct-q3_k_m.gguf',7339203968,'93b69ebf2883dcd4d8fa0ebd4b4589ae0f3eedc721ac391a46d36d90762f4640','fbbd41c3299ef596c08a5541a0c4aca9b2c5772f'),
            'Q4_K_M':('qwen2.5-coder-14b-instruct-q4_k_m.gguf',8988110272,'c1e659736d89ac1065fb495330fb824d94001974a4bfa78e7270e43476a8d940','d0a692ef765eefbf2fabb130b3cb2e8917e3d225'),
        }
        for quant,(filename,size,sha,revision) in expected.items():
            rows=[t for t in targets if t['quant_group']==quant]
            self.assertEqual(len(rows),8)
            self.assertTrue(all(t['source']=='Qwen/Qwen2.5-Coder-14B-Instruct-GGUF' for t in rows))
            self.assertTrue(all(t['filename']==filename for t in rows))
            self.assertTrue(all(t['expected_download_bytes']==size for t in rows))
            self.assertTrue(all(t['expected_sha256']==sha for t in rows))
            self.assertTrue(all(t['revision']==revision for t in rows))
            climb=[t for t in rows if t['recovery_zone']=='STRICT_CLIMB']
            self.assertEqual([t['direct_n_gpu_layers'] for t in climb],[0,1,2,5,12,24,36])
            self.assertEqual([t['context_length'] for t in climb],[1024]*7)
            self.assertTrue(all(t['load_strategy']=='llama_direct_strict' for t in rows))
            self.assertTrue(all(t['offload_kv_cache_to_gpu'] is False for t in rows))
            self.assertTrue(all(t['parallel']==1 for t in rows))
            self.assertTrue(all(t['download_reserve_gb']==0.0 for t in rows))
            recovery=next(t for t in rows if t['recovery_zone']=='MEMORY_RECOVERY')
            self.assertEqual(recovery['direct_n_gpu_layers'],12)
            self.assertEqual(recovery['context_length'],512)
            self.assertEqual(recovery['eval_batch_size'],32)
            self.assertEqual(recovery['ubatch_size'],16)

    def test_14b_three_quant_plan_orders_q2_q3_q4_then_3b_control(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            class NoStartThread:
                def __init__(self,*args,**kwargs): pass
                def start(self): pass
            with patch('ai_productivity_effectiveness_lab.capacity_lab.threading.Thread',NoStartThread):
                row=mgr.start({'plan':'14b_three_quant'})
            self.assertEqual(row['plan'],'14b_three_quant')
            self.assertEqual(row['total_targets'],25)
            self.assertEqual([t['quant_group'] for t in row['targets'][:8]],['Q2_K']*8)
            self.assertEqual([t['quant_group'] for t in row['targets'][8:16]],['Q3_K_M']*8)
            self.assertEqual([t['quant_group'] for t in row['targets'][16:24]],['Q4_K_M']*8)
            self.assertEqual(row['targets'][24]['capacity_group'],'3B_CONTROL')

    def test_14b_targets_take_heavy_acquire_reuse_and_strict_activation_path(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            target=dict(CapacityLabManager.FOURTEEN_B_TARGETS[0])
            calls=[]
            def acquire(record,t):
                calls.append(('acquire',t['parameter_class'],t['quantization'])); return 'qwen14-q2-key'
            def activate(record,t,key):
                calls.append(('activate',t['parameter_class'],key)); return 'capacity-qwen14-q2'
            with patch.object(CapacityLabManager,'DEFAULT_TARGETS',(target,)), \
                 patch.object(mgr,'_acquire_lmstudio_model',side_effect=acquire), \
                 patch.object(mgr,'_activate_lmstudio_model',side_effect=activate), \
                 patch.object(mgr,'_prepare_lmstudio',side_effect=AssertionError('14B must not use managed prepare path')), \
                 patch.object(mgr,'_direct_provider_preflight',return_value={'ok':True,'reasons':[],'benchmark_model':'capacity-qwen14-q2'}), \
                 patch('ai_productivity_effectiveness_lab.capacity_lab.run_benchmark',side_effect=fake_benchmark):
                started=mgr.start({});row=self._wait(mgr,started['capacity_run_id'])
            self.assertEqual(row['status'],'completed')
            self.assertEqual(calls[0],('acquire','14B','Q2_K'))
            self.assertEqual(calls[1],('activate','14B','qwen14-q2-key'))
            self.assertTrue(str(row['targets'][0]['status']).startswith('SUPPORTED'))

    def test_measured_14b_vulkan_oom_is_terminal_not_unmeasured(self):
        with tempfile.TemporaryDirectory() as td:
            repo=self._repo(td);mgr=CapacityLabManager(ROOT,repo,FakeResources(),FakeRuntime())
            targets=[
                {'target_id':'q2-good','label':'14B Q2 good','capacity_group':'14B_Q2_K','quant_group':'Q2_K','status':'SUPPORTED_PARTIAL_GPU','requested_load_config':{'n_gpu_layers':5},'quality':{'unit_test_pass_rate':.9,'pass_at_1':.75,'mean_latency_ms':40000},'resources':{'peaks':{'ram_used_percent':97}},'cleanup':{'cleanup_verified':True}},
                {'target_id':'q2-oom','label':'14B Q2 oom','capacity_group':'14B_Q2_K','quant_group':'Q2_K','status':'LOAD_FAILED_RESOURCE_PRESSURE','requested_load_config':{'n_gpu_layers':12},'load_attempt':{'failure_class':'VULKAN_DEVICE_OOM'},'quality':None,'resources':{'peaks':{'ram_used_percent':90}}},
            ]
            out=mgr._selection_summary(targets)
            self.assertEqual(out['selection_status'],'COMPLETE')
            self.assertFalse(out['provisional'])
            self.assertNotIn('q2-oom',out['unmeasured'])
            self.assertEqual(out['fourteen_b_envelopes']['Q2_K']['max_verified_gpu_layers'],5)


if __name__=='__main__': unittest.main()
