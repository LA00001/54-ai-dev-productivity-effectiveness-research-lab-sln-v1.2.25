from __future__ import annotations

import json
import os
import shutil
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class GenerationResult:
    text: str
    latency_ms: float
    provider: str
    model: str
    error: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    runtime: dict[str, Any] | None = None
    error_kind: str | None = None
    correlation_id: str | None = None


class ProviderHTTPError(RuntimeError):
    """HTTP/provider failure with the response body preserved for forensics."""

    def __init__(self, url: str, status: int, detail: str, body_preview: str = '', correlation_id: str | None = None):
        self.url = url
        self.status = int(status)
        self.detail = detail
        self.body_preview = body_preview[:8000]
        self.correlation_id = correlation_id
        super().__init__(f'HTTP {status} from {url}: {detail}' + (f' [correlation_id={correlation_id}]' if correlation_id else ''))


def _request(
    url: str, payload: dict | None = None, timeout: float = 8,
    *, headers: dict[str, str] | None = None, correlation_id: str | None = None,
) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    merged = {'Content-Type': 'application/json'}
    if headers:
        merged.update(headers)
    if correlation_id:
        merged['X-Correlation-ID'] = correlation_id
    req = urllib.request.Request(url, data=data, headers=merged)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode('utf-8', errors='replace')
            return json.loads(raw or '{}')
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(8000).decode('utf-8', errors='replace')
        except Exception:
            raw = ''
        detail = raw.strip() or str(exc.reason or exc)
        try:
            parsed = json.loads(raw) if raw else {}
            if isinstance(parsed, dict):
                detail = str(parsed.get('detail') or parsed.get('error') or parsed.get('message') or detail)
        except Exception:
            pass
        raise ProviderHTTPError(url, int(exc.code), detail, raw, correlation_id) from exc


LOCAL_TRANSFORMERS_SERVER = os.environ.get("AI_TOOL_EFFECTIVENESS_TRANSFORMERS_SERVER", "http://127.0.0.1:8152").rstrip("/")
LOCAL_TRANSFORMERS_MIN_VERSION = (1, 0, 2)

def _version_tuple(value: Any) -> tuple[int, ...]:
    parts = []
    for part in str(value or "").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)

def _transformers_server_compatible(version: Any) -> bool:
    current = _version_tuple(version)
    return bool(current and current >= LOCAL_TRANSFORMERS_MIN_VERSION)

def _transformers_server_health(timeout: float = 1.2) -> dict[str, Any]:
    return _request(LOCAL_TRANSFORMERS_SERVER + "/api/health", timeout=timeout)

def _transformers_server_row(model: str) -> dict[str, Any]:
    try:
        health = _transformers_server_health()
        runtime = health.get("runtime") or {}
        probe = runtime.get("probe") or {}
        worker = health.get("worker") or {}
        model_state = health.get("model") or {}
        server_ready = health.get("service") == "READY"
        runtime_ready = runtime.get("status") == "VERIFIED"
        server_version = health.get("version")
        compatible = _transformers_server_compatible(server_version)
        return {
            "available": bool(server_ready and runtime_ready and compatible),
            "compatible": compatible,
            "required_server_version": ".".join(map(str, LOCAL_TRANSFORMERS_MIN_VERSION)),
            "server_ready": bool(server_ready),
            "runtime_ready": bool(runtime_ready),
            "endpoint": LOCAL_TRANSFORMERS_SERVER,
            "python": runtime.get("python"),
            "runtime_probe": probe,
            "directml": bool(probe.get("directml")),
            "default_model": model_state.get("default") or model,
            "default_model_cached": bool(model_state.get("cached")),
            "model_state": model_state.get("state") or "UNLOADED",
            "loaded_model": model_state.get("id"),
            "worker": worker,
            "runtime": {
                "engine": "Local Transformers Hot Server",
                "backend": "server_managed_directml_worker",
                "endpoint": LOCAL_TRANSFORMERS_SERVER,
                "server_version": server_version,
                "server_state": health.get("service"),
                "runtime_state": runtime.get("status"),
                "model_state": model_state.get("state") or "UNLOADED",
                "worker_state": worker.get("state") or "STOPPED",
                "note": ("Главный проект работает только через localhost API :8152. MODEL UNLOADED — нормальное состояние; server READY от этого не меняется." if compatible else f"Hot Server {server_version or 'UNKNOWN'} устарел; требуется v{'.'.join(map(str, LOCAL_TRANSFORMERS_MIN_VERSION))}+ для исправленного IPC-протокола."),
            },
            "control": {
                "verify_action": "transformers_verify",
                "install_action": "transformers_install",
                "load_action": "transformers_load_model",
                "download_action": "transformers_download_model",
                "unload_action": "transformers_unload_model",
            },
            "real_ai": True,
        }
    except Exception as exc:
        return {
            "available": False, "server_ready": False, "runtime_ready": False,
            "endpoint": LOCAL_TRANSFORMERS_SERVER, "python": None, "runtime_probe": {},
            "directml": False, "default_model": model, "default_model_cached": False,
            "model_state": "UNKNOWN", "loaded_model": None, "worker": {},
            "runtime": {
                "engine": "Local Transformers Hot Server", "backend": "localhost_api",
                "endpoint": LOCAL_TRANSFORMERS_SERVER, "server_state": "OFFLINE",
                "runtime_state": "UNKNOWN", "model_state": "UNKNOWN",
                "note": "Запустите отдельный проект 52 · Local Transformers Hot Server. Главный проект не импортирует torch/transformers.",
                "error": f"{type(exc).__name__}: {exc}",
            },
            "control": {"verify_action":"transformers_verify","install_action":"transformers_install","load_action":"transformers_load_model","download_action":"transformers_download_model","unload_action":"transformers_unload_model"},
            "real_ai": True,
        }

