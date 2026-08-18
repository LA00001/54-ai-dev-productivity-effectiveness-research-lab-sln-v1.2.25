from __future__ import annotations
import os
from pathlib import Path
from datetime import datetime

APP_NAME = "LocalTransformersHotServer"

def local_appdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or (Path.home()/"AppData"/"Local"))

def home() -> Path:
    p = local_appdata()/APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p

def state_dir() -> Path:
    p=home()/"state"; p.mkdir(parents=True, exist_ok=True); return p

def logs_root() -> Path:
    p=home()/"logs"; p.mkdir(parents=True, exist_ok=True); return p

def new_session_dir(version: str) -> Path:
    run=os.environ.get("LOCAL_TRANSFORMERS_SERVER_RUN_ID") or datetime.now().strftime("session-%Y-%m-%d_%H-%M-%S.%f")[:-3]
    p=logs_root()/f"v{version}"/"sessions"/run
    p.mkdir(parents=True, exist_ok=True)
    return p

def canonical_runtime() -> Path:
    return home()/"runtime"/"directml-py311"
