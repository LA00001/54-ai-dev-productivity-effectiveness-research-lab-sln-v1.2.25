from __future__ import annotations
import json, threading, traceback, hashlib
from pathlib import Path
from datetime import datetime, timezone
from typing import Any

def utc_now(): return datetime.now(timezone.utc).isoformat()

class Store:
    def __init__(self, root: Path):
        self.root=root; root.mkdir(parents=True, exist_ok=True); self.lock=threading.RLock()
        for d in ['events','jobs','worker','errors','resources']:(root/d).mkdir(exist_ok=True)
        self.events_path=root/'events'/'events.jsonl'; self.errors_path=root/'errors'/'errors.jsonl'
    def event(self,event:str,**data):
        row={'ts':utc_now(),'event':event,**data}
        with self.lock, self.events_path.open('a',encoding='utf-8') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
        return row
    def error(self,event:str,exc:BaseException,**data):
        row={'ts':utc_now(),'event':event,'error':f'{type(exc).__name__}: {exc}','traceback':traceback.format_exc(),**data}
        with self.lock, self.errors_path.open('a',encoding='utf-8') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
        return row
    def atomic_json(self,path:Path,payload:Any):
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_name(path.name+f'.{threading.get_ident()}.tmp')
        tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(path)
    def recent_events(self,limit=100):
        if not self.events_path.exists(): return []
        lines=self.events_path.read_text(encoding='utf-8',errors='replace').splitlines()[-limit:]
        out=[]
        for line in lines:
            try:out.append(json.loads(line))
            except:pass
        return out
