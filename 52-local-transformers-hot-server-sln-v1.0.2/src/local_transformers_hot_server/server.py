from __future__ import annotations
import json, mimetypes, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from .app import App

class Handler(BaseHTTPRequestHandler):
    app:App; root:Path
    def log_message(self,*args):pass
    def _json(self,obj,status=200):
        data=json.dumps(obj,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def _body(self):
        n=int(self.headers.get('Content-Length') or 0);raw=self.rfile.read(n) if n else b'{}';return json.loads(raw.decode() or '{}')
    def do_GET(self):
        path=urllib.parse.urlsplit(self.path).path
        try:
            if path=='/api/health':return self._json(self.app.health())
            if path=='/api/models':return self._json(self.app.models())
            if path=='/api/resources':return self._json(self.app.resources())
            if path=='/api/events':return self._json(self.app.events())
            if path=='/api/jobs':return self._json(self.app.job_list())
            if path=='/' or path=='/index.html':return self._file('ui/index.html')
            if path=='/app.js':return self._file('ui/app.js')
            if path=='/styles.css':return self._file('ui/styles.css')
            return self._json({'error':'not_found'},404)
        except Exception as e:self.app.store.error('http_get_failed',e,path=path);return self._json({'error':f'{type(e).__name__}: {e}'},500)
    def do_POST(self):
        path=urllib.parse.urlsplit(self.path).path
        try:
            body=self._body()
            if path=='/api/runtime/verify':return self._json(self.app.verify_runtime(),202)
            if path=='/api/runtime/install':return self._json(self.app.install_runtime(),202)
            if path=='/api/model/load':return self._json(self.app.load_model(body),202)
            if path=='/api/model/unload':return self._json(self.app.unload_model())
            if path=='/api/generate':return self._json(self.app.generate(body))
            return self._json({'error':'not_found'},404)
        except Exception as e:
            correlation_id = str(body.get('correlation_id') or '') if isinstance(locals().get('body'), dict) else ''
            worker = self.app.worker.snapshot()
            self.app.store.error('http_post_failed',e,path=path,correlation_id=correlation_id or None,worker=worker)
            payload={
                'error':f'{type(e).__name__}: {e}',
                'error_type':type(e).__name__,
                'stage':'generate' if path=='/api/generate' else 'request',
                'server_version':self.app.health().get('version'),
                'worker':worker,
            }
            if correlation_id: payload['correlation_id']=correlation_id
            return self._json(payload,500)
    def _file(self,rel):
        p=self.root/rel
        data=p.read_bytes();self.send_response(200);self.send_header('Content-Type',mimetypes.guess_type(str(p))[0] or 'application/octet-stream');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)

def serve(root:Path,host='127.0.0.1',port=8152):
    app=App(root);Handler.app=app;Handler.root=root;http=ThreadingHTTPServer((host,port),Handler)
    try:http.serve_forever(poll_interval=.3)
    finally:app.close();http.server_close()