def _find_ollama_cli() -> str | None:
    direct = shutil.which("ollama") or shutil.which("ollama.exe")
    if direct:
        return direct
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates = [local / "Programs" / "Ollama" / "ollama.exe", local / "Ollama" / "ollama.exe"]
    return next((str(path) for path in candidates if path.is_file()), None)


def _find_lmstudio_cli() -> str | None:
    direct = shutil.which("lms") or shutil.which("lms.exe") or shutil.which("lms.cmd")
    if direct:
        return direct
    home = Path(os.environ.get("USERPROFILE") or str(Path.home()))
    candidates = [home / ".lmstudio" / "bin" / "lms.exe", home / ".lmstudio" / "bin" / "lms.cmd", home / ".lmstudio" / "bin" / "lms"]
    return next((str(path) for path in candidates if path.is_file()), None)


def _ollama_runtime_status() -> dict[str, Any]:
    """Best-effort status. Never guesses CUDA/DirectML from the UI selection."""
    result: dict[str, Any] = {
        'engine': 'Ollama',
        'backend': 'managed_by_ollama',
        'note': 'Hardware placement is controlled by Ollama, not the Transformers backend selector.',
        'running_models': [],
    }
    try:
        current = _request('http://127.0.0.1:11434/api/ps', timeout=1.2)
        for model in current.get('models', []):
            result['running_models'].append({
                'name': model.get('name') or model.get('model'),
                'size': model.get('size'),
                'size_vram': model.get('size_vram'),
                'details': model.get('details', {}),
                'expires_at': model.get('expires_at'),
            })
    except Exception:
        # /api/ps is enrichment only; /api/tags remains the availability check.
        pass
    return result


def runtime_snapshot(provider: str, model: str, base: dict[str, Any] | None = None) -> dict[str, Any]:
    result = dict(base or {})
    if provider == 'transformers':
        try:
            h = _transformers_server_health(timeout=1.2)
            result.update({
                'engine':'Local Transformers Hot Server', 'backend':'server_managed_directml_worker',
                'endpoint':LOCAL_TRANSFORMERS_SERVER, 'server_version':h.get('version'),
                'server_state':h.get('service'), 'runtime_state':(h.get('runtime') or {}).get('status'),
                'worker':h.get('worker'), 'model_state':(h.get('model') or {}).get('state'),
            })
        except Exception as exc:
            result.update({'engine':'Local Transformers Hot Server','backend':'localhost_api','endpoint':LOCAL_TRANSFORMERS_SERVER,'error':f'{type(exc).__name__}: {exc}'})
    elif provider == 'ollama':
        result.setdefault('engine', 'Ollama'); result['backend'] = 'managed_by_ollama'
        result.setdefault('note', 'Hardware placement is controlled by Ollama; this benchmark does not relabel it as DirectML.')
        try:
            current = _request('http://127.0.0.1:11434/api/ps', timeout=1.5)
            match = next((m for m in current.get('models', []) if (m.get('name') or m.get('model')) == model), None)
            if match: result['running_model'] = {'name':match.get('name') or match.get('model'),'size':match.get('size'),'size_vram':match.get('size_vram'),'details':match.get('details',{}),'expires_at':match.get('expires_at')}
        except Exception: pass
    elif provider == 'lmstudio':
        if str(result.get('backend') or '') == 'direct_strict_llama_cpp':
            result.setdefault('engine', 'LM Studio bundled llama.cpp')
            result.setdefault('note', 'Direct STRICT endpoint; GPU layers/KV/batch are controlled by the Capacity profile, not LM Studio managed defaults.')
        else:
            result.setdefault('engine', 'LM Studio'); result['backend'] = 'managed_by_lmstudio'; result.setdefault('note','Hardware placement is controlled by LM Studio.')
    return result


