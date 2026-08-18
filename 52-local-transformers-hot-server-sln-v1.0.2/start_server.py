from pathlib import Path
import argparse, sys, webbrowser, threading, time
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))
from local_transformers_hot_server.server import serve
p=argparse.ArgumentParser();p.add_argument('--host',default='127.0.0.1');p.add_argument('--port',type=int,default=8152);p.add_argument('--no-browser',action='store_true');a=p.parse_args()
if not a.no_browser:threading.Thread(target=lambda:(time.sleep(1),webbrowser.open(f'http://{a.host}:{a.port}/')),daemon=True).start()
serve(ROOT,a.host,a.port)
