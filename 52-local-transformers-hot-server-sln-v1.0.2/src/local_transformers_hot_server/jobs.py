from __future__ import annotations
import threading, uuid
from .store import utc_now
class Jobs:
    def __init__(self,store):self.store=store;self.lock=threading.RLock();self.jobs={}
    def start(self,kind,fn):
        jid=f'{kind}-{uuid.uuid4().hex[:10]}'; row={'job_id':jid,'kind':kind,'status':'queued','progress':0,'message':'queued','started_at':utc_now(),'finished_at':None,'result':None,'error':None};self.jobs[jid]=row;self._persist(row)
        def progress(p,m):row['status']='running';row['progress']=p;row['message']=m;self._persist(row);self.store.event('job_progress',job_id=jid,kind=kind,progress=p,message=m)
        def run():
            try:progress(1,'started');row['result']=fn(progress);row['status']='completed';row['progress']=100;row['message']='completed'
            except Exception as e:row['status']='failed';row['error']=f'{type(e).__name__}: {e}';row['message']=row['error'];self.store.error('job_failed',e,job_id=jid,kind=kind)
            finally:row['finished_at']=utc_now();self._persist(row)
        threading.Thread(target=run,daemon=True).start();return row
    def _persist(self,row):self.store.atomic_json(self.store.root/'jobs'/f"{row['job_id']}.json",row)
    def list(self):return sorted(self.jobs.values(),key=lambda r:r['started_at'],reverse=True)
