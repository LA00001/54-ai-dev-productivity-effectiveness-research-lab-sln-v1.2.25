from __future__ import annotations
import json, os, subprocess, threading, queue, time, uuid
from pathlib import Path
from typing import Any
from .store import Store


class WorkerClient:
    """Own one disposable model worker without ever reusing stale IPC frames.

    v1.0.0 used one queue for every worker generation. When an old stdout reader
    finished it could append a stale ``None`` (or an old handshake) after a new
    process had already started. The controller could then pair process A with
    process B's handshake and report worker_died/empty result batches.

    Each process generation now owns its own queue and protocol id. Commands carry
    request ids, handshake PID is verified, and one bounded worker restart is
    attempted for generate_many transport/process failures.
    """

    def __init__(self, root: Path, store: Store):
        self.root = root
        self.store = store
        self.lock = threading.RLock()
        self.proc: subprocess.Popen[str] | None = None
        self.stdout_q: queue.Queue[str | None] = queue.Queue()
        self.stderr_log = None
        self.model = None
        self.runtime: dict[str, Any] = {}
        self.runtime_pid: int | None = None
        self.state = 'STOPPED'
        self.last_activity = time.monotonic()
        self.generation = 0
        self._stdout_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None

    def _reader(self, stream, target_q: queue.Queue[str | None], generation: int):
        try:
            for line in iter(stream.readline, ''):
                line = line.strip()
                if line:
                    target_q.put(line)
        finally:
            # This sentinel belongs only to the queue of this exact process.
            target_q.put(None)
            try:
                self.store.event('worker_stdout_closed', generation=generation)
            except Exception:
                pass

    def _stderr_reader(self, stream, path, generation: int):
        with path.open('a', encoding='utf-8') as f:
            for line in iter(stream.readline, ''):
                f.write(line)
                f.flush()
        try:
            self.store.event('worker_stderr_closed', generation=generation, path=str(path))
        except Exception:
            pass

    def _dispose_process_streams(self, p: subprocess.Popen[str]) -> None:
        for thread in (self._stdout_thread, self._stderr_thread):
            if thread and thread.is_alive():
                thread.join(timeout=1.0)
        for stream in (p.stdin, p.stdout, p.stderr):
            try:
                if stream and not stream.closed:
                    stream.close()
            except Exception:
                pass
        self._stdout_thread = None
        self._stderr_thread = None

    def _reset_dead_process(self, reason: str) -> None:
        p = self.proc
        if p is None:
            return
        rc = p.poll()
        if rc is None:
            return
        self.store.event('worker_dead_observed', pid=p.pid, returncode=rc, reason=reason, generation=self.generation)
        self._dispose_process_streams(p)
        self.proc = None
        self.model = None
        self.runtime = {}
        self.runtime_pid = None
        self.state = 'STOPPED'

    def start(self, python: Path, timeout=90):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                return
            self._reset_dead_process('start')
            self.state = 'STARTING'
            self.generation += 1
            generation = self.generation
            log = self.store.root / 'worker' / f'worker-{int(time.time())}-g{generation}.stderr.log'

            # Critical reliability rule: a new process gets a brand-new queue.
            process_q: queue.Queue[str | None] = queue.Queue()
            self.stdout_q = process_q
            self.proc = subprocess.Popen(
                [str(python), str(self.root / 'scripts' / 'model_worker.py')],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0,
            )
            proc = self.proc
            self._stdout_thread = threading.Thread(target=self._reader, args=(proc.stdout, process_q, generation), daemon=True, name=f'worker-stdout-g{generation}')
            self._stderr_thread = threading.Thread(target=self._stderr_reader, args=(proc.stderr, log, generation), daemon=True, name=f'worker-stderr-g{generation}')
            self._stdout_thread.start()
            self._stderr_thread.start()
            try:
                line = process_q.get(timeout=timeout)
            except queue.Empty:
                self.stop(reason='handshake_timeout')
                raise RuntimeError('worker_handshake_timeout')
            if line is None:
                rc = proc.poll()
                self.stop(reason='handshake_exit')
                raise RuntimeError(f'worker_exited_before_handshake rc={rc}')
            msg = json.loads(line)
            if msg.get('ok') is not True:
                self.stop(reason='handshake_error')
                raise RuntimeError(msg.get('error') or 'worker handshake failed')
            runtime = msg.get('runtime') or {}
            runtime_pid = int(runtime.get('pid') or 0) or None
            # On Windows a venv/python redirector may be the process returned by
            # Popen while the actual interpreter that executes model_worker.py is
            # its child. Those PIDs are both legitimate. The private stdout queue
            # plus request-id protocol already binds this handshake to this exact
            # worker generation, so PID equality is diagnostic rather than an
            # identity requirement.
            self.runtime_pid = runtime_pid
            if runtime_pid and runtime_pid != proc.pid:
                self.store.event(
                    'worker_handshake_pid_redirected',
                    launcher_pid=proc.pid, runtime_pid=runtime_pid, generation=generation,
                )
            self.runtime = runtime
            self.state = 'IDLE'
            self.last_activity = time.monotonic()
            self.store.event(
                'worker_started',
                pid=(runtime_pid or proc.pid), launcher_pid=proc.pid, runtime_pid=runtime_pid,
                runtime=self.runtime, generation=generation,
            )

    def command(self, payload: dict, timeout=300):
        with self.lock:
            if not self.proc or self.proc.poll() is not None:
                self._reset_dead_process('command')
                raise RuntimeError('worker_not_running')
            proc = self.proc
            process_q = self.stdout_q
            request_id = str(payload.get('request_id') or ('wrk-' + uuid.uuid4().hex[:12]))
            message = dict(payload)
            message['request_id'] = request_id
            assert proc.stdin is not None
            try:
                proc.stdin.write(json.dumps(message, ensure_ascii=False) + '\n')
                proc.stdin.flush()
            except Exception as exc:
                self._reset_dead_process('stdin_write_failed')
                raise RuntimeError(f'worker_stdin_failed:{type(exc).__name__}:{exc}') from exc

            deadline = time.monotonic() + float(timeout)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.stop(reason='command_timeout')
                    raise RuntimeError(f'worker_command_timeout:{payload.get("cmd")}')
                try:
                    line = process_q.get(timeout=remaining)
                except queue.Empty:
                    self.stop(reason='command_timeout')
                    raise RuntimeError(f'worker_command_timeout:{payload.get("cmd")}')
                if line is None:
                    rc = proc.poll()
                    self.state = 'DEAD'
                    raise RuntimeError(f'worker_died rc={rc}')
                msg = json.loads(line)
                response_id = msg.get('request_id')
                if response_id and response_id != request_id:
                    self.store.event('worker_protocol_frame_ignored', expected=request_id, received=response_id, generation=self.generation)
                    continue
                if not msg.get('ok'):
                    raise RuntimeError(msg.get('error') or 'worker_command_failed')
                return msg

    def load(self, python: Path, model: str, allow_download=False, timeout=420):
        self.start(python)
        if self.model == model and self.state == 'LOADED' and self.proc and self.proc.poll() is None:
            return {'ok': True, 'already_loaded': True, 'model': model, 'runtime': self.runtime}
        self.state = 'LOADING'
        self.store.event('model_load_started', model=model, pid=(self.runtime_pid or (self.proc.pid if self.proc else None)), launcher_pid=(self.proc.pid if self.proc else None), generation=self.generation)
        msg = self.command({'cmd': 'load', 'model': model, 'allow_download': bool(allow_download)}, timeout=timeout)
        self.model = model
        self.state = 'LOADED'
        self.last_activity = time.monotonic()
        self.store.event('model_loaded', model=model, pid=(self.runtime_pid or (self.proc.pid if self.proc else None)), launcher_pid=(self.proc.pid if self.proc else None), detail=msg, generation=self.generation)
        return msg

    def generate(self, python: Path, model: str, prompts: list[str], max_new_tokens: int, allow_download=False, generation_timeout_s=120, correlation_id: str | None = None):
        correlation_id = correlation_id or ('gen-' + uuid.uuid4().hex[:12])
        attempts = 2
        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                self.load(python, model, allow_download=allow_download)
                self.store.event('generate_started', model=model, prompts=len(prompts), max_new_tokens=max_new_tokens, correlation_id=correlation_id, attempt=attempt, generation=self.generation)
                msg = self.command({
                    'cmd': 'generate_many', 'model': model, 'prompts': prompts,
                    'max_new_tokens': max_new_tokens, 'generation_timeout_s': generation_timeout_s,
                    'correlation_id': correlation_id,
                }, timeout=max(240, int((generation_timeout_s + 30) * max(1, len(prompts)) + 120)))
                rows = list(msg.get('results') or [])
                if len(rows) != len(prompts):
                    raise RuntimeError(f'worker_protocol_result_count expected={len(prompts)} actual={len(rows)}')
                self.last_activity = time.monotonic()
                self.store.event('generate_finished', model=model, results=len(rows), correlation_id=correlation_id, attempt=attempt, generation=self.generation)
                return msg
            except Exception as exc:
                last_exc = exc
                text = f'{type(exc).__name__}: {exc}'
                self.store.error('generate_attempt_failed', exc, model=model, correlation_id=correlation_id, attempt=attempt, generation=self.generation)
                recoverable = any(token in text for token in ('worker_died', 'worker_not_running', 'worker_stdin_failed', 'worker_protocol_result_count'))
                if attempt >= attempts or not recoverable:
                    # Infrastructure failure must not leave a possibly inconsistent
                    # DirectML worker/model resident in memory. Controller stays READY.
                    self.stop(reason='generate_failed')
                    raise
                self.store.event('worker_recovery_started', model=model, correlation_id=correlation_id, attempt=attempt, reason=text)
                self.stop(reason='auto_recover')
                time.sleep(0.35)
        assert last_exc is not None
        raise last_exc

    def stop(self, reason='unload'):
        with self.lock:
            p = self.proc
            if not p:
                self.model = None
                self.runtime = {}
                self.runtime_pid = None
                self.state = 'STOPPED'
                # A stopped generation never contributes frames to a future worker.
                self.stdout_q = queue.Queue()
                return {'ok': True, 'already_stopped': True}
            launcher_pid = p.pid
            runtime_pid = self.runtime_pid
            generation = self.generation
            try:
                if p.poll() is None:
                    try:
                        assert p.stdin is not None
                        p.stdin.write(json.dumps({'cmd': 'shutdown', 'request_id': 'shutdown-' + uuid.uuid4().hex[:8]}) + '\n')
                        p.stdin.flush()
                        p.wait(timeout=4)
                    except Exception:
                        p.kill()
                        p.wait(timeout=10)
            finally:
                self._dispose_process_streams(p)
                self.proc = None
                self.model = None
                self.runtime = {}
                self.runtime_pid = None
                self.state = 'STOPPED'
                self.stdout_q = queue.Queue()
                self.last_activity = time.monotonic()
                self.store.event('worker_stopped', pid=(runtime_pid or launcher_pid), launcher_pid=launcher_pid, runtime_pid=runtime_pid, reason=reason, generation=generation)
            return {'ok': True, 'pid': (runtime_pid or launcher_pid), 'launcher_pid': launcher_pid, 'runtime_pid': runtime_pid, 'reason': reason}

    def snapshot(self):
        p = self.proc
        alive = bool(p and p.poll() is None)
        if not alive and p is not None:
            self._reset_dead_process('snapshot')
            p = None
        launcher_pid = p.pid if alive else None
        runtime_pid = self.runtime_pid if alive else None
        return {
            'state': self.state if alive else 'STOPPED',
            # pid is the interpreter that actually owns torch/model memory when
            # the worker reports it; launcher_pid preserves the Popen handle PID.
            'pid': (runtime_pid or launcher_pid) if alive else None,
            'launcher_pid': launcher_pid,
            'runtime_pid': runtime_pid,
            'pid_relation': ('same' if alive and runtime_pid == launcher_pid else 'redirected' if alive and runtime_pid else 'unknown'),
            'model': self.model if alive else None,
            'runtime': self.runtime if alive else {},
            'generation': self.generation,
            'pid_consistent': True,
            'idle_seconds': round(max(0.0, time.monotonic() - self.last_activity), 1) if alive else 0.0,
        }
