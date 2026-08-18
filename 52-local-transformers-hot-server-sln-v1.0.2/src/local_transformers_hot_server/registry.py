from __future__ import annotations
import json, os, sys, subprocess, shutil, threading, time
from pathlib import Path
from typing import Any
from .paths import state_dir, canonical_runtime, local_appdata
from .store import Store, utc_now

class RuntimeRegistry:
    def __init__(self, store:Store):
        self.store=store; self.path=state_dir()/"runtime_registry.json"; self.lock=threading.RLock(); self.state=self._load()
    def _load(self):
        try:return json.loads(self.path.read_text(encoding='utf-8'))
        except:return {'status':'UNREGISTERED','python':None,'last_verified':None,'probe':{}}
    def save(self): self.store.atomic_json(self.path,self.state)
    def python_path(self):
        p=self.state.get('python'); return Path(p) if p and Path(p).is_file() else None
    def candidates(self):
        base=local_appdata(); out=[]
        env=os.environ.get('LOCAL_TRANSFORMERS_RUNTIME_PYTHON','').strip()
        if env: out.append(Path(env))
        rp=self.python_path()
        if rp: out.append(rp)
        out += [
            canonical_runtime()/"Scripts"/"python.exe",
            base/'AgenticAIResearchChatLab'/'runtimes'/'directml-py311'/'Scripts'/'python.exe',
            base/'AIToolEffectivenessResearchLab'/'runtime'/'directml-py311'/'Scripts'/'python.exe',
        ]
        seen=[]
        for p in out:
            s=str(p).lower()
            if s not in [str(x).lower() for x in seen]: seen.append(p)
        return seen
    @staticmethod
    def probe(path:Path,timeout=60):
        result={'python':str(path),'ready':False,'directml':False}
        if not path.is_file(): result['error']='python_not_found'; return result
        code="import json,importlib.util,torch,transformers;print(json.dumps({'torch':torch.__version__,'transformers':transformers.__version__,'directml':bool(importlib.util.find_spec('torch_directml'))}))"
        try:
            p=subprocess.run([str(path),'-c',code],capture_output=True,text=True,timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0)
            if p.returncode!=0: result['error']=(p.stderr or p.stdout)[-2000:]; return result
            data=json.loads(p.stdout.strip().splitlines()[-1]); result.update(data); result['ready']=True; return result
        except Exception as e: result['error']=f'{type(e).__name__}: {e}'; return result
    def verify_or_adopt(self):
        with self.lock:
            self.state['status']='CHECKING'; self.save()
        for p in self.candidates():
            probe=self.probe(p)
            self.store.event('runtime_probe',path=str(p),probe=probe)
            if probe.get('ready') and probe.get('directml'):
                with self.lock:
                    self.state={'status':'VERIFIED','python':str(p),'last_verified':utc_now(),'probe':probe,'canonical':str(canonical_runtime())}
                    self.save()
                self.store.event('runtime_registered',python=str(p),probe=probe)
                return self.state
        with self.lock:
            self.state={'status':'NOT_READY','python':self.state.get('python'),'last_verified':self.state.get('last_verified'),'probe':{},'canonical':str(canonical_runtime())}; self.save()
        return self.state
    def install_canonical(self,progress=None):
        if os.name!='nt': raise RuntimeError('DirectML runtime installer is Windows-only')
        target=canonical_runtime(); target.parent.mkdir(parents=True,exist_ok=True); pyexe=target/'Scripts'/'python.exe'
        bootstrap=[sys.executable]
        if sys.version_info[:2]!=(3,11):
            py=shutil.which('py') or shutil.which('py.exe')
            if not py: raise RuntimeError('Python 3.11 / Windows py launcher not found')
            bootstrap=[py,'-3.11']
        def run(cmd,timeout):
            self.store.event('runtime_command_started',command=cmd)
            p=subprocess.run(cmd,capture_output=True,text=True,timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.store.event('runtime_command_finished',command=cmd,returncode=p.returncode,stdout_tail=(p.stdout or '')[-4000:],stderr_tail=(p.stderr or '')[-4000:])
            if p.returncode: raise RuntimeError((p.stderr or p.stdout)[-1800:])
        if not pyexe.exists():
            if progress:progress(10,'Creating Python 3.11 runtime')
            run(bootstrap+['-m','venv',str(target)],240)
        if progress:progress(25,'Upgrading pip')
        run([str(pyexe),'-m','pip','install','--upgrade','pip','setuptools','wheel'],900)
        if progress:progress(50,'Installing torch-directml')
        run([str(pyexe),'-m','pip','install','torch-directml==0.2.5.dev240914'],1800)
        if progress:progress(72,'Installing Transformers stack')
        run([str(pyexe),'-m','pip','install','transformers==4.57.6','tokenizers==0.22.2','huggingface-hub==0.36.2','safetensors==0.8.0','sentencepiece==0.2.2'],1800)
        if progress:progress(92,'Verifying DirectML')
        probe=self.probe(pyexe,90)
        if not probe.get('ready') or not probe.get('directml'): raise RuntimeError('DirectML verification failed: '+str(probe.get('error') or probe))
        with self.lock:
            self.state={'status':'VERIFIED','python':str(pyexe),'last_verified':utc_now(),'probe':probe,'canonical':str(target)}; self.save()
        if progress:progress(100,'READY')
        return self.state
