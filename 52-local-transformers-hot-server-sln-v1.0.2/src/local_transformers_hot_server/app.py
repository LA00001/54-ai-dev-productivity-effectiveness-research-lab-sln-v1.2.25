from __future__ import annotations
import os, sys, json, threading, subprocess, time, shutil
from pathlib import Path
from typing import Any
from .version import VERSION
from .paths import new_session_dir, home
from .store import Store, utc_now
from .registry import RuntimeRegistry
from .worker_client import WorkerClient
from .jobs import Jobs

DEFAULT_MODEL='HuggingFaceTB/SmolLM2-135M-Instruct'

def cached(model:str):
    slug='models--'+model.replace('/','--'); paths=[]
    if os.environ.get('HF_HOME'):paths.append(Path(os.environ['HF_HOME'])/'hub'/slug)
    paths.append(Path.home()/'.cache'/'huggingface'/'hub'/slug)
    return any(p.exists() for p in paths)

class App:
    def __init__(self,root:Path):
        self.root=root;self.started=time.monotonic();self.session=new_session_dir(VERSION);self.store=Store(self.session);self.registry=RuntimeRegistry(self.store);self.worker=WorkerClient(root,self.store);self.jobs=Jobs(self.store);self.idle_unload_seconds=max(60,int(os.environ.get('LOCAL_TRANSFORMERS_IDLE_UNLOAD_SECONDS','300')));self.store.event('server_started',version=VERSION,pid=os.getpid(),home=str(home()),session=str(self.session))
        threading.Thread(target=self._startup_verify,daemon=True).start(); threading.Thread(target=self._idle_watchdog,daemon=True).start()
    def _idle_watchdog(self):
        while True:
            time.sleep(10)
            try:
                snap=self.worker.snapshot()
                if snap.get('model') and float(snap.get('idle_seconds') or 0)>=self.idle_unload_seconds:
                    self.store.event('model_idle_ttl_reached',model=snap.get('model'),idle_seconds=snap.get('idle_seconds'),ttl_seconds=self.idle_unload_seconds)
                    self.worker.stop(reason='idle_ttl')
            except Exception as e:self.store.error('idle_watchdog_failed',e)

    def _startup_verify(self):
        try:self.registry.verify_or_adopt()
        except Exception as e:self.store.error('startup_runtime_verify_failed',e)
    def health(self):
        reg=dict(self.registry.state); w=self.worker.snapshot();
        return {'service':'READY','version':VERSION,'endpoint':'http://127.0.0.1:8152','pid':os.getpid(),'uptime_s':round(time.monotonic()-self.started,1),'runtime':reg,'worker':w,'model':{'state':'LOADED' if w.get('model') else 'UNLOADED','id':w.get('model'),'default':DEFAULT_MODEL,'cached':cached(DEFAULT_MODEL)},'logs':str(self.session),'idle_unload_seconds':self.idle_unload_seconds,'checked_at':utc_now()}
    def models(self):return {'default_model':DEFAULT_MODEL,'models':[{'id':DEFAULT_MODEL,'cached':cached(DEFAULT_MODEL),'loaded':self.worker.model==DEFAULT_MODEL}], 'worker':self.worker.snapshot()}
    def events(self,limit=100):return {'events':self.store.recent_events(limit),'path':str(self.store.events_path)}
    def job_list(self):return self.jobs.list()
    def verify_runtime(self):return self.jobs.start('runtime_verify',lambda progress:(progress(20,'Scanning registered/candidate runtimes'),self.registry.verify_or_adopt(),progress(100,'READY'))[1])
    def install_runtime(self):return self.jobs.start('runtime_install',lambda progress:self.registry.install_canonical(progress))
    def load_model(self,payload):
        model=str(payload.get('model') or DEFAULT_MODEL);allow=bool(payload.get('allow_download',False))
        def fn(progress):
            py=self.registry.python_path()
            if not py: progress(10,'Verifying runtime');self.registry.verify_or_adopt();py=self.registry.python_path()
            if not py: raise RuntimeError('DirectML runtime not verified')
            progress(25,'Starting persistent worker');self.worker.start(py);progress(45,'Loading model');res=self.worker.load(py,model,allow_download=allow);progress(100,'MODEL LOADED');return res
        return self.jobs.start('model_load',fn)
    def unload_model(self):return self.worker.stop(reason='api_unload')
    def generate(self,payload):
        model=str(payload.get('model') or DEFAULT_MODEL);prompts=payload.get('prompts');
        if prompts is None:prompts=[str(payload.get('prompt') or '')]
        prompts=list(map(str,prompts));mx=int(payload.get('max_new_tokens') or 220);allow=bool(payload.get('allow_download',False));gen_to=float(payload.get('generation_timeout_s') or 120)
        py=self.registry.python_path()
        if not py:
            self.registry.verify_or_adopt();py=self.registry.python_path()
        if not py:raise RuntimeError('DirectML runtime not verified')
        correlation_id=str(payload.get('correlation_id') or '') or None
        started=time.perf_counter();msg=self.worker.generate(py,model,prompts,mx,allow_download=allow,generation_timeout_s=gen_to,correlation_id=correlation_id)
        runtime={'engine':'Local Transformers Hot Server','backend':'directml','endpoint':'http://127.0.0.1:8152','server_version':VERSION,'worker':self.worker.snapshot()}
        rows=[]
        for r in msg.get('results') or []:
            r['provider']='transformers'; r['runtime']={**(r.get('runtime') or {}),**runtime}; rows.append(r)
        return {'error':None,'results':rows,'duration_ms':round((time.perf_counter()-started)*1000,2),'runtime':runtime,'correlation_id':correlation_id}
    def resources(self):
        snap=self.worker.snapshot()
        pids=[os.getpid()]
        for candidate in (snap.get('launcher_pid'), snap.get('runtime_pid')):
            if candidate and candidate not in pids:pids.append(int(candidate))
        rows=[]
        if os.name=='nt':
            ps=shutil.which('powershell.exe') or shutil.which('powershell')
            if ps and pids:
                script = "$ids=@(" + ",".join(map(str,pids)) + "); Get-Process | Where-Object {$ids -contains $_.Id} | Select-Object Id,ProcessName,WorkingSet64,CPU | ConvertTo-Json -Compress"
                try:
                    q=subprocess.run([ps,'-NoProfile','-Command',script],capture_output=True,text=True,timeout=10,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0));data=json.loads(q.stdout) if q.stdout.strip() else [];rows=data if isinstance(data,list) else [data]
                except Exception:rows=[]
        return {'controller_pid':os.getpid(),'worker':self.worker.snapshot(),'processes':rows,'logs':str(self.session),'at':utc_now()}
    def close(self):self.worker.stop(reason='server_shutdown');self.store.event('server_stopped')
