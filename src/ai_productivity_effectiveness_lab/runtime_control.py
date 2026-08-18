from __future__ import annotations

import json
import re
import queue
import hashlib
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
import urllib.error
import urllib.request
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


MOSCOW_OFFSET = "+03:00"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RuntimeJobCancelled(RuntimeError):
    """User-requested cancellation that preserves partial download state."""


class RuntimeHTTPError(RuntimeError):
    def __init__(self, url: str, status: int, body: str):
        self.url = url
        self.status = int(status)
        self.body = str(body or "")
        super().__init__(f"HTTP {self.status} from {url}: {self.body[:2400] or '<empty body>'}")


def _http_json(url: str, payload: dict[str, Any] | None = None, timeout: float = 2.0) -> dict[str, Any]:
    """HTTP JSON helper that never discards an error response body.

    v1.2.15 lost the LM Studio `/api/v1/models/load` HTTP 500 payload because
    urllib raised before the response body was read.  The body is critical forensic
    evidence: it can distinguish an invalid option from a native llama-server crash.
    """
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            raw = ""
        raise RuntimeHTTPError(url, int(exc.code), raw) from exc
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"non_json_response from {url}: {raw[:2400]}") from exc


def _find_ollama() -> str | None:
    direct = shutil.which("ollama") or shutil.which("ollama.exe")
    if direct:
        return direct
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates = [
        local / "Programs" / "Ollama" / "ollama.exe",
        local / "Ollama" / "ollama.exe",
    ]
    return next((str(p) for p in candidates if p.is_file()), None)


def _find_lms() -> str | None:
    direct = shutil.which("lms") or shutil.which("lms.exe") or shutil.which("lms.cmd")
    if direct:
        return direct
    home = Path(os.environ.get("USERPROFILE") or str(Path.home()))
    candidates = [home / ".lmstudio" / "bin" / "lms.exe", home / ".lmstudio" / "bin" / "lms.cmd", home / ".lmstudio" / "bin" / "lms"]
    return next((str(p) for p in candidates if p.is_file()), None)


def _find_curl() -> str | None:
    """Find a real curl executable without invoking a shell alias.

    Modern Windows ships curl.exe in System32. We still probe PATH first so the
    implementation also works in development/test environments.
    """
    direct = shutil.which("curl.exe") or shutil.which("curl")
    if direct:
        return direct
    if os.name == "nt":
        windir = Path(os.environ.get("WINDIR") or r"C:\Windows")
        candidate = windir / "System32" / "curl.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def control_capabilities() -> dict[str, Any]:
    return {
        "platform": os.name,
        "windows": os.name == "nt",
        "ollama_cli": _find_ollama(),
        "lmstudio_cli": _find_lms(),
        "actions": [
            "transformers_verify",
            "transformers_install",
            "transformers_download_model",
            "transformers_load_model",
            "transformers_unload_model",
            "ollama_start",
            "ollama_pull",
            "ollama_unload",
            "lmstudio_start",
            "lmstudio_stop",
            "lmstudio_download_model",
            "lmstudio_estimate_model",
            "lmstudio_load_model",
            "lmstudio_direct_load_model",
            "lmstudio_direct_stop",
            "lmstudio_unload_model",
        ],
        "no_command_line_required": True,
    }