def provider_status(model: str = 'HuggingFaceTB/SmolLM2-135M-Instruct') -> dict[str, Any]:
    # Local Transformers is intentionally an external hot service. This endpoint is
    # fast and never imports torch/transformers inside the main application.
    out: dict[str, Any] = {'transformers': _transformers_server_row(model)}

    try:
        tags = _request('http://127.0.0.1:11434/api/tags', timeout=1.2)
        out['ollama'] = {
            'available': True, 'endpoint': 'http://127.0.0.1:11434',
            'models': [m.get('name', '') for m in tags.get('models', [])],
            'runtime': _ollama_runtime_status(),
            'control': {'cli': _find_ollama_cli(), 'start_action': 'ollama_start', 'pull_action': 'ollama_pull', 'unload_action': 'ollama_unload'},
            'real_ai': True,
        }
    except Exception:
        out['ollama'] = {
            'available': False, 'endpoint': 'http://127.0.0.1:11434', 'models': [],
            'runtime': {'engine':'Ollama','backend':'managed_by_ollama','note':'Ollama is not reachable.','running_models':[]},
            'control': {'cli': _find_ollama_cli(), 'start_action': 'ollama_start', 'pull_action': 'ollama_pull', 'unload_action': 'ollama_unload'},
            'real_ai': True,
        }

    try:
        models = _request('http://127.0.0.1:1234/v1/models', timeout=1.2)
        out['lmstudio'] = {
            'available': True, 'endpoint': 'http://127.0.0.1:1234/v1',
            'models': [m.get('id', '') for m in models.get('data', [])],
            'runtime': {'engine':'LM Studio','backend':'managed_by_lmstudio','note':'Hardware placement is controlled by LM Studio, not the Transformers backend selector.'},
            'control': {'cli': _find_lmstudio_cli(), 'start_action':'lmstudio_start'}, 'real_ai': True,
        }
    except Exception:
        out['lmstudio'] = {
            'available': False, 'endpoint':'http://127.0.0.1:1234/v1','models':[],
            'runtime': {'engine':'LM Studio','backend':'managed_by_lmstudio','note':'LM Studio is not reachable.'},
            'control': {'cli': _find_lmstudio_cli(), 'start_action':'lmstudio_start'}, 'real_ai': True,
        }
    return out


