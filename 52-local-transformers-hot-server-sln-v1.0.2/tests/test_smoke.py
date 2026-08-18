import json, os, sys, tempfile, unittest, textwrap
from unittest.mock import patch
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from local_transformers_hot_server.store import Store
from local_transformers_hot_server.worker_client import WorkerClient
from local_transformers_hot_server.app import DEFAULT_MODEL, App
from local_transformers_hot_server.registry import RuntimeRegistry
class T(unittest.TestCase):
    def test_default_model(self):self.assertEqual(DEFAULT_MODEL,'HuggingFaceTB/SmolLM2-135M-Instruct')

    def test_server_ready_is_independent_from_model_worker(self):
        with tempfile.TemporaryDirectory() as d:
            import os
            old=os.environ.get('LOCALAPPDATA');os.environ['LOCALAPPDATA']=d
            try:
                with patch.object(RuntimeRegistry,'verify_or_adopt',return_value={'status':'NOT_READY'}):
                    app=App(ROOT)
                    h=app.health()
                self.assertEqual(h['service'],'READY')
                self.assertEqual(h['model']['state'],'UNLOADED')
                self.assertEqual(h['worker']['state'],'STOPPED')
                app.close()
            finally:
                if old is None: os.environ.pop('LOCALAPPDATA',None)
                else: os.environ['LOCALAPPDATA']=old


    def test_new_worker_generation_does_not_consume_stale_queue_frames(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'scripts').mkdir(parents=True)
            (root/'scripts'/'model_worker.py').write_text(textwrap.dedent("""
                import json, os, sys
                print(json.dumps({'ok': True, 'event': 'worker_ready', 'runtime': {'pid': os.getpid(), 'backend': 'test'}}), flush=True)
                for line in sys.stdin:
                    req=json.loads(line)
                    if req.get('cmd')=='shutdown':
                        print(json.dumps({'ok': True, 'event':'shutdown', 'request_id': req.get('request_id')}), flush=True); break
                    print(json.dumps({'ok': True, 'event':'pong', 'request_id': req.get('request_id')}), flush=True)
            """),encoding='utf-8')
            store=Store(root/'logs');client=WorkerClient(root,store)
            client.stdout_q.put(None)  # stale sentinel from a previous generation
            client.start(Path(sys.executable),timeout=10)
            self.assertEqual(client.snapshot()['runtime']['pid'], client.snapshot()['pid'])
            self.assertTrue(client.snapshot()['pid_consistent'])
            msg=client.command({'cmd':'ping'},timeout=5)
            self.assertEqual(msg['event'],'pong')
            client.stop(reason='test')

    def test_store_events(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d));s.event('x',a=1);self.assertEqual(s.recent_events()[-1]['event'],'x')

    def test_redirector_launcher_pid_may_differ_from_runtime_pid(self):
        # Simulate the Windows venv/python redirector: the process spawned by the
        # controller is a launcher that starts the real worker interpreter and
        # simply waits while the child inherits the protocol pipes.
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'scripts').mkdir(parents=True)
            (root/'scripts'/'inner_worker.py').write_text(textwrap.dedent("""
                import json, os, sys
                print(json.dumps({'ok': True, 'event': 'worker_ready', 'runtime': {'pid': os.getpid(), 'backend': 'test'}}), flush=True)
                for line in sys.stdin:
                    req=json.loads(line); rid=req.get('request_id')
                    cmd=req.get('cmd')
                    if cmd=='shutdown':
                        print(json.dumps({'ok': True, 'event':'shutdown', 'request_id': rid}), flush=True); break
                    if cmd=='load':
                        print(json.dumps({'ok': True, 'event':'loaded', 'model':req.get('model'), 'request_id':rid}), flush=True); continue
                    if cmd=='generate_many':
                        rows=[{'text':'def x():\\n    return 1','latency_ms':1.0,'error':None} for _ in req.get('prompts',[])]
                        print(json.dumps({'ok': True, 'event':'generated', 'results':rows, 'request_id':rid, 'correlation_id':req.get('correlation_id')}), flush=True); continue
                    print(json.dumps({'ok': True, 'event':'pong', 'request_id': rid}), flush=True)
            """),encoding='utf-8')
            (root/'scripts'/'model_worker.py').write_text(textwrap.dedent("""
                import subprocess, sys
                p=subprocess.Popen([sys.executable, __file__.replace('model_worker.py','inner_worker.py')], stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr)
                raise SystemExit(p.wait())
            """),encoding='utf-8')
            store=Store(root/'logs');client=WorkerClient(root,store)
            client.start(Path(sys.executable),timeout=10)
            snap=client.snapshot()
            self.assertNotEqual(snap['launcher_pid'], snap['runtime_pid'])
            self.assertEqual(snap['pid_relation'],'redirected')
            self.assertEqual(snap['pid'], snap['runtime_pid'])
            self.assertTrue(snap['pid_consistent'])
            msg=client.command({'cmd':'ping'},timeout=5)
            self.assertEqual(msg['event'],'pong')
            generated=client.generate(Path(sys.executable),'m',['a','b'],32,correlation_id='corr-redirected')
            self.assertEqual(len(generated['results']),2)
            self.assertEqual(client.snapshot()['pid_relation'],'redirected')
            client.stop(reason='test')

    def test_result_cardinality_failure_restarts_once_then_releases_worker(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'scripts').mkdir(parents=True)
            (root/'scripts'/'model_worker.py').write_text(textwrap.dedent("""
                import json, os, sys
                print(json.dumps({'ok': True, 'event': 'worker_ready', 'runtime': {'pid': os.getpid(), 'backend': 'test'}}), flush=True)
                for line in sys.stdin:
                    req=json.loads(line); rid=req.get('request_id'); cmd=req.get('cmd')
                    if cmd=='shutdown':
                        print(json.dumps({'ok': True, 'event':'shutdown', 'request_id': rid}), flush=True); break
                    if cmd=='load':
                        print(json.dumps({'ok': True, 'event':'loaded', 'model':req.get('model'), 'request_id':rid}), flush=True); continue
                    if cmd=='generate_many':
                        print(json.dumps({'ok': True, 'event':'generated', 'results':[], 'request_id':rid, 'correlation_id':req.get('correlation_id')}), flush=True); continue
            """),encoding='utf-8')
            store=Store(root/'logs');client=WorkerClient(root,store)
            with self.assertRaisesRegex(RuntimeError,'worker_protocol_result_count expected=2 actual=0'):
                client.generate(Path(sys.executable),'m',['a','b'],32,correlation_id='corr-cardinality')
            self.assertEqual(client.generation,2)
            self.assertEqual(client.snapshot()['state'],'STOPPED')

if __name__=='__main__':unittest.main()