class RuntimeControlManager:
    """In-process provider control plane.

    All long operations run in background threads and expose progress through JSON.
    The UI is the supported control surface; no .cmd wrapper is required.
    """

    def __init__(self, root: Path, repo: Any, resource_supervisor: Any | None = None):
        self.root = root
        self.repo = repo
        self.resource_supervisor = resource_supervisor
        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._command_seq: dict[str, int] = {}
        self._paused_jobs: set[str] = set()
        self._cancelled_jobs: set[str] = set()
        self._pause_condition = threading.Condition(self._lock)
        self._ledger_path = self.repo.reports_dir / 'runtime-control-jobs.json'
        self._load_ledger()

    def _load_ledger(self) -> None:
        try:
            if not self._ledger_path.exists():
                return
            payload = json.loads(self._ledger_path.read_text(encoding="utf-8"))
            rows = payload.get("jobs", []) if isinstance(payload, dict) else []
            for row in rows[-100:]:
                if not isinstance(row, dict) or not row.get("job_id"):
                    continue
                job = dict(row)
                if job.get("status") in {"queued", "running", "paused", "cancelling"}:
                    job["status"] = "interrupted"
                    job["message"] = "Предыдущий процесс завершился до окончания runtime job."
                    job["finished_at"] = utc_now()
                self._jobs[job["job_id"]] = job
                self._order.append(job["job_id"])
        except Exception:
            self._jobs = {}
            self._order = []

    def _persist(self) -> None:
        try:
            rows = [self._jobs[job_id] for job_id in self._order[-100:] if job_id in self._jobs]
            self.repo.write_json(self._ledger_path, {"updated_at": utc_now(), "jobs": rows})
        except Exception:
            pass

    def list_jobs(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            ids = list(reversed(self._order[-max(1, min(limit, 100)):]))
            return [json.loads(json.dumps(self._jobs[job_id], ensure_ascii=False)) for job_id in ids]

    def get_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            if job_id not in self._jobs:
                raise KeyError(job_id)
        return self._copy(job_id)

    def pause_job(self, job_id: str) -> dict[str, Any]:
        with self._pause_condition:
            if job_id not in self._jobs:
                raise KeyError(job_id)
            job = self._jobs[job_id]
            if job.get("action") != "lmstudio_download_model":
                raise ValueError("pause_supported_only_for_model_download")
            if job.get("status") not in {"queued", "running", "paused"}:
                raise ValueError("runtime_job_not_pauseable:" + str(job.get("status")))
            self._paused_jobs.add(job_id)
            job["status"] = "paused"
            job["message"] = "DOWNLOAD PAUSED · текущий chunk сохранён; можно продолжить без потери прогресса."
            job["paused_at"] = utc_now()
            self._pause_condition.notify_all()
        self._event(job_id, int(job.get("progress") or 0), job["message"])
        return self._copy(job_id)

    def resume_job(self, job_id: str) -> dict[str, Any]:
        with self._pause_condition:
            if job_id not in self._jobs:
                raise KeyError(job_id)
            job = self._jobs[job_id]
            if job_id not in self._paused_jobs and job.get("status") != "paused":
                return self._copy(job_id)
            self._paused_jobs.discard(job_id)
            if job.get("status") == "paused":
                job["status"] = "running"
            job["message"] = "DOWNLOAD RESUMED · продолжаю с уже сохранённых байтов."
            job["resumed_at"] = utc_now()
            self._pause_condition.notify_all()
        self._event(job_id, int(job.get("progress") or 0), job["message"])
        return self._copy(job_id)

    def is_job_paused(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._paused_jobs

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        """Cancel a running/paused download without deleting persisted bytes."""
        condition = getattr(self, "_pause_condition", None)
        cancelled = getattr(self, "_cancelled_jobs", None)
        if condition is None or cancelled is None:
            raise KeyError(job_id)
        with condition:
            if job_id not in self._jobs:
                raise KeyError(job_id)
            job = self._jobs[job_id]
            if job.get("status") in {"completed", "failed", "cancelled", "interrupted"}:
                return self._copy(job_id)
            cancelled.add(job_id)
            self._paused_jobs.discard(job_id)
            job["status"] = "cancelling"
            job["message"] = "STOP REQUESTED · сохраняю уже скачанные байты и завершаю download job."
            job["cancel_requested_at"] = utc_now()
            condition.notify_all()
        self._event(job_id, int(job.get("progress") or 0), job["message"])
        return self._copy(job_id)

    def _control_gate(self, job_id: str) -> None:
        """Cooperative pause/cancel gate used inside resilient downloads."""
        condition = getattr(self, "_pause_condition", None)
        paused = getattr(self, "_paused_jobs", None)
        cancelled = getattr(self, "_cancelled_jobs", None)
        if condition is None or paused is None:
            return
        with condition:
            if cancelled is not None and job_id in cancelled:
                raise RuntimeJobCancelled("runtime_job_cancelled")
            while job_id in paused:
                condition.wait(timeout=0.5)
                if cancelled is not None and job_id in cancelled:
                    raise RuntimeJobCancelled("runtime_job_cancelled")

    def _pause_gate(self, job_id: str) -> None:
        self._control_gate(job_id)

    def _retry_wait(self, job_id: str, seconds: float) -> None:
        deadline = time.monotonic() + max(0.0, float(seconds))
        while time.monotonic() < deadline:
            self._control_gate(job_id)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(0.25, remaining))

    def start(self, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        params = dict(params or {})
        allowed = set(control_capabilities()["actions"])
        if action not in allowed:
            raise ValueError("unknown_runtime_action: " + action)
        provider = self._provider_for_action(action)
        with self._lock:
            for existing in self._jobs.values():
                if existing["provider"] == provider and existing["status"] in {"queued", "running", "paused", "cancelling"}:
                    raise ValueError(f"runtime_job_already_active:{provider}:{existing['job_id']}")
            job_id = "runtime-" + uuid.uuid4().hex[:12]
            job = {
                "job_id": job_id,
                "action": action,
                "provider": provider,
                "status": "queued",
                "progress": 0,
                "message": "Операция поставлена в очередь.",
                "created_at": utc_now(),
                "started_at": None,
                "finished_at": None,
                "error": None,
                "result": None,
                "params": self._safe_params(params),
                "events": [],
            }
            self._jobs[job_id] = job
            self._order.append(job_id)
            self._event(job_id, 0, "Операция поставлена в очередь.")
        threading.Thread(target=self._run, args=(job_id, action, params), daemon=True, name=job_id).start()
        return self._copy(job_id)

    def _copy(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._jobs[job_id], ensure_ascii=False))

    @staticmethod
    def _safe_params(params: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in params.items() if k not in {"token", "api_key", "password", "secret"}}

    @staticmethod
    def _provider_for_action(action: str) -> str:
        if action.startswith("transformers_"):
            return "transformers"
        if action.startswith("ollama_"):
            return "ollama"
        if action.startswith("lmstudio_"):
            return "lmstudio"
        return "system"

    def _event(self, job_id: str, progress: int, message: str) -> None:
        progress = max(0, min(100, int(progress)))
        with self._lock:
            job = self._jobs[job_id]
            job["progress"] = progress
            job["message"] = message
            event = {"at": utc_now(), "progress": progress, "message": message}
            job["events"].append(event)
            job["events"] = job["events"][-120:]
        try:
            self.repo.write_log("runtime_control", job_id=job_id, action=job["action"], provider=job["provider"], progress=progress, message=message)
            self.repo.write_runtime_event(job_id=job_id, action=job["action"], provider=job["provider"], progress=progress, message=message, status=job.get("status"))
            self.repo.persist_runtime_job(self._copy(job_id))
        except Exception as exc:
            try:self.repo.write_error('runtime_event_persist_failed',exc,job_id=job_id)
            except Exception:pass
        self._persist()

    def _run(self, job_id: str, action: str, params: dict[str, Any]) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job["status"] = "paused" if job_id in self._paused_jobs else "running"
            job["started_at"] = utc_now()
        resource_scope = None
        if self.resource_supervisor is not None:
            try:
                resource_scope = self.resource_supervisor.begin_scope("runtime_job", scope_id=job_id, action=action, provider=job.get("provider"))
            except Exception:
                resource_scope = None
        try:
            fn: Callable[[str, dict[str, Any]], dict[str, Any]] = getattr(self, "_action_" + action)
            result = fn(job_id, params)
            self._event(job_id, 100, "Готово.")
            with self._lock:
                job = self._jobs[job_id]
                job["status"] = "completed"
                job["finished_at"] = utc_now()
                job["result"] = result
                self._paused_jobs.discard(job_id)
                self._cancelled_jobs.discard(job_id)
            self._persist()
            try:
                self.repo.persist_runtime_job(self._copy(job_id));self.repo.write_runtime_event(job_id=job_id,action=action,provider=job.get('provider'),status='completed',result=result)
            except Exception:pass
        except RuntimeJobCancelled as exc:
            message = str(exc) or "runtime_job_cancelled"
            self._event(job_id, self._jobs[job_id].get("progress", 0), "CANCELLED · partial download preserved for resume.")
            with self._lock:
                job = self._jobs[job_id]
                job["status"] = "cancelled"
                job["finished_at"] = utc_now()
                job["error"] = message
                self._paused_jobs.discard(job_id)
                self._cancelled_jobs.discard(job_id)
            self._persist()
            try:
                self.repo.persist_runtime_job(self._copy(job_id));self.repo.write_runtime_event(job_id=job_id,action=action,provider=job.get('provider'),status='cancelled',error=message)
            except Exception:pass
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            self._event(job_id, self._jobs[job_id].get("progress", 0), message)
            with self._lock:
                job = self._jobs[job_id]
                job["status"] = "failed"
                job["finished_at"] = utc_now()
                job["error"] = message
                self._paused_jobs.discard(job_id)
                self._cancelled_jobs.discard(job_id)
            self._persist()
            try:
                self.repo.persist_runtime_job(self._copy(job_id));self.repo.write_runtime_event(job_id=job_id,action=action,provider=job.get('provider'),status='failed',error=message);self.repo.write_error('runtime_job_failed',exc,job_id=job_id,action=action,provider=job.get('provider'))
            except Exception:pass
        finally:
            if resource_scope and self.resource_supervisor is not None:
                try:
                    status = self._jobs.get(job_id, {}).get("status", "unknown")
                    self.resource_supervisor.end_scope(resource_scope, status=status)
                except Exception:
                    pass

    @staticmethod
    def _safe_command(cmd: list[str]) -> list[str]:
        hidden_next=False;out=[]
        for item in cmd:
            low=str(item).lower()
            if hidden_next:
                out.append('***');hidden_next=False;continue
            if low in {'--token','--api-key','--password','--secret'}:
                out.append(str(item));hidden_next=True;continue
            out.append(str(item))
        return out

    def _set_job_diagnostics(self, job_id: str, **values: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            diag = job.setdefault("diagnostics", {})
            diag.update(values)
        try:
            self.repo.persist_runtime_job(self._copy(job_id))
        except Exception:
            pass

    def _run_lms_load_command(self, job_id: str, cmd: list[str], timeout: int = 900, env: dict[str, str] | None = None) -> dict[str, Any]:
        """Run `lms load` while parsing the real CLI load percentage.

        `subprocess.run` hid the only strong pre-HEALTHY signal from the UI.  On the
        target PC the 7B model repeatedly reached 90-92% before the engine exited.
        Stream both pipes, persist the complete command transcript, and surface the
        maximum observed load percentage even when the command fails.
        """
        started = time.perf_counter(); seq = self._command_seq.get(job_id, 0) + 1; self._command_seq[job_id] = seq
        safe_cmd = self._safe_command(cmd)
        self.repo.write_runtime_event(job_id=job_id, event='command_started', command_no=seq, command=safe_cmd, timeout_s=timeout, mode='lms_load_stream')
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, env=env, creationflags=flags)
        self.repo.write_runtime_event(job_id=job_id, event='command_process_started', command_no=seq, pid=proc.pid, mode='lms_load_stream')
        self._set_job_diagnostics(job_id, command_pid=proc.pid, load_progress_percent=0, load_stage='PROCESS_STARTED')
        q: queue.Queue[tuple[str, bytes | None]] = queue.Queue()
        buffers: dict[str, bytearray] = {'stdout': bytearray(), 'stderr': bytearray()}

        def reader(name: str, pipe: Any) -> None:
            try:
                while True:
                    chunk = pipe.read(256)
                    if not chunk:
                        break
                    q.put((name, chunk))
            finally:
                q.put((name, None))

        threads = []
        for name, pipe in (('stdout', proc.stdout), ('stderr', proc.stderr)):
            t = threading.Thread(target=reader, args=(name, pipe), daemon=True, name=f'lms-load-{name}-{proc.pid}')
            t.start(); threads.append(t)
        done_streams: set[str] = set(); max_progress = 0; last_reported = -1
        try:
            while proc.poll() is None or len(done_streams) < 2:
                self._control_gate(job_id)
                elapsed = time.perf_counter() - started
                if elapsed >= timeout:
                    self._set_job_diagnostics(job_id, load_stage='TIMEOUT', alive_seconds=round(elapsed, 2))
                    self._terminate_process_tree(proc)
                    raise TimeoutError(f'lms_load_timeout:{int(elapsed)}s load_progress_max={max_progress}%')
                try:
                    name, chunk = q.get(timeout=0.20)
                    if chunk is None:
                        done_streams.add(name)
                    else:
                        buffers[name].extend(chunk)
                except queue.Empty:
                    pass
                combined = (bytes(buffers['stdout'][-12000:]) + b'\n' + bytes(buffers['stderr'][-12000:])).decode('utf-8', errors='replace')
                vals = [int(v) for v in re.findall(r'Loading\s+[^\r\n]*?\s(\d{1,3})%', combined, flags=re.IGNORECASE)]
                if vals:
                    max_progress = max(max_progress, max(vals))
                if max_progress != last_reported:
                    last_reported = max_progress
                    runtime_progress = min(86, 20 + int(max_progress * 0.66))
                    self._set_job_diagnostics(job_id, load_progress_percent=max_progress, load_stage='LOADING', alive_seconds=round(elapsed, 2))
                    self._event(job_id, runtime_progress, f'LM Studio load · {max_progress}% · PID {proc.pid} · {int(elapsed)}s')
            for t in threads:
                t.join(timeout=1.0)
        except RuntimeJobCancelled:
            self._terminate_process_tree(proc); raise
        except Exception:
            self._terminate_process_tree(proc); raise
        stdout = bytes(buffers['stdout']).decode('utf-8', errors='replace')
        stderr = bytes(buffers['stderr']).decode('utf-8', errors='replace')
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        payload = {'at': utc_now(), 'job_id': job_id, 'command_no': seq, 'command': safe_cmd, 'timeout_s': timeout, 'duration_ms': duration_ms,
                   'returncode': proc.returncode, 'stdout': stdout, 'stderr': stderr, 'mode': 'lms_load_stream', 'load_progress_max': max_progress, 'pid': proc.pid}
        self.repo.persist_runtime_command(job_id, seq, payload)
        self.repo.write_runtime_event(job_id=job_id, event='command_finished', command_no=seq, returncode=proc.returncode, duration_ms=duration_ms, mode='lms_load_stream', load_progress_max=max_progress, pid=proc.pid)
        self._set_job_diagnostics(job_id, load_progress_percent=max_progress, load_stage='COMMAND_FINISHED' if proc.returncode == 0 else 'COMMAND_FAILED', alive_seconds=round(duration_ms/1000, 2), returncode=proc.returncode)
        stdout_tail = stdout[-6000:]; stderr_tail = stderr[-6000:]
        if proc.returncode != 0:
            detail = (stderr_tail or stdout_tail)[-2600:]
            raise RuntimeError(f'command_failed rc={proc.returncode}: load_progress_max={max_progress}% command_pid={proc.pid}\n{detail}')
        return {'returncode': proc.returncode, 'stdout_tail': stdout_tail, 'stderr_tail': stderr_tail, 'load_progress_max': max_progress, 'command_pid': proc.pid, 'duration_ms': duration_ms}

    def _run_command(self, job_id: str, cmd: list[str], timeout: int = 900, env: dict[str, str] | None = None) -> dict[str, Any]:
        started=time.perf_counter();seq=self._command_seq.get(job_id,0)+1;self._command_seq[job_id]=seq
        safe_cmd=self._safe_command(cmd)
        self.repo.write_runtime_event(job_id=job_id,event='command_started',command_no=seq,command=safe_cmd,timeout_s=timeout)
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        except Exception as exc:
            payload={'at':utc_now(),'job_id':job_id,'command_no':seq,'command':safe_cmd,'timeout_s':timeout,'duration_ms':round((time.perf_counter()-started)*1000,2),'error':f'{type(exc).__name__}: {exc}'}
            self.repo.persist_runtime_command(job_id,seq,payload);self.repo.write_error('runtime_command_failed',exc,job_id=job_id,command_no=seq,command=safe_cmd);raise
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        payload={'at':utc_now(),'job_id':job_id,'command_no':seq,'command':safe_cmd,'timeout_s':timeout,'duration_ms':round((time.perf_counter()-started)*1000,2),'returncode':proc.returncode,'stdout':stdout,'stderr':stderr}
        self.repo.persist_runtime_command(job_id,seq,payload);self.repo.write_runtime_event(job_id=job_id,event='command_finished',command_no=seq,returncode=proc.returncode,duration_ms=payload['duration_ms'],stdout_bytes=len(stdout.encode('utf-8',errors='replace')),stderr_bytes=len(stderr.encode('utf-8',errors='replace')))
        stdout_tail = stdout[-6000:]
        stderr_tail = stderr[-6000:]
        if proc.returncode != 0:
            raise RuntimeError(f"command_failed rc={proc.returncode}: {(stderr_tail or stdout_tail)[-1800:]}")
        return {"returncode": proc.returncode, "stdout_tail": stdout_tail, "stderr_tail": stderr_tail}


    def _terminate_process_tree(self, proc: subprocess.Popen[Any]) -> None:
        """Best-effort bounded termination for CLI commands that spawn child processes."""
        if proc.poll() is not None:
            return
        if os.name == "nt":
            try:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, text=True, timeout=12,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                return
            except Exception:
                pass
        try:
            proc.terminate(); proc.wait(timeout=5)
        except Exception:
            try: proc.kill()
            except Exception: pass

    def _run_command_heartbeat(self, job_id: str, cmd: list[str], *, timeout: int, label: str,
                               heartbeat_s: float = 3.0, env: dict[str, str] | None = None) -> dict[str, Any]:
        """Run a CLI command with visible heartbeat and forensic command events.

        `subprocess.run()` is intentionally not used here: a hanging LM Studio import used
        to look like a frozen UI for five to fifteen minutes. This helper emits a heartbeat
        every few seconds and kills the whole spawned process tree at the bounded timeout.
        """
        started = time.perf_counter(); seq = self._command_seq.get(job_id, 0) + 1; self._command_seq[job_id] = seq
        safe_cmd = self._safe_command(cmd)
        self.repo.write_runtime_event(job_id=job_id, event='command_started', command_no=seq, command=safe_cmd,
                                      timeout_s=timeout, mode='heartbeat', label=label)
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.repo.write_runtime_event(job_id=job_id, event='command_process_started', command_no=seq,
                                      pid=proc.pid, label=label)
        next_heartbeat = 0.0
        try:
            while proc.poll() is None:
                self._control_gate(job_id)
                elapsed = time.perf_counter() - started
                if elapsed >= timeout:
                    self.repo.write_runtime_event(job_id=job_id, event='command_timeout', command_no=seq,
                                                  pid=proc.pid, elapsed_s=round(elapsed, 2), label=label)
                    self._terminate_process_tree(proc)
                    raise TimeoutError(f'{label}_timeout:{int(elapsed)}s')
                if elapsed >= next_heartbeat:
                    msg = f'{label} · {int(elapsed)}s · PID {proc.pid} · жду завершения…'
                    self._event(job_id, 89, msg)
                    self.repo.write_runtime_event(job_id=job_id, event='command_heartbeat', command_no=seq,
                                                  pid=proc.pid, elapsed_s=round(elapsed, 2), label=label)
                    next_heartbeat = elapsed + max(1.0, heartbeat_s)
                time.sleep(0.25)
            stdout, stderr = proc.communicate(timeout=5)
        except RuntimeJobCancelled:
            self._terminate_process_tree(proc)
            raise
        except Exception:
            self._terminate_process_tree(proc)
            raise
        payload = {'at': utc_now(), 'job_id': job_id, 'command_no': seq, 'command': safe_cmd, 'timeout_s': timeout,
                   'duration_ms': round((time.perf_counter()-started)*1000,2), 'returncode': proc.returncode,
                   'stdout': stdout or '', 'stderr': stderr or '', 'mode': 'heartbeat', 'label': label}
        self.repo.persist_runtime_command(job_id, seq, payload)
        self.repo.write_runtime_event(job_id=job_id, event='command_finished', command_no=seq,
                                      returncode=proc.returncode, duration_ms=payload['duration_ms'], label=label,
                                      stdout_bytes=len((stdout or '').encode('utf-8',errors='replace')),
                                      stderr_bytes=len((stderr or '').encode('utf-8',errors='replace')))
        if proc.returncode != 0:
            raise RuntimeError(f"command_failed rc={proc.returncode}: {((stderr or stdout or '')[-1800:])}")
        return {'returncode': proc.returncode, 'stdout_tail': (stdout or '')[-6000:], 'stderr_tail': (stderr or '')[-6000:]}

    def _windows_required(self) -> None:
        if os.name != "nt":
            raise RuntimeError("Эта операция предназначена для Windows. Ollama/LM Studio можно подключить вручную на другой ОС.")

    def _wait_transformers_server_job(self, job_id: str, remote_job_id: str, label: str, timeout: float = 7200.0) -> dict[str, Any]:
        endpoint = "http://127.0.0.1:8152"
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            jobs = _http_json(endpoint + "/api/jobs", timeout=2.0)
            rows = jobs if isinstance(jobs, list) else jobs.get("jobs", [])
            row = next((r for r in rows if r.get("job_id") == remote_job_id), None)
            if row is None:
                self._event(job_id, 5, f"{label}: жду server job {remote_job_id}…")
                time.sleep(0.6); continue
            self._event(job_id, max(5, min(98, int(row.get("progress") or 0))), f"{label}: {row.get('message') or row.get('status')}")
            if row.get("status") == "completed": return row
            if row.get("status") == "failed": raise RuntimeError(str(row.get("error") or row.get("message") or "Local Transformers Server job failed"))
            time.sleep(0.6)
        raise TimeoutError(f"Local Transformers Server job timeout: {remote_job_id}")

    def _action_transformers_verify(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        self._event(job_id, 5, "Проверяю Local Transformers Hot Server :8152…")
        remote = _http_json("http://127.0.0.1:8152/api/runtime/verify", {}, timeout=3.0)
        return self._wait_transformers_server_job(job_id, str(remote["job_id"]), "Runtime verify", timeout=180)

    def _action_transformers_install(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        self._event(job_id, 5, "Передаю install/repair отдельному Local Transformers Hot Server…")
        remote = _http_json("http://127.0.0.1:8152/api/runtime/install", {}, timeout=3.0)
        return self._wait_transformers_server_job(job_id, str(remote["job_id"]), "Runtime install", timeout=7200)

    def _action_transformers_download_model(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        model = str(params.get("model") or "HuggingFaceTB/SmolLM2-135M-Instruct").strip()
        self._event(job_id, 5, f"Server :8152 скачает/загрузит {model} в managed worker…")
        remote = _http_json("http://127.0.0.1:8152/api/model/load", {"model": model, "allow_download": True}, timeout=3.0)
        return self._wait_transformers_server_job(job_id, str(remote["job_id"]), f"Load {model}", timeout=7200)

    def _action_transformers_load_model(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        model = str(params.get("model") or "HuggingFaceTB/SmolLM2-135M-Instruct").strip()
        self._event(job_id, 5, f"Hot-load {model} через API :8152…")
        remote = _http_json("http://127.0.0.1:8152/api/model/load", {"model": model, "allow_download": bool(params.get("allow_download", False))}, timeout=3.0)
        return self._wait_transformers_server_job(job_id, str(remote["job_id"]), f"Load {model}", timeout=7200)

    def _action_transformers_unload_model(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        self._event(job_id, 20, "Останавливаю только managed model worker; controller :8152 останется READY…")
        result = _http_json("http://127.0.0.1:8152/api/model/unload", {}, timeout=15.0)
        self._event(job_id, 95, "MODEL UNLOADED; Hot Server остаётся READY.")
        return result

    def _action_ollama_start(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        self._event(job_id, 5, "Проверяю Ollama API…")
        try:
            tags = _http_json("http://127.0.0.1:11434/api/tags", timeout=1.5)
            return {"ready": True, "already_running": True, "models": [m.get("name", "") for m in tags.get("models", [])]}
        except Exception:
            pass
        cli = _find_ollama()
        if not cli:
            raise RuntimeError("Ollama CLI не найден. Установите Ollama один раз; после этого запуск/модели управляются из этой панели.")
        self._event(job_id, 18, f"Ollama найден: {cli}")
        log_dir = self.repo.logs_dir / "runtime-control"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "ollama-serve.log"
        stream = open(log_path, "a", encoding="utf-8")
        kwargs: dict[str, Any] = {"stdout": stream, "stderr": stream, "stdin": subprocess.DEVNULL, "cwd": str(Path(cli).parent)}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen([cli, "serve"], **kwargs)
        self._event(job_id, 35, "Ollama serve запущен; жду endpoint 127.0.0.1:11434…")
        deadline = time.monotonic() + 45
        attempt = 0
        while time.monotonic() < deadline:
            attempt += 1
            try:
                tags = _http_json("http://127.0.0.1:11434/api/tags", timeout=1.5)
                self._event(job_id, 95, "Ollama API READY.")
                return {"ready": True, "already_running": False, "cli": cli, "log": str(log_path), "models": [m.get("name", "") for m in tags.get("models", [])]}
            except Exception:
                self._event(job_id, min(90, 35 + attempt * 5), f"Жду Ollama API · попытка {attempt}…")
                time.sleep(1.0)
        raise RuntimeError("Ollama запущен, но API не стал READY за 45 секунд. Проверьте runtime log в managed logs.")

    def _action_ollama_pull(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        model = str(params.get("model") or "qwen2.5:1.5b").strip()
        if not model or len(model) > 160:
            raise ValueError("invalid_model")
        cli = _find_ollama()
        if not cli:
            raise RuntimeError("Ollama CLI не найден.")
        self._event(job_id, 8, f"Проверяю Ollama model {model}…")
        try:
            tags = _http_json("http://127.0.0.1:11434/api/tags", timeout=2)
            names = [m.get("name", "") for m in tags.get("models", [])]
            if model in names:
                return {"model": model, "already_present": True, "models": names}
        except Exception:
            self._event(job_id, 15, "Ollama API пока offline — pull попробует CLI.")
        self._event(job_id, 25, f"Скачиваю {model} через Ollama. Прогресс самой загрузки пишет CLI…")
        result = self._run_command(job_id, [cli, "pull", model], timeout=7200)
        self._event(job_id, 94, "Pull завершён; обновляю список моделей…")
        try:
            tags = _http_json("http://127.0.0.1:11434/api/tags", timeout=2)
            names = [m.get("name", "") for m in tags.get("models", [])]
        except Exception:
            names = []
        return {"model": model, "already_present": False, "models": names, "stdout_tail": result["stdout_tail"][-1200:]}

    def _action_ollama_unload(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        model = str(params.get("model") or "qwen2.5:1.5b").strip()
        self._event(job_id, 20, f"Выгружаю {model} из памяти Ollama…")
        response = _http_json("http://127.0.0.1:11434/api/generate", {"model": model, "prompt": "", "stream": False, "keep_alive": 0}, timeout=30)
        self._event(job_id, 95, "Запрос на unload отправлен Ollama.")
        return {"model": model, "done": response.get("done", True)}

    @staticmethod
    def _json_from_command_output(text: str) -> Any:
        text = (text or '').strip()
        if not text:
            return []
        try:
            return json.loads(text)
        except Exception:
            # Some CLI builds print a short informational line before JSON.
            starts = [i for i in (text.find('['), text.find('{')) if i >= 0]
            if starts:
                try:
                    return json.loads(text[min(starts):])
                except Exception:
                    pass
        return []

    def _lmstudio_local_models(self, lms: str, timeout_s: float = 12.0) -> list[dict[str, Any]]:
        proc = subprocess.run([lms, 'ls', '--json'], capture_output=True, text=True, timeout=max(1.0, float(timeout_s)), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if proc.returncode != 0:
            raise RuntimeError('lms_ls_failed:' + ((proc.stderr or proc.stdout)[-1200:] or str(proc.returncode)))
        payload = self._json_from_command_output(proc.stdout)
        if isinstance(payload, dict):
            for key in ('models', 'data', 'items'):
                if isinstance(payload.get(key), list):
                    payload = payload[key]
                    break
        return [row for row in payload if isinstance(row, dict)] if isinstance(payload, list) else []

    @staticmethod
    def _match_lmstudio_model(rows: list[dict[str, Any]], hints: list[str]) -> dict[str, Any] | None:
        needles = [re.sub(r'[^a-z0-9]+', '', str(h).lower()) for h in hints if str(h).strip()]
        for row in rows:
            hay = ' '.join(str(row.get(k) or '') for k in ('modelKey','model_key','key','path','displayName','display_name','identifier','name'))
            norm = re.sub(r'[^a-z0-9]+', '', hay.lower())
            if needles and all(n in norm for n in needles):
                return row
        return None

    @staticmethod
    def _lmstudio_model_key(row: dict[str, Any]) -> str:
        return str(row.get('modelKey') or row.get('model_key') or row.get('key') or row.get('identifier') or row.get('name') or '').strip()

    @staticmethod
    def _parse_memory_value(text: str, label: str) -> int | None:
        m = re.search(re.escape(label) + r'\s*:?\s*([0-9]+(?:\.[0-9]+)?)\s*(GB|MB|MiB|GiB)', text, re.I)
        if not m:
            return None
        value = float(m.group(1)); unit = m.group(2).lower()
        return int(value * (1024**3 if unit in {'gb','gib'} else 1024**2))

    @staticmethod
    def _lmstudio_hf_url(source: str, quant: str) -> str:
        base = source if source.startswith(('http://', 'https://')) else 'https://huggingface.co/' + source
        return base.rstrip('/') + '@' + quant.lower()

    @staticmethod
    def _hf_resolve_url(source: str, filename: str, revision: str = "main") -> str:
        repo_url = source if source.startswith(("http://", "https://")) else "https://huggingface.co/" + source
        safe_revision = revision.strip() or "main"
        if not re.fullmatch(r"[A-Za-z0-9._/-]{1,160}", safe_revision):
            raise ValueError("invalid_huggingface_revision")
        return repo_url.rstrip("/") + "/resolve/" + safe_revision + "/" + urllib.parse.quote(filename) + "?download=true"

    @staticmethod
    def _download_cache_path(filename: str) -> Path:
        local_root = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "AIToolEffectivenessResearchLab" / "downloads"
        local_root.mkdir(parents=True, exist_ok=True)
        return local_root / filename

    @staticmethod
    def _hash_receipt_path(dest: Path) -> Path:
        return dest.with_suffix(dest.suffix + ".verified.json")

    def _cached_hash_receipt(self, dest: Path, expected_sha256: str) -> dict[str, Any] | None:
        receipt = self._hash_receipt_path(dest)
        if not dest.exists() or not receipt.exists() or not expected_sha256:
            return None
        try:
            row = json.loads(receipt.read_text(encoding="utf-8"))
            stat = dest.stat()
            if (str(row.get("sha256") or "").lower() == expected_sha256.lower()
                    and int(row.get("bytes") or -1) == stat.st_size
                    and int(row.get("mtime_ns") or -1) == stat.st_mtime_ns):
                return {"path": str(dest), "bytes": stat.st_size, "sha256": expected_sha256.lower(),
                        "sha256_verified": True, "verification": "cached_receipt"}
        except Exception:
            return None
        return None

    def _verify_hf_download(self, job_id: str, dest: Path, expected_bytes: int = 0, expected_sha256: str = "") -> dict[str, Any]:
        final_size = dest.stat().st_size if dest.exists() else 0
        minimum = int(expected_bytes * 0.90) if expected_bytes else 1
        if final_size < minimum:
            raise RuntimeError(f"hf_download_incomplete:size={final_size}:expected~={expected_bytes}")
        cached = self._cached_hash_receipt(dest, expected_sha256)
        if cached:
            self._event(job_id, 85, "GGUF уже VERIFIED · SHA-256 receipt совпадает; повторное хэширование не требуется.")
            return cached
        digest = ""
        if expected_sha256:
            self._event(job_id, 85, "Проверяю SHA-256 скачанного GGUF…")
            h = hashlib.sha256()
            with dest.open("rb") as verify_fh:
                for block in iter(lambda: verify_fh.read(8 * 1024 * 1024), b""):
                    self._pause_gate(job_id)
                    h.update(block)
            digest = h.hexdigest().lower()
            if digest != expected_sha256.lower():
                raise RuntimeError(f"hf_download_sha256_mismatch:{digest}")
            try:
                st = dest.stat()
                self._hash_receipt_path(dest).write_text(json.dumps({
                    "schema": "verified-gguf-v1", "sha256": digest, "bytes": st.st_size,
                    "mtime_ns": st.st_mtime_ns, "verified_at": utc_now(),
                }, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass
        return {
            "path": str(dest), "bytes": final_size, "sha256": digest or None,
            "sha256_verified": bool(expected_sha256 and digest == expected_sha256.lower()),
            "verification": "sha256" if digest else "size_only",
        }

    @staticmethod
    def _curl_download_args(curl: str, url: str, dest: Path) -> list[str]:
        # IMPORTANT: --output is intentional. curl warns that redirected stdout plus
        # retry may duplicate bytes. A real output file + -C - is resumable. HTTP/1.1
        # avoids a class of flaky HTTP/2 connection resets seen on the target PC.
        return [
            curl, "--location", "--fail", "--silent", "--show-error",
            "--http1.1", "--connect-timeout", "12",
            "--speed-limit", "1024", "--speed-time", "45",
            "--retry", "12", "--retry-all-errors", "--retry-connrefused", "--retry-delay", "1",
            "--retry-max-time", "300",
            "--continue-at", "-", "--output", str(dest), url,
        ]

    def _download_hf_curl(self, job_id: str, url: str, dest: Path, expected_bytes: int = 0) -> dict[str, Any]:
        curl = _find_curl()
        if not curl:
            raise RuntimeError("curl_not_found")
        args = self._curl_download_args(curl, url, dest)
        existing = dest.stat().st_size if dest.exists() else 0
        self._event(job_id, 28, f"Windows curl resumable · {existing/1024/1024:.0f} MB уже сохранено")
        proc = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        last_size = existing
        last_change = time.monotonic()
        last_emit = 0.0
        try:
            while proc.poll() is None:
                if self.is_job_paused(job_id):
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    self._event(job_id, 28, "DOWNLOAD PAUSED · curl остановлен; partial file сохранён.")
                    self._pause_gate(job_id)
                    return self._download_hf_curl(job_id, url, dest, expected_bytes)
                self._control_gate(job_id)
                now = time.monotonic()
                size = dest.stat().st_size if dest.exists() else 0
                if size > last_size:
                    last_size = size
                    last_change = now
                if now - last_emit >= 8.0:
                    pct = int(size / expected_bytes * 55) if expected_bytes else 0
                    idle = int(now - last_change)
                    self._event(
                        job_id, min(84, 28 + pct),
                        f"curl resume · {size/1024/1024:.0f}/{expected_bytes/1024/1024:.0f} MB · idle {idle}s"
                        if expected_bytes else f"curl resume · {size/1024/1024:.0f} MB · idle {idle}s",
                    )
                    last_emit = now
                # Do not hang forever if curl itself is stuck in a bad network state.
                # Its own retries normally recover much earlier; this is the outer fuse.
                if now - last_change >= 60.0:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    raise TimeoutError(f"curl_download_stalled:{size}:{int(now-last_change)}s")
                time.sleep(1.0)
            _, stderr = proc.communicate(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
        if proc.returncode != 0:
            raise RuntimeError(f"curl_download_failed:rc={proc.returncode}:{(stderr or '')[-1200:]}")
        return {"transport": "curl_resume", "curl": curl, "url": url, "resumed": existing > 0}

    def _probe_hf_size(self, url: str) -> int:
        headers = {
            "User-Agent": "AIToolEffectivenessResearchLab/1.2.25",
            "Range": "bytes=0-0", "Accept-Encoding": "identity", "Connection": "close",
        }
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30.0) as response:
            content_range = str(response.headers.get("Content-Range") or "")
            m = re.search(r"/([0-9]+)$", content_range)
            if m:
                return int(m.group(1))
            length = int(response.headers.get("Content-Length") or 0)
            return length

    def _download_hf_range_chunks(self, job_id: str, url: str, dest: Path, expected_bytes: int = 0) -> dict[str, Any]:
        """Resumable short-Range downloader with persistent recovery.

        Network resets are not terminal. The current offset is kept on disk and the
        same chunk is retried indefinitely with bounded backoff until it succeeds or
        the user explicitly pauses/stops the job. Fatal HTTP/protocol errors still
        escape so a bad URL/auth contract cannot spin forever.
        """
        total = 0
        probe_attempt = 0
        while total <= 0:
            self._control_gate(job_id)
            try:
                total = self._probe_hf_size(url)
                break
            except urllib.error.HTTPError as exc:
                if int(getattr(exc, "code", 0) or 0) in {400, 401, 403, 404, 410}:
                    raise RuntimeError(f"hf_probe_fatal_http:{exc.code}") from exc
                probe_attempt += 1
                wait = min(2.0 + probe_attempt * 1.5, 30.0)
                self._event(job_id, 24, f"RETRYING size probe #{probe_attempt} · {type(exc).__name__}: {exc} · next {wait:.0f}s")
                self._retry_wait(job_id, wait)
            except RuntimeJobCancelled:
                raise
            except Exception as exc:
                probe_attempt += 1
                wait = min(2.0 + probe_attempt * 1.5, 30.0)
                self._event(job_id, 24, f"RETRYING size probe #{probe_attempt} · {type(exc).__name__}: {exc} · next {wait:.0f}s")
                self._retry_wait(job_id, wait)

        if total > 0 and dest.exists() and dest.stat().st_size > total:
            bad = dest.with_name(dest.name + ".oversize-" + str(int(time.time())))
            dest.replace(bad)
            self._event(job_id, 18, f"Local partial exceeded remote size; quarantined as {bad.name}.")

        start = dest.stat().st_size if dest.exists() else 0
        if total > 0 and start == total:
            return {"transport": "range_chunks", "url": url, "remote_bytes": total, "resumed": True, "chunks": 0, "retries": 0}

        chunk_size = 8 * 1024 * 1024
        chunks = 0
        retries = 0
        initial_size = start
        last_emit = 0.0
        while start < total:
            self._control_gate(job_id)
            requested_end = min(total - 1, start + chunk_size - 1)
            chunk_path = dest.with_suffix(dest.suffix + ".range-part")
            attempt = 0
            while True:
                self._control_gate(job_id)
                attempt += 1
                try:
                    headers = {
                        "User-Agent": "AIToolEffectivenessResearchLab/1.2.25",
                        "Range": f"bytes={start}-{requested_end}",
                        "Accept-Encoding": "identity", "Connection": "close",
                    }
                    req = urllib.request.Request(url, headers=headers)
                    with urllib.request.urlopen(req, timeout=30.0) as response:
                        status_code = int(getattr(response, "status", 200) or 200)
                        if status_code != 206:
                            raise RuntimeError(f"range_not_honored:status={status_code}:start={start}")
                        content_range = str(response.headers.get("Content-Range") or "")
                        match = re.match(r"bytes\s+(\d+)-(\d+)/(\d+)$", content_range)
                        if not match:
                            raise RuntimeError("range_mismatch:" + content_range[:200])
                        cr_start, cr_end, cr_total = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
                        if cr_start != start or cr_end < cr_start or cr_total != total or cr_total <= cr_end:
                            raise RuntimeError("range_contract_invalid:" + content_range[:200])
                        received = cr_end - cr_start + 1
                        got = 0
                        with chunk_path.open("wb") as part:
                            while got < received:
                                self._control_gate(job_id)
                                block = response.read(min(1024 * 1024, received - got))
                                if not block:
                                    break
                                part.write(block)
                                got += len(block)
                        if got != received:
                            raise RuntimeError(f"range_short_read:{got}/{received}")
                    with dest.open("ab") as out, chunk_path.open("rb") as part:
                        shutil.copyfileobj(part, out, length=1024 * 1024)
                    try:
                        chunk_path.unlink()
                    except OSError:
                        pass
                    start += received
                    chunks += 1
                    break
                except RuntimeJobCancelled:
                    try:
                        chunk_path.unlink()
                    except OSError:
                        pass
                    raise
                except urllib.error.HTTPError as exc:
                    try:
                        chunk_path.unlink()
                    except OSError:
                        pass
                    if int(getattr(exc, "code", 0) or 0) in {400, 401, 403, 404, 410}:
                        raise RuntimeError(f"hf_range_fatal_http:{exc.code}:offset={start}") from exc
                    retries += 1
                    wait = min(1.0 + attempt * 1.5, 30.0)
                    self._event(job_id, 30, f"Range chunk retry · RETRYING #{retries} · resume {start/1024/1024:.0f}/{total/1024/1024:.0f} MB · HTTP {exc.code} · next {wait:.0f}s")
                    self._retry_wait(job_id, wait)
                except RuntimeError as exc:
                    try:
                        chunk_path.unlink()
                    except OSError:
                        pass
                    if str(exc).startswith(("range_not_honored:", "range_mismatch:", "range_contract_invalid:")):
                        raise
                    retries += 1
                    wait = min(1.0 + attempt * 1.5, 30.0)
                    self._event(job_id, 30, f"Range chunk retry · RETRYING #{retries} · resume {start/1024/1024:.0f}/{total/1024/1024:.0f} MB · {type(exc).__name__}: {exc} · next {wait:.0f}s")
                    self._retry_wait(job_id, wait)
                except Exception as exc:
                    try:
                        chunk_path.unlink()
                    except OSError:
                        pass
                    retries += 1
                    wait = min(1.0 + attempt * 1.5, 30.0)
                    self._event(job_id, 30, f"Range chunk retry · RETRYING #{retries} · resume {start/1024/1024:.0f}/{total/1024/1024:.0f} MB · {type(exc).__name__}: {exc} · next {wait:.0f}s")
                    self._retry_wait(job_id, wait)

            now = time.monotonic()
            if now - last_emit >= 5.0 or start >= total:
                pct = int(start / total * 55) if total else 0
                self._event(job_id, min(84, 28 + pct), f"Range chunks · {start/1024/1024:.0f}/{total/1024/1024:.0f} MB · chunk {chunks} · retries {retries}")
                last_emit = now
        return {"transport": "range_chunks", "url": url, "remote_bytes": total, "resumed": initial_size > 0, "chunks": chunks, "retries": retries}

    def _download_hf_resumable(self, job_id: str, source: str, filename: str, expected_bytes: int = 0, expected_sha256: str = "", revision: str = "main") -> dict[str, Any]:
        if not filename or "/" in filename or "\\" in filename:
            raise ValueError("invalid_lmstudio_model_filename")
        url = self._hf_resolve_url(source, filename, revision)
        dest = self._download_cache_path(filename)
        errors: list[str] = []

        # v1.2.12: cache is authoritative after SHA-256 verification. This is crucial
        # for target PCs that already spent minutes downloading a multi-GB GGUF.
        if dest.exists():
            try:
                verified = self._verify_hf_download(job_id, dest, expected_bytes, expected_sha256)
                self._event(job_id, 86, f"LOCAL CACHE VERIFIED · {dest.name} · скачивать повторно не нужно.")
                return {**verified, "transport": "verified_local_cache", "url": url, "resumed": True, "attempts": "cache-first"}
            except Exception as exc:
                errors.append("cache=" + f"{type(exc).__name__}: {exc}")
                # If the file looks complete but fails the immutable pin, it is not the
                # requested artifact. Quarantine instead of silently appending to it.
                if "hf_download_sha256_mismatch" in str(exc):
                    bad = dest.with_name(dest.name + ".invalid-" + str(int(time.time())))
                    try:
                        dest.replace(bad)
                        self._event(job_id, 18, f"Локальный GGUF не совпал с pinned SHA-256; перенёс в {bad.name} и начинаю чистое восстановление.")
                    except OSError:
                        try: dest.unlink()
                        except OSError: pass

        # Primary transport: independent short Range chunks. This path survived the
        # real target-PC WinError 10054 resets and is naturally pause/resume friendly.
        try:
            self._event(job_id, 24, "Resumable Range transport · auto-retry ∞ · Pause/Resume доступна…")
            transfer = self._download_hf_range_chunks(job_id, url, dest, expected_bytes)
            verified = self._verify_hf_download(job_id, dest, expected_bytes, expected_sha256)
            return {**verified, **transfer, "attempts": "range-first", "transport_errors": errors}
        except RuntimeJobCancelled:
            raise
        except Exception as exc:
            errors.append("range=" + f"{type(exc).__name__}: {exc}")
            self._event(job_id, 30, "Range transport не завершился — пробую Windows curl resume как резерв…")

        # Fallback only. Some older Windows curl builds do not support every modern
        # option, so the argument set intentionally stays conservative.
        try:
            self._pause_gate(job_id)
            transfer = self._download_hf_curl(job_id, url, dest, expected_bytes)
            verified = self._verify_hf_download(job_id, dest, expected_bytes, expected_sha256)
            return {**verified, **transfer, "attempts": "curl-fallback", "transport_errors": errors}
        except Exception as exc:
            errors.append("curl=" + f"{type(exc).__name__}: {exc}")
            raise RuntimeError("hf_resilient_download_failed:" + ";".join(errors)) from exc

    @staticmethod
    def _json_strings_with_keys(node: Any, wanted: set[str]) -> list[str]:
        found: list[str] = []
        if isinstance(node, dict):
            for key, value in node.items():
                if str(key).lower() in wanted and isinstance(value, str) and value.strip():
                    found.append(value.strip())
                found.extend(RuntimeControlManager._json_strings_with_keys(value, wanted))
        elif isinstance(node, list):
            for value in node:
                found.extend(RuntimeControlManager._json_strings_with_keys(value, wanted))
        return found

    def _lmstudio_models_roots(self) -> list[Path]:
        """Resolve likely LM Studio model roots, honoring a configured downloadsFolder."""
        home = Path(os.environ.get('USERPROFILE') or str(Path.home()))
        candidates: list[Path] = []
        settings_files = [
            home / '.lmstudio' / 'settings.json',
            Path(os.environ.get('APPDATA') or '') / 'LM Studio' / 'settings.json',
            Path(os.environ.get('LOCALAPPDATA') or '') / 'LM Studio' / 'settings.json',
        ]
        keys = {'downloadsfolder', 'modelsdirectory', 'modelsfolder', 'modelspath', 'modelsdir'}
        for cfg in settings_files:
            try:
                if cfg.is_file():
                    payload = json.loads(cfg.read_text(encoding='utf-8'))
                    for raw in self._json_strings_with_keys(payload, keys):
                        expanded = os.path.expandvars(os.path.expanduser(raw))
                        if expanded:
                            candidates.append(Path(expanded))
            except Exception:
                pass
        candidates.extend([home / '.lmstudio' / 'models', home / '.cache' / 'lm-studio' / 'models'])
        out: list[Path] = []
        seen: set[str] = set()
        for root in candidates:
            try: key = str(root.resolve()).lower()
            except Exception: key = str(root).lower()
            if key and key not in seen:
                seen.add(key); out.append(root)
        return out

    def _discover_lmstudio_match(self, lms: str, hints: list[str], source: str, *, timeout_s: float = 20.0, job_id: str | None = None) -> dict[str, Any] | None:
        deadline = time.monotonic() + max(1.0, timeout_s)
        attempt = 0
        while time.monotonic() < deadline:
            attempt += 1
            rows: list[dict[str, Any]] = []
            # REST v1 is the fastest authoritative catalog when the server is hot.
            try:
                payload = _http_json('http://127.0.0.1:1234/api/v1/models', timeout=2.0)
                api_rows = payload.get('models') if isinstance(payload, dict) else None
                if isinstance(api_rows, list):
                    rows.extend([r for r in api_rows if isinstance(r, dict)])
            except Exception:
                pass
            # Short CLI fallback only; never allow catalog discovery to freeze import UI.
            if not rows:
                try:
                    rows = self._lmstudio_local_models(lms, timeout_s=5.0)
                except Exception as exc:
                    if job_id:
                        self.repo.write_runtime_event(job_id=job_id, event='lmstudio_catalog_probe_failed', attempt=attempt, error=f'{type(exc).__name__}: {exc}')
            match = self._match_lmstudio_model(rows, hints) or self._match_lmstudio_model(rows, [source.split('/')[-1].replace('-GGUF','')])
            if job_id:
                detail = {'attempt': attempt, 'catalog_rows': len(rows), 'source_hint': source,
                          'matched': bool(match), 'model_key': self._lmstudio_model_key(match) if match else None}
                self.repo.write_runtime_event(job_id=job_id, event='lmstudio_catalog_probe', **detail)
                writer = getattr(self.repo, 'write_lmstudio_import_event', None)
                if callable(writer): writer(job_id, 'lmstudio_catalog_probe', **detail)
            if match:
                return match
            if job_id:
                self._event(job_id, 92, f'IMPORT index heartbeat · probe #{attempt} · rows={len(rows)} · модель пока не видна…')
            time.sleep(1.0)
        return None

    def _register_verified_gguf(self, job_id: str, lms: str, direct: dict[str, Any], source: str,
                                filename: str, hints: list[str]) -> dict[str, Any]:
        """Register a verified GGUF locally without any second network download.

        Target-PC evidence proved that the multi-GB artifact can be complete while an
        older LM Studio native download job is still visible.  To avoid filename locks
        and stale native-job state, heavy models are registered under an independent
        ``ai-effectiveness-lab/<repo>`` namespace in LM Studio's documented
        publisher/repo/file.gguf directory layout.  The verified LocalAppData file is
        kept authoritative and is hard-linked, never moved.
        """
        src = Path(str(direct['path']))
        if not src.is_file():
            raise RuntimeError('verified_gguf_missing_before_import')
        source_size = src.stat().st_size
        source_sha = str(direct.get('sha256') or '')
        source_repo_parts = [p for p in source.replace('\\','/').split('/') if p and p not in {'.','..'}]
        if len(source_repo_parts) < 2:
            raise RuntimeError('invalid_lmstudio_source_for_catalog_registration')

        # Use our own local namespace.  Old v1.2.9-v1.2.11 native LM Studio jobs may
        # still own/lock lmstudio-community/<repo>; a separate namespace cannot collide
        # with those historical external jobs.
        local_repo = re.sub(r'[^A-Za-z0-9._-]+', '-', source_repo_parts[-1]).strip('-') or 'verified-gguf'
        registration_source = f'ai-effectiveness-lab/{local_repo}'
        registration_parts = ['ai-effectiveness-lab', local_repo]

        def trace(event: str, **payload: Any) -> None:
            base = dict(source_path=str(src), source_bytes=source_size, source=source,
                        registration_source=registration_source, filename=filename, sha256=source_sha)
            base.update(payload)
            self.repo.write_runtime_event(job_id=job_id, event=event, **base)
            writer = getattr(self.repo, 'write_lmstudio_import_event', None)
            if callable(writer):
                writer(job_id, event, **base)

        trace('lmstudio_import_begin', verification=direct.get('verification'), transport=direct.get('transport'))
        self._event(job_id, 87, f'IMPORT · VERIFIED GGUF · {source_size/1024/1024:.0f} MB · local namespace {registration_source}')

        roots = self._lmstudio_models_roots()
        trace('lmstudio_models_roots_resolved', roots=[str(r) for r in roots])
        fs_errors: list[str] = []
        linked_targets: list[str] = []

        for root in roots:
            # Diagnostic only: never touch the old official/native target.
            legacy_target = root.joinpath(*source_repo_parts, filename)
            try:
                if legacy_target.exists():
                    trace('lmstudio_legacy_native_target_detected', path=str(legacy_target),
                          bytes=legacy_target.stat().st_size, authoritative=False)
            except Exception as exc:
                trace('lmstudio_legacy_target_probe_failed', path=str(legacy_target), error=f'{type(exc).__name__}: {exc}')

            target = root.joinpath(*registration_parts, filename)
            try:
                self._event(job_id, 89, f'IMPORT FAST · hard-link → {registration_source}/{filename}')
                trace('lmstudio_catalog_link_attempt', root=str(root), target_path=str(target))
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    try:
                        same = os.path.samefile(src, target)
                    except Exception:
                        same = False
                    if same:
                        trace('lmstudio_catalog_link_reused', root=str(root), target_path=str(target))
                    else:
                        # Never trust an unrelated file just because the name matches.
                        stale = target.with_name(target.name + '.stale-' + uuid.uuid4().hex[:8])
                        target.replace(stale)
                        trace('lmstudio_catalog_existing_target_renamed', root=str(root), target_path=str(target), stale_path=str(stale))
                if not target.exists():
                    os.link(src, target)
                linked_targets.append(str(target))
                trace('lmstudio_catalog_link_created', root=str(root), target_path=str(target),
                      samefile=bool(os.path.samefile(src, target)))
                self._event(job_id, 91, 'IMPORT FAST · link готов · LM Studio catalog discovery…')
                match = self._discover_lmstudio_match(lms, hints, registration_source, timeout_s=8, job_id=job_id)
                if match:
                    key = self._lmstudio_model_key(match)
                    trace('lmstudio_import_verified', method='direct_catalog_hardlink', model_key=key, target_path=str(target))
                    self._event(job_id, 96, f'IMPORT VERIFIED · {key}')
                    return {'method':'direct_catalog_hardlink','model':match,'model_key':key,
                            'target_path':str(target),'registration_source':registration_source}
                fs_errors.append(f'{root}:link_created_but_not_discovered')
                trace('lmstudio_catalog_link_not_discovered', root=str(root), target_path=str(target))
            except Exception as exc:
                error = f'{type(exc).__name__}: {exc}'
                fs_errors.append(f'{root}:{error}')
                trace('lmstudio_catalog_link_failed', root=str(root), target_path=str(target), error=error)

        # Short bounded official CLI fallback, using the independent namespace and a
        # hard link.  It can no longer sit silently for 5-15 minutes.
        cli_error = None
        self._event(job_id, 92, 'IMPORT FALLBACK · lms import --hard-link · fuse 15s · heartbeat 2s')
        trace('lmstudio_import_cli_begin', timeout_s=15, linked_targets=linked_targets)
        try:
            self._run_command_heartbeat(job_id,
                [lms, 'import', str(src), '--user-repo', registration_source, '--yes', '--hard-link'],
                timeout=15, label='LM Studio hard-link import fallback', heartbeat_s=2.0)
            trace('lmstudio_import_cli_completed')
            match = self._discover_lmstudio_match(lms, hints, registration_source, timeout_s=6, job_id=job_id)
            if match:
                key = self._lmstudio_model_key(match)
                trace('lmstudio_import_verified', method='lms_import_hardlink', model_key=key)
                self._event(job_id, 96, f'IMPORT VERIFIED · {key}')
                return {'method':'lms_import_hardlink','model':match,'model_key':key,
                        'registration_source':registration_source,'filesystem_errors':fs_errors}
            cli_error = 'lms_import_completed_but_not_discovered'
        except Exception as exc:
            cli_error = f'{type(exc).__name__}: {exc}'
            trace('lmstudio_import_cli_failed', error=cli_error)

        trace('lmstudio_import_failed', filesystem_errors=fs_errors, cli_error=cli_error, linked_targets=linked_targets)
        raise RuntimeError('lmstudio_verified_gguf_registration_failed:namespace=' + registration_source +
                           ';fs=' + ';'.join(fs_errors) + ';cli=' + str(cli_error))

    def _action_lmstudio_download_model(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        """Acquire an LM Studio GGUF without manual UI work.

        Heavy Capacity-Lab candidates use direct Hugging Face resume first. This avoids
        the target-PC LM Studio 0.4.20 native downloader stall observed at 22/1840 MB.
        LM Studio catalog discovery still runs first so already installed models are
        never downloaded twice. Native REST download is only the final fallback.
        """
        lms = _find_lms()
        if not lms:
            raise RuntimeError('LM Studio CLI lms не найден.')
        source = str(params.get('source') or '').strip()
        quant = str(params.get('quantization') or 'Q4_K_M').strip().upper()
        filename = str(params.get('filename') or '').strip()
        expected_bytes = int(params.get('expected_download_bytes') or 0)
        expected_sha256 = str(params.get('expected_sha256') or '').strip().lower()
        revision = str(params.get('revision') or 'main').strip()
        prefer_direct = bool(params.get('prefer_direct'))
        if expected_sha256 and not re.fullmatch(r'[0-9a-f]{64}', expected_sha256):
            raise ValueError('invalid_expected_sha256')
        hints = [str(x) for x in (params.get('match_hints') or []) if str(x).strip()]
        if not source or len(source) > 300:
            raise ValueError('invalid_lmstudio_model_source')
        if not hints:
            hints = [source.split('/')[-1].replace('-GGUF',''), quant]

        self._event(job_id, 5, 'LM Studio: быстрый local catalog probe…')
        try:
            rows = self._lmstudio_local_models(lms, timeout_s=6.0)
        except Exception as exc:
            rows = []
            self.repo.write_runtime_event(job_id=job_id, event='lmstudio_initial_catalog_probe_failed', error=f'{type(exc).__name__}: {exc}')
            self._event(job_id, 6, 'Local catalog CLI не ответил быстро · продолжаю по verified cache без ожидания…')
        match = self._match_lmstudio_model(rows, hints)
        if match:
            key = self._lmstudio_model_key(match)
            self._event(job_id, 95, f'Модель уже скачана: {key}')
            return {'already_present': True, 'model_key': key, 'model': match, 'source': source,
                    'quantization': quant, 'revision': revision, 'acquisition_method': 'local_catalog'}

        errors: list[str] = []
        acquisition_method = ''
        native_job = None
        direct = None

        # v1.2.10: 3B/7B go straight to our resumable HTTPS downloader. On the target
        # PC LM Studio native download repeatedly stalled after ~22 MB, so it is no
        # longer allowed to consume the first minutes of every heavy-model run.
        if prefer_direct and filename:
            try:
                self._event(job_id, 10, f'DIRECT FIRST · Hugging Face resumable · {filename}')
                direct = self._download_hf_resumable(job_id, source, filename, expected_bytes, expected_sha256, revision)
            except RuntimeJobCancelled:
                raise
            except Exception as exc:
                errors.append('direct=' + f'{type(exc).__name__}: {exc}')
                if prefer_direct:
                    # Heavy model acquisition owns its resumable cache. Do not enqueue a
                    # second LM Studio native download for the same GGUF: older builds left
                    # orphan/stale jobs visible in LM Studio even after our file was complete.
                    self.repo.write_runtime_event(job_id=job_id, event='lmstudio_native_fallback_suppressed', reason='heavy_model_cache_authoritative', error=errors[-1])
                    raise RuntimeError('heavy_verified_cache_download_failed:' + errors[-1]) from exc
                self._event(job_id, 24, 'Direct Hugging Face path не завершился — пробую lms get как резерв…')
            else:
                # Once a GGUF is SHA-256 verified, NEVER fall back to another download
                # merely because LM Studio import/discovery is flaky. Re-downloading a
                # multi-GB artifact would destroy the value of resumable acquisition.
                self._event(job_id, 87, 'GGUF VERIFIED · регистрирую локальный файл в LM Studio без повторного скачивания…')
                registration = self._register_verified_gguf(job_id, lms, direct, source, filename, hints)
                acquisition_method = f"verified_cache+{registration.get('method') or 'catalog_registration'}"
                match = registration.get('model')
                key = str(registration.get('model_key') or '')
                if not key:
                    raise RuntimeError('lmstudio_registration_model_key_missing')
                self._event(job_id, 96, f'IMPORT VERIFIED · model_key={key}')
                return {'already_present': False, 'model_key': key, 'model': match, 'source': source,
                        'quantization': quant, 'revision': revision, 'native_job_id': None,
                        'acquisition_method': acquisition_method, 'direct_download': direct,
                        'registration': registration, 'fallback_errors': errors}

        # CLI fallback. This is also the first path for non-heavy models if they are absent.
        if not acquisition_method:
            hf_spec = self._lmstudio_hf_url(source, quant)
            try:
                self._event(job_id, 26, f'lms get fallback · {quant}')
                self._run_command(job_id, [lms, 'get', hf_spec, '--gguf'], timeout=int(params.get('cli_timeout_s') or 600))
                acquisition_method = 'lms_get_huggingface_url'
            except Exception as exc:
                errors.append('cli=' + f'{type(exc).__name__}: {exc}')
                self._event(job_id, 30, 'lms get не завершился — пробую короткий native LM Studio fallback…')

        # Native REST downloader is intentionally LAST and tightly bounded. It can still
        # help on installations where direct HF traffic is filtered but LM Studio works.
        if not acquisition_method:
            try:
                try:
                    _http_json('http://127.0.0.1:1234/v1/models', timeout=1.5)
                except Exception:
                    start_cmd = subprocess.run([lms, 'server', 'start', '--port', '1234'], capture_output=True, text=True,
                                               timeout=90, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    if start_cmd.returncode != 0:
                        raise RuntimeError((start_cmd.stderr or start_cmd.stdout)[-1200:] or 'lmstudio_server_start_failed')
                model_url = source if source.startswith(('http://','https://')) else 'https://huggingface.co/' + source
                download = _http_json('http://127.0.0.1:1234/api/v1/models/download', {'model': model_url, 'quantization': quant}, timeout=20.0)
                status = str(download.get('status') or '')
                if status not in {'completed','already_downloaded'}:
                    native_job = str(download.get('job_id') or '')
                    if not native_job:
                        raise RuntimeError('lmstudio_download_job_id_missing:' + json.dumps(download, ensure_ascii=False)[:800])
                    native_phase_timeout = max(60.0, float(params.get('native_phase_timeout_s') or 180.0))
                    deadline = time.monotonic() + min(float(params.get('timeout_s') or 7200), native_phase_timeout)
                    stall_timeout = max(30.0, float(params.get('stall_timeout_s') or 60.0))
                    last_bytes = -1
                    last_progress_at = time.monotonic()
                    last_log_at = 0.0
                    while time.monotonic() < deadline:
                        state = _http_json(f'http://127.0.0.1:1234/api/v1/models/download/status/{native_job}', timeout=10.0)
                        status = str(state.get('status') or '')
                        downloaded = int(state.get('downloaded_bytes') or state.get('completed_bytes') or 0)
                        total = int(state.get('total_size_bytes') or download.get('total_size_bytes') or 0)
                        speed = int(state.get('bytes_per_second') or 0)
                        now = time.monotonic()
                        if downloaded > last_bytes:
                            last_bytes = downloaded; last_progress_at = now
                        if now - last_log_at >= 8 or status in {'completed','already_downloaded','failed'}:
                            progress = 32 + (int(downloaded / total * 50) if total and downloaded else 0)
                            detail = f' · {downloaded/1024/1024:.0f}/{total/1024/1024:.0f} MB' if total else ''
                            if speed:
                                detail += f' · {speed/1024/1024:.1f} MB/s'
                            self._event(job_id, min(84, progress), f'LM Studio native LAST fallback: {status}{detail}')
                            last_log_at = now
                        if status in {'completed','already_downloaded'}:
                            break
                        if status == 'failed':
                            raise RuntimeError('lmstudio_download_failed:' + json.dumps(state, ensure_ascii=False)[:1200])
                        if now - last_progress_at >= stall_timeout:
                            raise TimeoutError(f'lmstudio_download_stalled:{downloaded}:{int(now-last_progress_at)}s')
                        time.sleep(1.0)
                    else:
                        raise TimeoutError(f'lmstudio_native_phase_timeout:{int(native_phase_timeout)}s')
                acquisition_method = 'lmstudio_native_last_fallback'
            except Exception as exc:
                errors.append('native=' + f'{type(exc).__name__}: {exc}')
                raise RuntimeError('lmstudio_download_all_methods_failed:' + ';'.join(errors)) from exc

        self._event(job_id, 92, 'Проверяю скачанную модель через lms ls --json…')
        rows = self._lmstudio_local_models(lms)
        match = self._match_lmstudio_model(rows, hints)
        if not match:
            match = self._match_lmstudio_model(rows, [source.split('/')[-1].replace('-GGUF','')])
        if not match:
            raise RuntimeError('lmstudio_download_completed_but_model_not_discovered:' + acquisition_method)
        key = self._lmstudio_model_key(match)
        return {'already_present': False, 'model_key': key, 'model': match, 'source': source,
                'quantization': quant, 'revision': revision, 'native_job_id': native_job,
                'acquisition_method': acquisition_method, 'direct_download': direct,
                'fallback_errors': errors}

    def _action_lmstudio_estimate_model(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        lms = _find_lms()
        if not lms:
            raise RuntimeError('LM Studio CLI lms не найден.')
        model_key = str(params.get('model_key') or '').strip()
        if not model_key:
            raise ValueError('model_key_required')
        context = max(512, min(int(params.get('context_length') or 2048), 32768))
        gpu = str(params.get('gpu') or 'auto').strip().lower()
        auto_gpu = gpu in {'auto', ''}
        self._event(job_id, 15, f"Оцениваю память {model_key} · GPU={'AUTO (no --gpu)' if auto_gpu else gpu} · ctx={context}…")
        # Target LM Studio CLI rejects the literal value `--gpu auto`.  AUTO is the
        # documented/default behavior when the flag is omitted, so omit it entirely.
        cmd = [lms, 'load', '--estimate-only', model_key]
        if not auto_gpu:
            cmd += ['--gpu', gpu]
        cmd += ['--context-length', str(context)]
        result = self._run_command(job_id, cmd, timeout=180)
        text = (result.get('stdout_tail') or '') + '\n' + (result.get('stderr_tail') or '')
        gpu_bytes = self._parse_memory_value(text, 'Estimated GPU Memory')
        total_bytes = self._parse_memory_value(text, 'Estimated Total Memory')
        low = text.lower()
        loadable = None
        if 'may not be loaded' in low or 'cannot be loaded' in low or 'not enough' in low:
            loadable = False
        elif 'may be loaded' in low:
            loadable = True
        confidence_match = re.search(r'Confidence:\s*([A-Za-z]+)', text, flags=re.IGNORECASE)
        offload_match = re.search(r'GPU\s+Offload:\s*([^\r\n]+)', text, flags=re.IGNORECASE)
        confidence = confidence_match.group(1).upper() if confidence_match else None
        reported_offload = offload_match.group(1).strip() if offload_match else None
        self._event(job_id, 95, f"Memory estimate готов · confidence={confidence or 'UNKNOWN'} · reported offload={reported_offload or 'unknown'}.")
        return {
            'model_key': model_key, 'gpu': 'auto' if auto_gpu else gpu, 'context_length': context,
            'gpu_flag_omitted': auto_gpu, 'estimated_gpu_bytes': gpu_bytes, 'estimated_total_bytes': total_bytes,
            'loadable_hint': loadable, 'confidence': confidence, 'reported_gpu_offload': reported_offload,
            'raw_tail': text[-2400:],
        }

    def _action_lmstudio_load_model(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        lms = _find_lms()
        if not lms:
            raise RuntimeError('LM Studio CLI lms не найден.')
        model_key = str(params.get('model_key') or '').strip()
        if not model_key:
            raise ValueError('model_key_required')
        context = max(512, min(int(params.get('context_length') or 2048), 32768))
        gpu = str(params.get('gpu') or 'auto').strip().lower()
        auto_gpu = gpu in {'auto', ''}
        ttl = max(30, min(int(params.get('ttl') or 300), 86400))
        identifier = re.sub(r'[^A-Za-z0-9._-]+', '-', str(params.get('identifier') or ('capacity-' + uuid.uuid4().hex[:8])))[:100]
        strategy = str(params.get('load_strategy') or 'cli').strip().lower()
        self._event(job_id, 8, 'LM Studio: освобождаю ранее загруженные модели…')
        subprocess.run([lms, 'unload', '--all'], capture_output=True, text=True, timeout=90, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        rest_result = None
        if strategy == 'rest_advanced':
            body: dict[str, Any] = {'model': model_key, 'context_length': context, 'echo_load_config': True}
            if params.get('eval_batch_size') is not None:
                body['eval_batch_size'] = max(1, min(int(params.get('eval_batch_size')), 4096))
            if params.get('flash_attention') is not None:
                body['flash_attention'] = bool(params.get('flash_attention'))
            if params.get('offload_kv_cache_to_gpu') is not None:
                body['offload_kv_cache_to_gpu'] = bool(params.get('offload_kv_cache_to_gpu'))
            self._event(job_id, 20, f"MEMORY TUNED REST load · ctx={context} · batch={body.get('eval_batch_size','auto')} · flash={body.get('flash_attention','auto')} · KV→GPU={body.get('offload_kv_cache_to_gpu','auto')}…")
            rest_result = _http_json('http://127.0.0.1:1234/api/v1/models/load', body, timeout=float(params.get('timeout_s') or 900))
            if str(rest_result.get('status') or '').lower() != 'loaded':
                raise RuntimeError('lmstudio_rest_load_not_loaded:' + json.dumps(rest_result, ensure_ascii=False)[:1600])
            identifier = str(rest_result.get('instance_id') or rest_result.get('model_instance_id') or rest_result.get('id') or model_key)
            result = {'stdout_tail': json.dumps(rest_result, ensure_ascii=False)[-1600:], 'stderr_tail': ''}
        else:
            gpu_label = 'AUTO (no --gpu)' if auto_gpu else gpu
            self._event(job_id, 20, f'Загружаю {model_key} · GPU={gpu_label} · ctx={context} · TTL={ttl}s…')
            cmd = [lms, 'load', model_key]
            if not auto_gpu:
                cmd += ['--gpu', gpu]
            cmd += ['--context-length', str(context), '--ttl', str(ttl), '--identifier', identifier]
            result = self._run_lms_load_command(job_id, cmd, timeout=int(params.get('timeout_s') or 900))
        self._event(job_id, 88, 'Проверяю фактически загруженный instance…')
        proc = subprocess.run([lms, 'ps', '--json'], capture_output=True, text=True, timeout=90, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        loaded = self._json_from_command_output(proc.stdout) if proc.returncode == 0 else []
        rows = loaded if isinstance(loaded, list) else ((loaded or {}).get('models') or (loaded or {}).get('loadedModels') or (loaded or {}).get('data') or []) if isinstance(loaded, dict) else []
        actual_row = None
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            ids = {str(row.get(k) or '') for k in ('identifier','id','modelKey','model_key','key','name')}
            if identifier in ids or model_key in ids:
                actual_row = row; break
        if actual_row is None and isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict):
            actual_row = rows[0]
        actual_config = None
        if isinstance(actual_row, dict):
            actual_config = actual_row.get('config') or actual_row.get('loadConfig') or actual_row.get('load_config') or actual_row
        if strategy == 'rest_advanced' and isinstance(rest_result, dict) and isinstance(rest_result.get('load_config'), dict):
            actual_config = rest_result.get('load_config')
        return {'model_key':model_key,'identifier':identifier,'gpu_requested':'auto' if auto_gpu else gpu,'gpu_flag_omitted':auto_gpu,
                'context_length':context,'ttl':ttl,'load_strategy':strategy,'loaded_models':loaded,
                'actual_loaded_model':actual_row,'actual_load_config':actual_config,
                'rest_load_response':rest_result,'load_output_tail':(result.get('stdout_tail') or '')[-1600:],
                'load_progress_max':result.get('load_progress_max'), 'command_pid':result.get('command_pid')}


    def _resolve_lmstudio_model_file(self, lms: str, model_key: str) -> Path:
        rows = self._lmstudio_local_models(lms, timeout_s=20.0)
        row = next((r for r in rows if self._lmstudio_model_key(r) == model_key), None)
        if row is None:
            row = self._match_lmstudio_model(rows, [model_key])
        if row is None:
            raise RuntimeError('lmstudio_model_file_not_found:' + model_key)
        raw = str(row.get('path') or row.get('modelPath') or row.get('filePath') or row.get('indexedModelIdentifier') or '').strip()
        if not raw:
            raise RuntimeError('lmstudio_model_path_missing:' + model_key)
        candidate = Path(os.path.expandvars(os.path.expanduser(raw)))
        if candidate.is_file():
            return candidate
        for root in self._lmstudio_models_roots():
            joined = root / raw
            if joined.is_file():
                return joined
        # lms may expose an indexed identifier while the actual file lives below the model root.
        leaf = Path(raw).name
        for root in self._lmstudio_models_roots():
            try:
                matches = list(root.rglob(leaf))
            except Exception:
                matches = []
            if matches:
                return matches[0]
        raise RuntimeError('lmstudio_model_file_not_found_on_disk:' + raw)

    @staticmethod
    def _versionish_key(path: Path) -> tuple[int, ...]:
        nums = re.findall(r'(?<!\d)(\d+)(?!\d)', path.parent.name)
        return tuple(int(x) for x in nums[-4:]) if nums else (0,)

    def _find_lmstudio_llama_server(self) -> Path:
        home = Path(os.environ.get('USERPROFILE') or str(Path.home()))
        root = home / '.lmstudio' / 'extensions' / 'backends'
        candidates: list[Path] = []
        if root.is_dir():
            candidates.extend(root.glob('llama.cpp-win-x86_64-vulkan-avx2-*/llama-server.exe'))
            if not candidates:
                candidates.extend(root.glob('llama.cpp-win-x86_64-vulkan-*/llama-server.exe'))
            if not candidates:
                candidates.extend(root.glob('llama.cpp-win-x86_64-*/llama-server.exe'))
        candidates = [c for c in candidates if c.is_file()]
        if not candidates:
            raise RuntimeError('lmstudio_bundled_llama_server_not_found')
        candidates.sort(key=self._versionish_key, reverse=True)
        return candidates[0]

    @staticmethod
    def _port_is_free(host: str, port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.25)
            return sock.connect_ex((host, int(port))) != 0

    @staticmethod
    def _direct_llama_command(exe: str, model_file: str, identifier: str, *, port: int, context: int, n_gpu_layers: int, batch_size: int, ubatch_size: int, parallel: int, flash_attention: bool, kv_offload: bool, threads: int = 4, mlock: bool = False, fit: str = 'off') -> list[str]:
        # IMPORTANT: `--gpu 0.02` in LMS means layer offload ratio, NOT a 2% GPU-utilization cap.
        # For the strict ladder we control the actual llama.cpp knobs instead of inheriting
        # LM Studio per-model defaults (which were batch=2048, parallel=4, KV GPU and mlock).
        cmd = [
            exe, '--model', model_file, '--alias', identifier, '--host', '127.0.0.1', '--port', str(int(port)),
            '--no-ui', '--jinja', '--ctx-size', str(int(context)), '--fit', 'on' if str(fit).lower() == 'on' else 'off', '--n-gpu-layers', str(max(0, int(n_gpu_layers))),
            '--batch-size', str(max(1, int(batch_size))), '--ubatch-size', str(max(1, int(ubatch_size))),
            '--parallel', str(max(1, int(parallel))), '--threads', str(max(1, int(threads))), '--cache-type-k', 'f16', '--cache-type-v', 'f16',
            '--flash-attn', 'on' if flash_attention else 'off',
            '--kv-offload' if kv_offload else '--no-kv-offload',
        ]
        # Capacity profiles deliberately leave mlock off. Local Model Chat exposes it
        # as an explicit advanced toggle so the UI never inherits a hidden runtime default.
        if mlock:
            cmd.append('--mlock')
        return cmd

    @staticmethod
    def _direct_llama_failure_class(log_text: str, returncode: int | None) -> str:
        low = str(log_text or '').lower()
        if 'erroroutofdevicememory' in low or 'failed to allocate pinned memory' in low or 'device memory allocation' in low:
            return 'VULKAN_DEVICE_OOM'
        if 'erroroutofhostmemory' in low:
            return 'VULKAN_HOST_OOM'
        code = int(returncode or 0) & 0xFFFFFFFF
        if code == 0xC0000409:
            return 'ENGINE_FAST_FAIL_0xC0000409'
        if int(returncode or 0) == 1:
            return 'ENGINE_EXIT_1'
        return 'ENGINE_EXIT_UNKNOWN'

    def _action_lmstudio_direct_load_model(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        self._windows_required()
        lms = _find_lms()
        if not lms:
            raise RuntimeError('LM Studio CLI lms не найден.')
        model_key = str(params.get('model_key') or '').strip()
        if not model_key:
            raise ValueError('model_key_required')
        identifier = re.sub(r'[^A-Za-z0-9._-]+', '-', str(params.get('identifier') or ('capacity-direct-' + uuid.uuid4().hex[:8])))[:100]
        raw_port = params.get('port')
        port = int(raw_port) if raw_port is not None else 1234
        dynamic_port = port <= 0
        if dynamic_port:
            # Capacity Lab uses an ephemeral loopback port so STRICT probes never collide
            # with LM Studio managed :1234 or Local Model Chat :12345.
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind(('127.0.0.1', 0))
                port = int(probe.getsockname()[1])
        if not 1024 <= port <= 65535:
            raise ValueError('invalid_direct_llama_port')
        context = max(256, min(int(params.get('context_length') or 1024), 32768))
        n_gpu_layers = max(0, int(params.get('n_gpu_layers') or 0))
        batch_size = max(16, min(int(params.get('eval_batch_size') or 128), 2048))
        ubatch_size = max(8, min(int(params.get('ubatch_size') or min(64, batch_size)), batch_size))
        parallel = max(1, min(int(params.get('parallel') or 1), 4))
        flash = bool(params.get('flash_attention', True))
        kv_offload = bool(params.get('offload_kv_cache_to_gpu', False))
        threads = max(1, min(int(params.get('threads') or 4), 64))
        mlock = bool(params.get('mlock', False))
        fit = str(params.get('fit') or 'off').lower()
        fit = fit if fit in {'on', 'off'} else 'off'
        isolate_lmstudio = bool(params.get('isolate_lmstudio', True))
        stale_alias_prefix = re.sub(r'[^A-Za-z0-9._-]+', '-', str(params.get('stale_alias_prefix') or 'capacity-'))[:40] or 'capacity-'

        if isolate_lmstudio:
            self._event(job_id, 10, 'STRICT llama.cpp: освобождаю LM Studio managed server перед контролируемым запуском…')
            for args in (['unload', '--all'], ['server', 'stop']):
                try:
                    subprocess.run([lms, *args], capture_output=True, text=True, timeout=60, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                except Exception:
                    pass
        else:
            self._event(job_id, 10, f'STRICT llama.cpp: отдельный порт {port}; LM Studio managed server не трогаю…')
        # Remove a stale strict process from an interrupted prior run of the same surface.
        if os.name == 'nt':
            ps = shutil.which('powershell.exe') or shutil.which('powershell')
            if ps:
                pattern = stale_alias_prefix.replace("'", "") + '*'
                script = f"Get-CimInstance Win32_Process | Where-Object {{$_.Name -eq 'llama-server.exe' -and $_.CommandLine -like '*--alias {pattern}'}} | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}"
                try: subprocess.run([ps, '-NoProfile', '-Command', script], capture_output=True, text=True, timeout=15, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                except Exception: pass
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not self._port_is_free('127.0.0.1', port):
            time.sleep(0.25)
        if not self._port_is_free('127.0.0.1', port):
            raise RuntimeError(f'direct_llama_port_busy:{port}')

        model_file = self._resolve_lmstudio_model_file(lms, model_key)
        exe = self._find_lmstudio_llama_server()
        cmd = self._direct_llama_command(str(exe), str(model_file), identifier, port=port, context=context, n_gpu_layers=n_gpu_layers, batch_size=batch_size, ubatch_size=ubatch_size, parallel=parallel, flash_attention=flash, kv_offload=kv_offload, threads=threads, mlock=mlock, fit=fit)
        safe_cmd = self._safe_command(cmd)
        seq = self._command_seq.get(job_id, 0) + 1; self._command_seq[job_id] = seq
        log_dir = self.repo.runtime_commands_dir / job_id
        log_dir.mkdir(parents=True, exist_ok=True)
        out_path = log_dir / f'{seq:03d}.direct-llama.log'
        self.repo.write_runtime_event(job_id=job_id, event='command_started', command_no=seq, command=safe_cmd, mode='direct_llama_strict')
        started = time.perf_counter()
        log_handle = open(out_path, 'ab', buffering=0)
        proc = subprocess.Popen(cmd, stdout=log_handle, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        log_handle.close()
        self._set_job_diagnostics(job_id, command_pid=proc.pid, load_stage='DIRECT_LLAMA_STARTING', load_progress_percent=0)
        self._event(job_id, 25, f'STRICT llama.cpp · PID {proc.pid} · layers={n_gpu_layers} · ctx={context} · batch={batch_size}/{ubatch_size} · parallel={parallel} · KV={"GPU" if kv_offload else "RAM"}')
        timeout_s = max(30, min(int(params.get('timeout_s') or 600), 1800))
        next_event = 0.0
        while True:
            self._control_gate(job_id)
            elapsed = time.perf_counter() - started
            rc = proc.poll()
            if rc is not None:
                tail = ''
                try: tail = out_path.read_text(encoding='utf-8', errors='replace')[-5000:]
                except Exception: pass
                failure_class = self._direct_llama_failure_class(tail, rc)
                # Keep the complete native stderr/stdout in the command log instead of
                # stuffing several kilobytes into Capacity Lab's visible error card.
                # The concise exception still carries every classification field needed
                # by the caller; forensic evidence remains available through log_file.
                last_error = ''
                for line in reversed([row.strip() for row in tail.splitlines() if row.strip()]):
                    low = line.lower()
                    if any(marker in low for marker in ('erroroutofdevicememory', 'unable to allocate vulkan', 'failed to allocate', 'model_load_failed', 'exiting due to model loading error')):
                        last_error = line[-700:]
                        break
                self._set_job_diagnostics(
                    job_id, load_stage='DIRECT_LLAMA_EXITED', alive_seconds=round(elapsed,2),
                    returncode=rc, failure_class=failure_class, engine_log_file=str(out_path),
                    engine_last_error=last_error or None,
                )
                detail = f' last_error={last_error}' if last_error else ''
                raise RuntimeError(
                    f'direct_llama_exited_before_healthy class={failure_class} rc={rc} '
                    f'pid={proc.pid} alive={elapsed:.1f}s log_file={out_path}{detail}'
                )
            try:
                health = _http_json(f'http://127.0.0.1:{port}/health', timeout=1.0)
                if str(health.get('status') or '').lower() == 'ok':
                    break
            except RuntimeHTTPError as exc:
                # 503 = model still loading, which is expected. Preserve other bodies.
                if exc.status != 503:
                    self.repo.write_runtime_event(job_id=job_id, event='direct_health_http_error', status=exc.status, body=exc.body[-1600:])
            except Exception:
                pass
            if elapsed >= timeout_s:
                self._terminate_process_tree(proc)
                raise TimeoutError(f'direct_llama_load_timeout:{int(elapsed)}s pid={proc.pid}')
            if elapsed >= next_event:
                pct = min(84, 25 + int(elapsed / max(1.0, timeout_s) * 55))
                self._event(job_id, pct, f'STRICT llama.cpp loading · PID {proc.pid} · {int(elapsed)}s · waiting /health')
                next_event = elapsed + 3.0
            time.sleep(0.25)
        elapsed = time.perf_counter() - started
        actual = {
            'runtime': exe.parent.name, 'executable': str(exe), 'n_gpu_layers': n_gpu_layers, 'ctx_size': context,
            'batch_size': batch_size, 'ubatch_size': ubatch_size, 'parallel': parallel, 'threads': threads,
            'flash_attention': 'on' if flash else 'off', 'kv_offload': kv_offload, 'mlock': mlock, 'mmap': True, 'fit': fit,
            'port': port, 'dynamic_port': dynamic_port, 'control_mode': 'DIRECT_STRICT_LLAMA_CPP',
        }
        payload = {'at':utc_now(),'job_id':job_id,'command_no':seq,'command':safe_cmd,'mode':'direct_llama_strict','pid':proc.pid,'healthy':True,'duration_ms':round(elapsed*1000,2),'log_file':str(out_path),'actual_load_config':actual}
        self.repo.persist_runtime_command(job_id, seq, payload)
        self.repo.write_runtime_event(job_id=job_id, event='direct_llama_healthy', command_no=seq, pid=proc.pid, duration_ms=payload['duration_ms'], actual_load_config=actual)
        self._set_job_diagnostics(job_id, load_stage='HEALTHY', alive_seconds=round(elapsed,2), command_pid=proc.pid, load_progress_percent=100)
        self._event(job_id, 92, f'STRICT llama.cpp HEALTHY · PID {proc.pid} · {elapsed:.1f}s')
        return {
            'model_key': model_key, 'identifier': identifier, 'gpu_requested': str(params.get('gpu') or ''),
            'context_length': context, 'load_strategy': 'llama_direct_strict', 'actual_load_config': actual,
            'process_pid': proc.pid, 'port': port, 'dynamic_port': dynamic_port,
            'base_url': f'http://127.0.0.1:{port}/v1', 'health_url': f'http://127.0.0.1:{port}/health',
            'model_file': str(model_file), 'runtime_executable': str(exe), 'load_progress_max': 100, 'command_pid': proc.pid,
        }

    def _action_lmstudio_direct_stop(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        pid = int(params.get('pid') or 0)
        port = int(params.get('port') or 0)
        stopped = False
        if pid > 0 and os.name == 'nt':
            try:
                proc = subprocess.run(['taskkill','/PID',str(pid),'/T','/F'], capture_output=True, text=True, timeout=15, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                stopped = proc.returncode == 0
            except Exception:
                pass
        alias_prefix = re.sub(r'[^A-Za-z0-9._-]+', '-', str(params.get('stale_alias_prefix') or 'capacity-'))[:40] or 'capacity-'
        if os.name == 'nt':
            ps = shutil.which('powershell.exe') or shutil.which('powershell')
            if ps:
                pattern = alias_prefix.replace("'", "") + '*'
                script = f"$x=@(Get-CimInstance Win32_Process | Where-Object {{$_.Name -eq 'llama-server.exe' -and $_.CommandLine -like '*--alias {pattern}'}}); $x | ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}; [pscustomobject]@{{count=$x.Count}} | ConvertTo-Json -Compress"
                try:
                    r = subprocess.run([ps,'-NoProfile','-Command',script], capture_output=True, text=True, timeout=15, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    stopped = stopped or ('"count":0' not in (r.stdout or ''))
                except Exception:
                    pass
        # Cleanup is complete only when the exact probe port is bindable again.
        port_released = True
        if port > 0:
            deadline = time.monotonic() + 20.0
            port_released = self._port_is_free('127.0.0.1', port)
            while time.monotonic() < deadline and not port_released:
                time.sleep(0.2)
                port_released = self._port_is_free('127.0.0.1', port)
        self._event(job_id, 90, f'STRICT llama.cpp stop · pid={pid or "scan"} · port={port or "n/a"} · released={port_released} · alias={alias_prefix}*')
        return {'pid':pid or None,'port':port or None,'stopped':stopped,'port_released':port_released,'stale_alias_scan':alias_prefix}

    def _action_lmstudio_unload_model(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        lms = _find_lms()
        if not lms:
            raise RuntimeError('LM Studio CLI lms не найден.')
        identifier = str(params.get('identifier') or '').strip()
        self._event(job_id, 25, f"Выгружаю LM Studio model {identifier or 'ALL'}…")
        args = [lms, 'unload', identifier] if identifier else [lms, 'unload', '--all']
        proc = subprocess.run(args, capture_output=True, text=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if proc.returncode != 0 and identifier:
            proc = subprocess.run([lms, 'unload', '--all'], capture_output=True, text=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self._event(job_id, 95, 'LM Studio model unload завершён.')
        return {'identifier':identifier or None,'returncode':proc.returncode,'stdout_tail':(proc.stdout or '')[-1200:],'stderr_tail':(proc.stderr or '')[-1200:]}

    def _action_lmstudio_start(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        port = int(params.get("port", 1234) or 1234)
        if not 1024 <= port <= 65535:
            raise ValueError("invalid_lmstudio_port")
        endpoint = f"http://127.0.0.1:{port}/v1"
        self._event(job_id, 4, "Проверяю LM Studio Local Server…")
        try:
            models = _http_json(endpoint + "/models", timeout=1.5)
            return {"ready": True, "already_running": True, "endpoint": endpoint, "models": [m.get("id", "") for m in models.get("data", [])]}
        except Exception:
            pass
        lms = _find_lms()
        if not lms:
            raise RuntimeError("LM Studio CLI lms не найден. Установите/инициализируйте LM Studio один раз; Local Server после этого запускается из UI.")
        self._event(job_id, 15, f"LM Studio CLI найден: {lms}")
        self._event(job_id, 28, f"Запускаю Local Server на порту {port}…")
        start = subprocess.run([lms, "server", "start", "--port", str(port)], capture_output=True, text=True, timeout=90)
        self._event(job_id, 45, "Жду OpenAI-compatible endpoint LM Studio…")
        deadline = time.monotonic() + 90
        attempt = 0
        while time.monotonic() < deadline:
            attempt += 1
            try:
                models = _http_json(endpoint + "/models", timeout=2)
                self._event(job_id, 95, "LM Studio Local Server READY.")
                return {
                    "ready": True,
                    "already_running": False,
                    "endpoint": endpoint,
                    "models": [m.get("id", "") for m in models.get("data", [])],
                    "lms": lms,
                    "start_returncode": start.returncode,
                    "fallback_used": False,
                }
            except Exception:
                self._event(job_id, min(92, 45 + attempt * 4), f"LM Studio запускается · endpoint check {attempt}…")
                time.sleep(1.2)
        raise RuntimeError(f"LM Studio endpoint не стал READY; cli rc={start.returncode}; {(start.stderr or start.stdout)[-800:]}")

    def _action_lmstudio_stop(self, job_id: str, params: dict[str, Any]) -> dict[str, Any]:
        lms = _find_lms()
        if not lms:
            raise RuntimeError("LM Studio CLI lms не найден.")
        self._event(job_id, 25, "Останавливаю LM Studio Local Server через lms…")
        proc = subprocess.run([lms, "server", "stop"], capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            # Some versions may report non-zero even if there is no active server. Verify endpoint.
            try:
                _http_json("http://127.0.0.1:1234/v1/models", timeout=1.2)
                raise RuntimeError((proc.stderr or proc.stdout)[-1000:] or "LM Studio server stop failed")
            except urllib.error.URLError:
                pass
            except TimeoutError:
                pass
        self._event(job_id, 95, "LM Studio Local Server остановлен.")
        return {"stopped": True, "lms": lms, "returncode": proc.returncode}