def generate_many(
    root: Path, provider: str, model: str, prompts, backend: str = 'directml',
    max_new_tokens: int = 220, allow_download: bool = False,
    progress_path: Path | None = None, generation_timeout_s: float = 120.0, heartbeat=None,
    correlation_id: str | None = None, base_url: str | None = None,
) -> list[GenerationResult]:
    prompts = list(prompts)
    if provider == 'transformers':
        correlation_id = correlation_id or ('lt-' + uuid.uuid4().hex[:16])
        payload = {
            'model': model, 'prompts': prompts, 'max_new_tokens': max_new_tokens,
            'allow_download': bool(allow_download), 'generation_timeout_s': float(generation_timeout_s),
            'correlation_id': correlation_id,
        }
        overall = max(240.0, (float(generation_timeout_s) + 45.0) * max(1, len(prompts)) + 120.0)
        batch_started = time.perf_counter()
        if heartbeat:
            try: heartbeat({'event':'hot_server_request_started','endpoint':LOCAL_TRANSFORMERS_SERVER,'prompts':len(prompts),'correlation_id':correlation_id})
            except Exception: pass
        try:
            response = _request(LOCAL_TRANSFORMERS_SERVER + '/api/generate', payload, timeout=overall, correlation_id=correlation_id)
            if response.get('error'):
                raise ProviderHTTPError(LOCAL_TRANSFORMERS_SERVER + '/api/generate', 500, str(response.get('detail') or response['error']), json.dumps(response, ensure_ascii=False), correlation_id)
        except Exception as exc:
            elapsed = (time.perf_counter() - batch_started) * 1000
            runtime = {
                'engine': 'Local Transformers Hot Server', 'backend': 'server_managed_directml_worker',
                'endpoint': LOCAL_TRANSFORMERS_SERVER, 'correlation_id': correlation_id,
                'provider_error_type': type(exc).__name__, 'provider_error': str(exc),
            }
            if isinstance(exc, ProviderHTTPError):
                runtime.update({'http_status': exc.status, 'http_body_preview': exc.body_preview})
            if heartbeat:
                try: heartbeat({'event':'hot_server_request_failed','endpoint':LOCAL_TRANSFORMERS_SERVER,'prompts':len(prompts),'correlation_id':correlation_id,'error':str(exc)})
                except Exception: pass
            # Preserve one trace per requested task. A server/transport failure is an
            # infrastructure failure and must never be mislabeled MODEL_DEGRADED.
            return [GenerationResult('', elapsed, provider, model, str(exc), None, None, runtime, 'HARNESS_ERROR', correlation_id) for _ in prompts]
        if heartbeat:
            try: heartbeat({'event':'hot_server_request_completed','endpoint':LOCAL_TRANSFORMERS_SERVER,'prompts':len(prompts),'correlation_id':correlation_id})
            except Exception: pass
        raw_rows = response.get('results', [])
        if not isinstance(raw_rows, list) or len(raw_rows) != len(prompts):
            actual = len(raw_rows) if isinstance(raw_rows, list) else -1
            err = f'hot_server_protocol_result_count expected={len(prompts)} actual={actual}'
            runtime = {
                'engine': 'Local Transformers Hot Server', 'backend': 'server_managed_directml_worker',
                'endpoint': LOCAL_TRANSFORMERS_SERVER, 'correlation_id': correlation_id,
                'provider_error_type': 'ProtocolCardinalityError', 'provider_error': err,
                'server_runtime': response.get('runtime') if isinstance(response, dict) else None,
            }
            if heartbeat:
                try: heartbeat({'event':'hot_server_protocol_failure','endpoint':LOCAL_TRANSFORMERS_SERVER,'prompts':len(prompts),'results':actual,'correlation_id':correlation_id,'error':err})
                except Exception: pass
            return [GenerationResult('', 0.0, provider, model, err, None, None, runtime, 'HARNESS_ERROR', correlation_id) for _ in prompts]
        rows = []
        for row in raw_rows:
            item = dict(row)
            item.setdefault('correlation_id', correlation_id)
            rows.append(GenerationResult(**item))
        return rows

    out: list[GenerationResult] = []
    for prompt in prompts:
        started = time.perf_counter()
        try:
            if provider == 'ollama':
                request_payload = {'model':model,'prompt':prompt,'stream':False,'options':{'temperature':0,'num_predict':max_new_tokens}}
                response = _request('http://127.0.0.1:11434/api/generate', request_payload, 180)
                runtime = {'engine':'Ollama','backend':'managed_by_ollama','endpoint':'http://127.0.0.1:11434','done_reason':response.get('done_reason'),'total_duration_ns':response.get('total_duration'),'load_duration_ns':response.get('load_duration'),'prompt_eval_duration_ns':response.get('prompt_eval_duration'),'eval_duration_ns':response.get('eval_duration'),'request_json_bytes':len(json.dumps(request_payload,ensure_ascii=False).encode('utf-8')),'response_json_bytes':len(json.dumps(response,ensure_ascii=False).encode('utf-8'))}
                out.append(GenerationResult(response.get('response',''),(time.perf_counter()-started)*1000,provider,model,None,response.get('prompt_eval_count'),response.get('eval_count'),runtime))
            elif provider == 'lmstudio':
                request_payload={'model':model,'messages':[{'role':'user','content':prompt}],'temperature':0,'max_tokens':max_new_tokens}
                endpoint=(base_url or 'http://127.0.0.1:1234/v1').rstrip('/')
                response=_request(endpoint + '/chat/completions',request_payload,180);usage=response.get('usage',{})
                runtime={'engine':'LM Studio bundled llama.cpp' if base_url else 'LM Studio','backend':'direct_strict_llama_cpp' if base_url else 'managed_by_lmstudio','endpoint':endpoint,'request_json_bytes':len(json.dumps(request_payload,ensure_ascii=False).encode('utf-8')),'response_json_bytes':len(json.dumps(response,ensure_ascii=False).encode('utf-8'))}
                out.append(GenerationResult(response['choices'][0]['message']['content'],(time.perf_counter()-started)*1000,provider,model,None,usage.get('prompt_tokens'),usage.get('completion_tokens'),runtime))
            else:
                raise ValueError('Unknown provider')
        except Exception as exc:
            infra = isinstance(exc, (ProviderHTTPError, urllib.error.URLError, TimeoutError, ConnectionError))
            cid = correlation_id or ('provider-' + uuid.uuid4().hex[:12])
            runtime = {'engine':provider,'backend':'provider_error','correlation_id':cid,'provider_error_type':type(exc).__name__}
            if isinstance(exc, ProviderHTTPError):
                runtime.update({'http_status':exc.status,'http_body_preview':exc.body_preview})
            out.append(GenerationResult('',(time.perf_counter()-started)*1000,provider,model,f'{type(exc).__name__}: {exc}',runtime=runtime,error_kind='HARNESS_ERROR' if infra else 'MODEL_FAIL',correlation_id=cid))
    return out


