from __future__ import annotations
import json,os,threading,time,uuid
from datetime import datetime,timezone
from pathlib import Path
from .ai_providers import provider_status
from .acceptance import acceptance_state, evidence_index
from .runtime_control import RuntimeControlManager, control_capabilities
from .bias import composition_report,developer_heterogeneity
from .coding_benchmark import run_benchmark
from .coding_tasks import task_catalog
from .capacity_lab import CapacityLabManager
from .local_chat import LocalModelChatManager
from .data import dataset_summary,export_csv,generate_synthetic_dataset
from .experiment import analyze_metric,balance_diagnostics,decision_report,segmented_effects
from .human_import import parse_human_experiment_csv
from .metrics import METRICS,catalog as metric_catalog
from .monitoring import monitoring_snapshot
from .repository import Repository
from .release_matrix import ReleaseMatrixManager
from .resource_supervisor import ResourceSupervisor
from .statistics import power_mde,stddev
from .version import APP_NAME,PROJECT_ID,VERSION
from .yql import analyze_query,catalog as yql_catalog,read_example
class Application:
 def __init__(self,root:Path):
  self.root=root;self.repo=Repository(root);self.seed=20260814;self.rows=generate_synthetic_dataset(6000,self.seed);self.data_source='SYNTHETIC_RCT';self.source_detail='Bundled deterministic telemetry for statistical-methodology validation.';self.latest_report=None;self.latest_ai_benchmark=None;self.started_at=datetime.now(timezone.utc).isoformat();self.run_id=os.environ.get('AI_TOOL_EFFECTIVENESS_RUN_ID') or f'run-{uuid.uuid4().hex[:12]}';self._lock=threading.RLock();self._benchmark_running=False;self.resource_supervisor=ResourceSupervisor(root,self.repo);self.runtime_control=RuntimeControlManager(root,self.repo,self.resource_supervisor);self.resource_supervisor.attach_runtime_control(self.runtime_control);self.release_matrix=ReleaseMatrixManager(root,self.repo,self.resource_supervisor,self.runtime_control);self.capacity_lab=CapacityLabManager(root,self.repo,self.resource_supervisor,self.runtime_control);self.local_chat=LocalModelChatManager(root,self.repo,self.runtime_control);self._export('synthetic_dev_tasks.csv');self.repo.snapshot_system('application.json',{'app_name':APP_NAME,'project_id':PROJECT_ID,'version':VERSION,'run_id':self.run_id,'started_at':self.started_at,'pid':os.getpid(),'data_source':self.data_source});self.repo.write_log('application_started',version=VERSION,run_id=self.run_id,rows=len(self.rows),data_source=self.data_source,home=str(self.repo.home),session_dir=str(self.repo.session_dir))
 def _export(self,name):
  primary=self.repo.data_dir/name;current=self.repo.data_dir/'current_dev_tasks.csv';export_csv(self.rows,primary);export_csv(self.rows,current);self.repo.snapshot_dataset(name,primary);self.repo.snapshot_dataset('current_dev_tasks.csv',current);self.repo.snapshot_dataset('dataset-summary.json',payload={**dataset_summary(self.rows),'data_source':self.data_source,'source_detail':self.source_detail})
 def health(self):return {'status':'ok','project':PROJECT_ID,'name':APP_NAME,'version':VERSION,'pid':os.getpid(),'process_id':os.getpid(),'run_id':self.run_id,'started_at':self.started_at,'data_source':self.data_source}
 def _ai_head(self,r):
  if not r:return None
  ps=r.get('profiles',[]);p='engineering' if 'engineering' in r.get('groups',{}) else (ps[-1] if ps else None);g=r.get('groups',{}).get(p,{})
  return {'benchmark_id':r.get('benchmark_id'),'provider':r.get('provider'),'model':r.get('model'),'backend':r.get('backend'),'runtime':r.get('runtime'),'profile':p,'task_count':r.get('task_count'),'success_rate':g.get('success_rate'),'test_pass_rate':g.get('test_pass_rate'),'mean_latency_ms':g.get('mean_latency_ms'),'failure_counts':g.get('failure_counts'),'data_source':'REAL_LOCAL_LLM_BENCHMARK'}
 def dashboard(self):
  with self._lock:
   r=self.latest_report or decision_report(self.rows,iterations=450);p=r['primary']
   return {'version':VERSION,'data_source':self.data_source,'source_detail':self.source_detail,'is_real_human_data':self.data_source=='REAL_HUMAN_IMPORT','dataset':dataset_summary(self.rows),'verdict':r['verdict'],'rationale':r['rationale'],'primary':{'control_mean':p['raw']['control_mean'],'ai_mean':p['raw']['treatment_mean'],'uplift_pct':p['directional_uplift_pct'],'p_value':p['permutation_p_value'],'ci':p['bootstrap_ci'],'cuped':p.get('cuped')},'balance':r['balance'],'monitoring':monitoring_snapshot(self.rows),'home':str(self.repo.home),'latest_real_ai_benchmark':self._ai_head(self.latest_ai_benchmark)}
 def regenerate(self,rows,seed):
  with self._lock:self.rows=generate_synthetic_dataset(rows,seed);self.seed=seed;self.data_source='SYNTHETIC_RCT';self.source_detail='Bundled deterministic telemetry for statistical-methodology validation.';self.latest_report=None;self._export('synthetic_dev_tasks.csv');self.repo.write_log('dataset_regenerated',rows=len(self.rows),seed=seed,data_source=self.data_source);return {**dataset_summary(self.rows),'data_source':self.data_source}
 def import_human_csv(self,payload):
  text=str(payload.get('csv',''))
  if len(text)>8_000_000:raise ValueError('CSV payload too large')
  rows,info=parse_human_experiment_csv(text)
  with self._lock:self.rows=rows;self.data_source='REAL_HUMAN_IMPORT';self.source_detail='User-imported control-vs-AI developer telemetry. Validate experiment governance and provenance before causal claims.';self.latest_report=None;self._export('imported_human_experiment.csv');self.repo.write_log('human_experiment_imported',rows=len(rows),cohorts=info['cohorts'])
  return {**info,'dataset':dataset_summary(rows)}
 def run_experiment(self,payload):
  metric=str(payload.get('metric','cycle_time_minutes'));iterations=max(200,min(int(payload.get('iterations',800)),5000));mode=str(payload.get('mode','decision'));t=time.perf_counter();result=analyze_metric(self.rows,metric,iterations=iterations,cuped=True) if mode=='metric' else decision_report(self.rows,iterations=iterations)
  if mode!='metric':self.latest_report=result
  e={'experiment_id':f'exp-{uuid.uuid4().hex[:10]}','created_at':datetime.now(timezone.utc).isoformat(),'metric':metric,'mode':mode,'iterations':iterations,'data_source':self.data_source,'duration_ms':round((time.perf_counter()-t)*1000,2),'result':result};self.repo.append_experiment(e);self.repo.write_log('experiment_completed',experiment_id=e['experiment_id'],mode=mode,metric=metric,iterations=iterations,data_source=self.data_source,duration_ms=e['duration_ms']);return e
 def ai_status(self):
  hot=self.resource_supervisor.ensure_lmstudio_hot_async(reason='ai_status')
  providers=provider_status()
  lm=providers.get('lmstudio') or {}
  lm['managed_hot']=bool(hot.get('enabled'))
  lm['recovering']=bool(hot.get('recovering') and not lm.get('available'))
  if lm.get('managed_hot'):
   runtime=lm.setdefault('runtime',{})
   runtime['hot_server_policy']='KEEP_READY'
   runtime['autorecovery']='RECOVERING' if lm.get('recovering') else 'ARMED'
   runtime['note']='LM Studio API is managed as a hot service: model memory may be unloaded, but port 1234 is kept READY and auto-recovered if it drops.'
  return {'data_source':'REAL_LOCAL_LLM_BENCHMARK','real_ai':True,'checked_at':datetime.now(timezone.utc).isoformat(),'providers':providers,'control':control_capabilities(),'latest':self._ai_head(self.latest_ai_benchmark),'safety':'Local Transformers is externalized to Hot Server :8152; LM Studio :1234 is managed as a hot API service; this process never imports torch/transformers for the Local Transformers provider. Evaluator isolates only the requested function; imports/top-level extras are CONTRACT_VIOLATION, risky target code is SAFETY_BLOCK, non-mutation checks are enabled. Best-effort isolation, not a security boundary.'}
 def ai_tasks(self):return task_catalog()

 def runtime_jobs(self,limit=30):return self.runtime_control.list_jobs(limit)
 def runtime_action(self,payload):
  action=str(payload.get('action','')).strip();params=payload.get('params') or {}
  if not isinstance(params,dict):raise ValueError('params_must_be_object')
  self.repo.write_log('runtime_action_requested',action=action,params=self.runtime_control._safe_params(params));return self.runtime_control.start(action,params)
 def acceptance(self):return acceptance_state(self.root,VERSION)
 def evidence(self):return evidence_index(self.root)
 def maturity(self):
  path=self.root/'data'/'maturity_roadmap.json'
  payload=json.loads(path.read_text(encoding='utf-8'))
  acc=acceptance_state(self.root,VERSION)
  cap=self.capacity_lab.latest() or {};chat=self.local_chat.status();summary=cap.get('summary') or {}
  payload['version']=VERSION;payload['server_time_utc']=datetime.now(timezone.utc).isoformat();payload['runtime_jobs']=self.runtime_control.list_jobs(12);payload['levels']=acc['levels'];payload['closed_count']=acc['closed_count'];payload['next_gate']=acc['next_gate']
  payload['operational_now']={'capacity_status':cap.get('status') or 'not_run','best_7b':((summary.get('seven_b_envelope') or {}).get('best_stable_label')),'recommended_daily':summary.get('recommended_label'),'best_quality':summary.get('best_quality_label'),'local_chat_status':chat.get('status'),'local_chat_healthy':chat.get('healthy',False),'local_chat_model':chat.get('model_key'),'note':'Live operational evidence is read from current Capacity Lab and Local Model Chat; formal closure still comes only from Acceptance Center.'}
  return payload
 def run_ai_benchmark(self,payload):
  safe_payload={k:v for k,v in payload.items() if k not in {'api_key','token','secret','password'}}
  with self._lock:
   if self._benchmark_running or self.release_matrix.is_active() or self.capacity_lab.is_active() or self.local_chat.is_active():raise ValueError('ai_workload_already_running')
   self._benchmark_running=True
  provider=str(payload.get('provider','transformers'));model=str(payload.get('model','')).strip();backend=str(payload.get('backend','directml'))
  scope=self.resource_supervisor.begin_scope('real_ai_benchmark',provider=provider,model=model)
  self.repo.write_log('real_ai_benchmark_started',request=safe_payload,provider=provider,model=model,tasks=payload.get('tasks'),resource_scope=scope)
  cleanup=None;success=False
  try:
   self.resource_supervisor.prepare_target(provider,model,scope_id=scope)
   pre=self.resource_supervisor.provider_preflight(provider,model,backend)
   if not pre.get('ok'):raise ValueError('resource_or_provider_preflight_failed:'+','.join(pre.get('reasons') or []))
   enriched=dict(payload);enriched['resource_scope_id']=scope
   r=run_benchmark(self.root,enriched,self.repo,resource_supervisor=self.resource_supervisor);self.latest_ai_benchmark=r;self.repo.append_ai_benchmark(r);self.repo.write_log('real_ai_benchmark_completed',benchmark_id=r['benchmark_id'],provider=r['provider'],model=r['model'],task_count=r['task_count'],duration_ms=r['duration_ms'],groups=r.get('groups'),comparison=r.get('comparison'));success=True;return r
  except Exception as exc:
   self.repo.write_error('real_ai_benchmark_failed',exc,request=safe_payload);raise
  finally:
   try:cleanup=self.resource_supervisor.release_provider(provider,model,reason='benchmark_finally',final=True,scope_id=scope)
   except Exception as exc:self.repo.write_error('benchmark_resource_cleanup_failed',exc,provider=provider,model=model)
   try:self.resource_supervisor.end_scope(scope,status='completed' if success else 'failed',cleanup=cleanup)
   except Exception:pass
   with self._lock:self._benchmark_running=False
 def ai_history(self,limit=20):return self.repo.ai_history(limit)

 def matrix_latest(self):return self.release_matrix.latest() or {'status':'not_run','matrix_run_id':None,'cells':[]}
 def matrix_get(self,matrix_id):return self.release_matrix.get(matrix_id)
 def matrix_start(self,payload):
  with self._lock:
   if self._benchmark_running or self.release_matrix.is_active() or self.capacity_lab.is_active() or self.local_chat.is_active():raise ValueError('ai_workload_already_running')
  self.repo.write_log('release_matrix_requested',models=payload.get('models'),max_new_tokens=payload.get('max_new_tokens'))
  return self.release_matrix.start(payload)
 def matrix_stop(self,matrix_id):return self.release_matrix.stop(matrix_id)
 def capacity_latest(self):return self.capacity_lab.latest() or {'status':'not_run','capacity_run_id':None,'targets':[]}
 def capacity_get(self,run_id):return self.capacity_lab.get(run_id)
 def capacity_start(self,payload):
  with self._lock:
   if self._benchmark_running or self.release_matrix.is_active() or self.capacity_lab.is_active() or self.local_chat.is_active():raise ValueError('ai_workload_already_running')
  self.repo.write_log('capacity_lab_requested',context_length=payload.get('context_length'),max_new_tokens=payload.get('max_new_tokens'))
  return self.capacity_lab.start(payload)
 def capacity_pause(self,run_id):return self.capacity_lab.pause_download(run_id)
 def capacity_resume(self,run_id):return self.capacity_lab.resume_download(run_id)
 def capacity_stop(self,run_id):return self.capacity_lab.stop(run_id)
 def local_chat_status(self):return self.local_chat.status()
 def local_chat_models(self):return self.local_chat.models()
 def local_chat_start(self,payload):
  with self._lock:
   if self._benchmark_running or self.release_matrix.is_active() or self.capacity_lab.is_active():raise ValueError('ai_workload_already_running: stop benchmark/matrix/capacity before Local Model Chat')
  return self.local_chat.start(payload)
 def local_chat_stop(self):return self.local_chat.stop()
 def local_chat_clear(self):return self.local_chat.clear()
 def local_chat_send(self,payload):
  with self._lock:
   if self._benchmark_running or self.release_matrix.is_active() or self.capacity_lab.is_active():raise ValueError('ai_workload_already_running: Local Model Chat is isolated from benchmark/matrix/capacity')
  return self.local_chat.send(payload)
 def resource_status(self):return self.resource_supervisor.status()
 def resource_history(self,limit=60):return self.resource_supervisor.recent(limit)
 def resource_cleanup(self):return self.resource_supervisor.release_all(reason='manual_ui_cleanup')
 def segment(self,metric,segment):
  result=segmented_effects(self.rows,metric,segment);self.repo.write_log('segment_analysis',metric=metric,segment=segment,result=result);return result
 def power(self,payload):
  metric=str(payload.get('metric','cycle_time_minutes'))
  if metric not in METRICS:raise KeyError(metric)
  vals=[METRICS[metric].extractor(r) for r in self.rows if r.cohort=='control'];n=int(payload.get('n_per_group',max(20,len(vals))));x=power_mde(stddev(vals),n);base=sum(vals)/len(vals) if vals else 0;x.update(metric=metric,baseline_mean=base,mde_pct_of_baseline=x['mde_absolute']/abs(base)*100 if base else 0);self.repo.write_log('power_mde_calculated',request=payload,result=x);return x
 def bias(self):return {'composition':composition_report(self.rows),'developer_heterogeneity':developer_heterogeneity(self.rows),'balance':balance_diagnostics(self.rows)}
 def monitoring(self):return monitoring_snapshot(self.rows)
 def metrics(self):return metric_catalog()
 def yql_catalog(self):return yql_catalog(self.root)
 def yql_read(self,name):return read_example(self.root,name)
 def yql_analyze(self,payload):
  query=str(payload.get('query',''));result=analyze_query(query);self.repo.write_log('yql_analyzed',query=query,result=result);return result
 def history(self,limit=20):return self.repo.history(limit)
 def dataset_preview(self,limit=40):return [r.to_dict() for r in self.rows[:max(1,min(limit,200))]]
 def ui_event(self,payload):
  event=str(payload.get('event','ui_event'))[:120];details=payload.get('details') if isinstance(payload.get('details'),dict) else {};self.repo.write_ui_event(event,run_id=self.run_id,details=details);return {'status':'logged','event':event}
 def logging_status(self):
  x=self.repo.logging_status();x.update({'run_id':self.run_id,'version':VERSION});return x
 def handoff_status(self):
  return {'run_id':self.run_id,'version':VERSION,'logging':self.logging_status(),'latest':self.repo.latest_handoff_info()}
 def build_handoff(self):
  # Freeze volatile state immediately before packaging. Never create an ambiguous partial pack.
  if self._benchmark_running or self.release_matrix.is_active() or self.capacity_lab.is_active():raise ValueError('ai_workload_running: дождитесь завершения benchmark/matrix/capacity lab')
  active=[j for j in self.runtime_control.list_jobs(30) if j.get('status') in {'queued','running'}]
  if active:raise ValueError('runtime_job_running: дождитесь завершения runtime operation перед сборкой Handoff ZIP')
  try:self.repo.snapshot_system('health.json',self.health())
  except Exception as exc:self.repo.write_error('handoff_health_snapshot_failed',exc)
  try:self.repo.snapshot_system('runtime-status.json',self.ai_status())
  except Exception as exc:self.repo.write_error('handoff_runtime_snapshot_failed',exc)
  try:self.repo.snapshot_system('acceptance.json',self.acceptance())
  except Exception as exc:self.repo.write_error('handoff_acceptance_snapshot_failed',exc)
  try:self.repo.snapshot_system('maturity.json',self.maturity())
  except Exception as exc:self.repo.write_error('handoff_maturity_snapshot_failed',exc)
  try:self.repo.snapshot_system('logging-status.json',self.logging_status())
  except Exception as exc:self.repo.write_error('handoff_logging_snapshot_failed',exc)
  for name,fn in [('dashboard.json',self.dashboard),('bias.json',self.bias),('monitoring.json',self.monitoring),('metrics.json',self.metrics)]:
   try:self.repo.snapshot_system(name,fn())
   except Exception as exc:self.repo.write_error('handoff_domain_snapshot_failed',exc,snapshot=name)
  self.repo.write_log('handoff_build_started',run_id=self.run_id)
  extras=[]
  for source,arc in [
   (self.repo.reports_dir/'experiment-history.jsonl','managed-reports/experiment-history.jsonl'),
   (self.repo.reports_dir/'real-ai-benchmark-history.jsonl','managed-reports/real-ai-benchmark-history.jsonl'),
   (self.repo.reports_dir/'runtime-control-jobs.json','managed-reports/runtime-control-jobs.json'),
   (self.root/'VERSION','project/VERSION'),
   (self.root/'MANIFEST.sha256','project/MANIFEST.sha256'),
   (self.root/'evidence'/'index.json','project/evidence/index.json'),
  ]:extras.append((source,arc))
  path=self.repo.build_handoff(extras);return {'status':'ready','name':path.name,'size_bytes':path.stat().st_size,'download_url':'/api/handoff/latest','latest':self.repo.latest_handoff_info()}
 def export_report(self):
  r=self.latest_report or decision_report(self.rows,iterations=600);p={'project':PROJECT_ID,'version':VERSION,'created_at':datetime.now(timezone.utc).isoformat(),'data_source':self.data_source,'source_detail':self.source_detail,'dataset':dataset_summary(self.rows),'report':r,'bias':self.bias(),'monitoring':self.monitoring(),'latest_real_ai_benchmark':self.latest_ai_benchmark};path=self.repo.reports_dir/f"effectiveness-report-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json";path.write_text(json.dumps(p,ensure_ascii=False,indent=2),encoding='utf-8');return path
