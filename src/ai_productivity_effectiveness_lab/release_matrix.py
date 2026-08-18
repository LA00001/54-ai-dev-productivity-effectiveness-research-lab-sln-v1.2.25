from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .coding_benchmark import run_benchmark
from .coding_tasks import SUITES


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _http_json(url: str, payload: dict[str, Any], timeout: float = 20.0) -> dict[str, Any]:
    req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'), headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode('utf-8'))


def _find_lms() -> str | None:
    direct = shutil.which('lms') or shutil.which('lms.exe') or shutil.which('lms.cmd')
    if direct:
        return direct
    home = Path(os.environ.get('USERPROFILE') or str(Path.home()))
    for candidate in (home / '.lmstudio' / 'bin' / 'lms.exe', home / '.lmstudio' / 'bin' / 'lms.cmd', home / '.lmstudio' / 'bin' / 'lms'):
        if candidate.is_file():
            return str(candidate)
    return None


class ReleaseMatrixManager:
    """Sequential 3-runtime × 3-suite release matrix.

    It is intentionally sequential so a small shared GPU is never asked to host three
    benchmark workloads at once. Every cell is persisted before moving to the next.
    """

    SUITE_LABELS = {
        'core': 'CORE QUALITY',
        'contract': 'CONTRACT & EVALUATOR',
        'hard': 'HARD / EDGE ROBUSTNESS',
    }

    def __init__(self, root: Path, repo: Any, resources: Any | None = None, runtime_control: Any | None = None):
        self.root = root
        self.repo = repo
        self.resources = resources
        self.runtime_control = runtime_control
        self._lock = threading.RLock()
        self._active_id = ''
        self._cancel: set[str] = set()

    def is_active(self) -> bool:
        with self._lock:
            return bool(self._active_id)

    def _load(self, matrix_id: str) -> dict[str, Any] | None:
        path = self.repo.matrix_dir(matrix_id) / 'matrix.json'
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            return None

    def get(self, matrix_id: str) -> dict[str, Any]:
        row = self._load(matrix_id)
        if not row:
            raise KeyError(matrix_id)
        return row

    def latest(self) -> dict[str, Any] | None:
        paths = sorted(self.repo.matrices_dir.glob('matrix-*/matrix.json'), key=lambda p: p.stat().st_mtime, reverse=True)
        if not paths:
            return None
        try:
            return json.loads(paths[0].read_text(encoding='utf-8'))
        except Exception:
            return None

    def start(self, payload: dict[str, Any]) -> dict[str, Any]:
        rows = payload.get('models')
        if not isinstance(rows, list) or len(rows) != 3:
            raise ValueError('matrix_requires_exactly_3_models')
        models = []
        for index, item in enumerate(rows, start=1):
            if not isinstance(item, dict):
                raise ValueError('matrix_model_must_be_object')
            provider = str(item.get('provider') or '').strip().lower()
            model = str(item.get('model') or '').strip()
            backend = str(item.get('backend') or 'directml').strip().lower()
            if provider not in {'ollama', 'lmstudio', 'transformers'}:
                raise ValueError(f'unsupported_matrix_provider:{provider}')
            if not model:
                raise ValueError(f'matrix_model_{index}_empty')
            models.append({'row': index, 'provider': provider, 'model': model, 'backend': backend})
        max_new_tokens = max(64, min(int(payload.get('max_new_tokens', 220)), 768))

        # v1.2.5: preflight moved into the background matrix lifecycle. A click must
        # return immediately and show PREPARING/BLOCKED state instead of appearing
        # dead for 30–60 seconds while Windows resource/provider probes run.
        with self._lock:
            if self._active_id:
                active = self._load(self._active_id)
                if active and active.get('status') in {'queued', 'preparing', 'running', 'stopping'}:
                    raise ValueError('matrix_already_running:' + self._active_id)
                self._active_id = ''
            matrix_id = 'matrix-' + uuid.uuid4().hex[:12]
            self._active_id = matrix_id

        cells = []
        ordinal = 0
        for model_row in models:
            for suite in ('core', 'contract', 'hard'):
                ordinal += 1
                cells.append({
                    'ordinal': ordinal,
                    'cell_id': f"m{model_row['row']}-{suite}",
                    'row': model_row['row'],
                    'provider': model_row['provider'],
                    'model': model_row['model'],
                    'backend': model_row['backend'] if model_row['provider'] == 'transformers' else None,
                    'suite': suite,
                    'suite_label': self.SUITE_LABELS[suite],
                    'task_keys': list(SUITES[suite]),
                    'status': 'pending',
                    'benchmark_id': '',
                    'started_at': None,
                    'completed_at': None,
                    'duration_ms': 0,
                    'summary': {},
                    'error': None,
                })

        record = {
            'matrix_run_id': matrix_id,
            'version': '1.2.25',
            'status': 'preparing',
            'sequential': True,
            'gpu_safe_policy': 'one provider row at a time; resource preflight + provider isolation + verified row cleanup + final cleanup',
            'resource_preflight': None,
            'preparation': {'state': 'starting', 'message': 'Проверяю runtime, ресурсы и наличие моделей…', 'progress': 0},
            'blockers': [],
            'started_at': utc_now(),
            'completed_at': None,
            'progress': 0.0,
            'completed_cells': 0,
            'total_cells': 9,
            'current_cell': '',
            'max_new_tokens': max_new_tokens,
            'models': models,
            'suites': {key: {'label': self.SUITE_LABELS[key], 'task_keys': list(value)} for key, value in SUITES.items()},
            'cells': cells,
            'summary': {},
            'row_timings': [],
            'timing': {
                'started_at': None, 'workload_started_at': None, 'workload_completed_at': None, 'finished_at': None,
                'preflight_ms': 0, 'row_prepare_ms': 0, 'active_cells_ms': 0, 'generation_ms': 0,
                'evaluation_ms': 0, 'final_cleanup_ms': 0, 'total_ms': 0, 'overhead_ms': 0,
            },
        }
        record['timing']['started_at'] = record['started_at']
        self.repo.write_matrix(matrix_id, record)
        self.repo.append_matrix_event(matrix_id, 'matrix.preparing', models=models, total_cells=9)
        self.repo.write_log('release_matrix_preparing', matrix_run_id=matrix_id, models=models)
        threading.Thread(target=self._run, args=(matrix_id,), daemon=True, name=matrix_id).start()
        return record

    def stop(self, matrix_id: str) -> dict[str, Any]:
        with self._lock:
            self._cancel.add(matrix_id)
        row = self.get(matrix_id)
        if row.get('status') in {'queued', 'running'}:
            row['status'] = 'stopping'
            row['stop_after_current'] = True
            self.repo.write_matrix(matrix_id, row)
            self.repo.append_matrix_event(matrix_id, 'matrix.stop_requested')
        return row

    @staticmethod
    def _preflight_failures(preflight: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for row in preflight.get('providers', []) or []:
            reasons = list(row.get('reasons') or [])
            if reasons:
                out.append({'provider': row.get('provider'), 'model': row.get('model'), 'reasons': reasons})
        return out

    def _persist_preparation(self, matrix: dict[str, Any], *, state: str, message: str, progress: int, **extra: Any) -> None:
        matrix['status'] = 'preparing' if state not in {'blocked', 'failed'} else state
        matrix['preparation'] = {'state': state, 'message': message, 'progress': max(0, min(100, int(progress))), **extra}
        self.repo.write_matrix(matrix['matrix_run_id'], matrix)
        self.repo.append_matrix_event(matrix['matrix_run_id'], 'matrix.preparation', **matrix['preparation'])

    def _wait_runtime_job(self, matrix: dict[str, Any], job_id: str, label: str, timeout_s: float = 7200.0) -> dict[str, Any]:
        if self.runtime_control is None:
            raise RuntimeError('runtime_control_unavailable')
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            job = self.runtime_control.get_job(job_id)
            self._persist_preparation(
                matrix, state='running',
                message=f"{label}: {job.get('message') or job.get('status')}",
                progress=max(5, min(85, int(job.get('progress') or 0))),
                runtime_job_id=job_id, runtime_job_status=job.get('status'), provider=job.get('provider'),
            )
            if job.get('status') == 'completed':
                return job
            if job.get('status') in {'failed', 'interrupted'}:
                raise RuntimeError(f"runtime_prepare_failed:{job.get('provider')}:{job.get('error') or job.get('message')}")
            time.sleep(0.6)
        raise TimeoutError(f'runtime_prepare_timeout:{job_id}')

    def _auto_remediate_preflight(self, matrix: dict[str, Any], preflight: dict[str, Any]) -> bool:
        """Auto-fix only safe/explicitly requested missing Ollama models.

        Clicking Run with a concrete Ollama model is treated as consent to make that
        model available. HF/LM Studio downloads remain explicit because their size
        and local model management are less predictable.
        """
        changed = False
        for row in preflight.get('providers', []) or []:
            reasons = set(row.get('reasons') or [])
            if row.get('provider') == 'ollama' and reasons == {'ollama_model_not_present'} and self.runtime_control is not None:
                model = str(row.get('model') or '')
                self._persist_preparation(matrix, state='running', message=f'Ollama: модели {model} нет локально — автоматически скачиваю…', progress=8, provider='ollama', model=model)
                job = self.runtime_control.start('ollama_pull', {'model': model})
                self._wait_runtime_job(matrix, job['job_id'], f'Ollama pull {model}')
                changed = True
        return changed

    def _best_effort_unload(self, provider: str, model: str) -> dict[str, Any]:
        try:
            if provider == 'ollama':
                _http_json('http://127.0.0.1:11434/api/generate', {'model': model, 'prompt': '', 'stream': False, 'keep_alive': 0}, timeout=30)
                return {'provider': provider, 'model': model, 'unload': 'requested'}
            if provider == 'lmstudio':
                lms = _find_lms()
                if lms:
                    proc = subprocess.run([lms, 'unload', '--all'], capture_output=True, text=True, timeout=90)
                    return {'provider': provider, 'model': model, 'unload': 'lms unload --all', 'returncode': proc.returncode, 'stderr_tail': (proc.stderr or '')[-600:]}
            if provider == 'transformers':
                _http_json('http://127.0.0.1:8152/api/model/unload', {}, timeout=15)
                return {'provider':provider,'model':model,'unload':'hot_server_api'}
            return {'provider': provider, 'model': model, 'unload': 'not_applicable'}
        except Exception as exc:
            return {'provider': provider, 'model': model, 'unload': 'best_effort_failed', 'error': f'{type(exc).__name__}: {exc}'}

    @staticmethod
    def _cell_summary(result: dict[str, Any]) -> dict[str, Any]:
        group = (result.get('groups') or {}).get('engineering') or next(iter((result.get('groups') or {}).values()), {})
        failures = group.get('failure_counts') or {}
        traces = result.get('rows') or []
        return {
            'pass_at_1': group.get('success_rate', 0),
            'unit_test_pass_rate': group.get('test_pass_rate', 0),
            'contract_pass_rate': group.get('contract_pass_rate', 0),
            'mean_latency_ms': group.get('mean_latency_ms', 0),
            'failure_counts': failures,
            'trace_count': len(traces),
            'harness_errors': int(failures.get('HARNESS_ERROR', 0)),
            'contract_violations': int(failures.get('CONTRACT_VIOLATION', 0)),
        }

    def _run(self, matrix_id: str) -> None:
        resource_scope = None
        current_model: dict[str, Any] | None = None
        final_cleanup: dict[str, Any] | None = None
        matrix_started_perf = time.perf_counter()
        preflight_started_perf = time.perf_counter()
        try:
            matrix = self.get(matrix_id)
            if self.resources is not None:
                resource_scope = self.resources.begin_scope('release_matrix', scope_id=matrix_id, models=matrix.get('models'), total_cells=9)
                self.resources.stage(resource_scope, 'matrix_preflight')
                self._persist_preparation(matrix, state='running', message='Проверяю ресурсы и три runtime…', progress=3)
                preflight = self.resources.matrix_preflight(matrix.get('models') or [])
                matrix['resource_preflight'] = preflight
                self.repo.write_matrix(matrix_id, matrix)
                # Missing Ollama model is an expected/remediable condition: pull it
                # automatically, then repeat the exact same preflight.
                if not preflight.get('ok') and self._auto_remediate_preflight(matrix, preflight):
                    self._persist_preparation(matrix, state='running', message='Повторяю preflight после подготовки Ollama…', progress=88)
                    preflight = self.resources.matrix_preflight(matrix.get('models') or [])
                    matrix['resource_preflight'] = preflight
                    self.repo.write_matrix(matrix_id, matrix)
                if not preflight.get('ok'):
                    blockers = self._preflight_failures(preflight)
                    matrix['status'] = 'blocked'
                    matrix['blockers'] = blockers
                    matrix['completed_at'] = utc_now()
                    matrix['current_cell'] = ''
                    matrix['preparation'] = {'state': 'blocked', 'message': 'Matrix не запущена: preflight нашёл блокирующие причины.', 'progress': 100}
                    self.repo.write_matrix(matrix_id, matrix)
                    self.repo.append_matrix_event(matrix_id, 'matrix.blocked', blockers=blockers, preflight=preflight)
                    matrix.setdefault('timing', {})['preflight_ms'] = round((time.perf_counter() - preflight_started_perf) * 1000, 2)
                    self.repo.write_matrix(matrix_id, matrix)
                    self.repo.write_log('release_matrix_blocked', matrix_run_id=matrix_id, blockers=blockers)
                    return
            matrix.setdefault('timing', {})['preflight_ms'] = round((time.perf_counter() - preflight_started_perf) * 1000, 2)
            matrix['timing']['workload_started_at'] = utc_now()
            matrix['status'] = 'running'
            matrix['preparation'] = {'state': 'completed', 'message': 'Preflight PASS. Запускаю 9 последовательных ячеек.', 'progress': 100}
            matrix['blockers'] = []
            self.repo.write_matrix(matrix_id, matrix)
            self.repo.append_matrix_event(matrix_id, 'matrix.started', resource_scope=resource_scope, preflight=matrix.get('resource_preflight'))
            previous_row = None
            for index, cell in enumerate(matrix['cells']):
                with self._lock:
                    if matrix_id in self._cancel:
                        break

                # Row boundary: release previous provider and isolate/prepare the next one.
                if cell['row'] != previous_row:
                    row_transition_started = time.perf_counter()
                    previous_release_ms = 0.0
                    if current_model is not None and self.resources is not None:
                        release_started = time.perf_counter()
                        receipt = self.resources.release_provider(
                            current_model['provider'], current_model['model'], reason='matrix_row_completed', final=True, scope_id=resource_scope
                        )
                        previous_release_ms = round((time.perf_counter() - release_started) * 1000, 2)
                        self.repo.append_matrix_event(matrix_id, 'matrix.model_release', **receipt)
                    current_model = matrix['models'][cell['row'] - 1]
                    prepare_started = time.perf_counter()
                    if self.resources is not None:
                        self.resources.stage(resource_scope, f"prepare_row_{cell['row']}", provider=current_model['provider'], model=current_model['model'])
                        prep = self.resources.prepare_target(current_model['provider'], current_model['model'], scope_id=resource_scope)
                        pre = self.resources.provider_preflight(current_model['provider'], current_model['model'], current_model.get('backend') or 'directml')
                        self.repo.append_matrix_event(matrix_id, 'matrix.provider_prepared', row=cell['row'], prepare=prep, preflight=pre)
                        if not pre.get('ok'):
                            raise RuntimeError('provider_preflight_failed_after_prepare:' + ';'.join(pre.get('reasons') or []))
                    prepare_ms = round((time.perf_counter() - prepare_started) * 1000, 2)
                    row_timing = {
                        'row': cell['row'], 'provider': current_model['provider'], 'model': current_model['model'],
                        'prepare_ms': prepare_ms, 'previous_row_cleanup_ms': previous_release_ms,
                        'transition_ms': round((time.perf_counter() - row_transition_started) * 1000, 2),
                    }
                    matrix.setdefault('row_timings', []).append(row_timing)
                    matrix.setdefault('timing', {})['row_prepare_ms'] = round(sum(float(r.get('prepare_ms') or 0) for r in matrix['row_timings']), 2)
                    self.repo.write_matrix(matrix_id, matrix)
                    previous_row = cell['row']

                if self.resources is not None:
                    abort = self.resources.should_abort(resource_scope)
                    if abort:
                        raise RuntimeError('resource_safety_abort:' + abort)
                    self.resources.stage(resource_scope, f"cell_{cell['cell_id']}_start", provider=cell['provider'], model=cell['model'], suite=cell['suite'])

                cell['status'] = 'running'
                cell['started_at'] = utc_now()
                matrix['current_cell'] = cell['cell_id']
                self.repo.write_matrix(matrix_id, matrix)
                self.repo.append_matrix_event(matrix_id, 'matrix.cell.started', ordinal=cell['ordinal'], cell_id=cell['cell_id'], provider=cell['provider'], model=cell['model'], suite=cell['suite'])
                started = time.perf_counter()
                try:
                    benchmark_payload = {
                        'provider': cell['provider'], 'model': cell['model'], 'backend': cell.get('backend') or 'directml',
                        'task_keys': cell['task_keys'], 'ab': False, 'profile': 'engineering',
                        'max_new_tokens': matrix['max_new_tokens'], 'allow_download': False,
                        'matrix_run_id': matrix_id, 'matrix_cell_id': cell['cell_id'], 'suite': cell['suite'],
                        'resource_scope_id': resource_scope,
                        'correlation_id': f"{matrix_id}-{cell['cell_id']}",
                    }
                    if self.resources is not None:
                        result = run_benchmark(self.root, benchmark_payload, self.repo, resource_supervisor=self.resources)
                    else:
                        result = run_benchmark(self.root, benchmark_payload, self.repo)
                    self.repo.append_ai_benchmark(result)
                    cell['benchmark_id'] = result['benchmark_id']
                    cell['summary'] = self._cell_summary(result)
                    expected_traces = len(cell.get('task_keys') or [])
                    actual_traces = int(cell['summary'].get('trace_count') or 0)
                    cell['summary']['expected_trace_count'] = expected_traces
                    cell['summary']['trace_complete'] = actual_traces == expected_traces
                    cell['timing'] = dict(result.get('timing') or {})
                    cell['correlation_id'] = result.get('correlation_id')
                    infra_problem = bool(cell['summary']['harness_errors']) or actual_traces != expected_traces
                    if actual_traces != expected_traces and not cell['summary']['harness_errors']:
                        cell['summary']['protocol_error'] = f'incomplete_task_traces expected={expected_traces} actual={actual_traces}'
                    cell['status'] = 'infra_fail' if infra_problem else ('model_degraded' if cell['summary']['pass_at_1'] < 1.0 else 'pass')
                    cell['error'] = None
                    self.repo.write_matrix_cell(matrix_id, cell['ordinal'], cell['cell_id'], {'cell': cell, 'benchmark': result})
                except Exception as exc:
                    cell['status'] = 'failed'
                    cell['error'] = f'{type(exc).__name__}: {exc}'
                    cell['summary'] = {'harness_errors': 1, 'trace_count': 0}
                    cell['timing'] = {'total_ms': round((time.perf_counter() - started) * 1000, 2)}
                    cell['correlation_id'] = f"{matrix_id}-{cell['cell_id']}"
                    self.repo.write_error('release_matrix_cell_failed', exc, matrix_run_id=matrix_id, cell_id=cell['cell_id'])
                    self.repo.write_matrix_cell(matrix_id, cell['ordinal'], cell['cell_id'], {'cell': cell})
                cell['duration_ms'] = round((time.perf_counter() - started) * 1000, 2)
                cell['completed_at'] = utc_now()
                matrix['completed_cells'] = index + 1
                matrix['progress'] = round((index + 1) / 9 * 100, 1)
                matrix['current_cell'] = ''
                self.repo.write_matrix(matrix_id, matrix)
                self.repo.append_matrix_event(matrix_id, 'matrix.cell.completed', ordinal=cell['ordinal'], cell_id=cell['cell_id'], status=cell['status'], summary=cell.get('summary'), timing=cell.get('timing'), correlation_id=cell.get('correlation_id'), error=cell.get('error'))

            with self._lock:
                cancelled = matrix_id in self._cancel
            matrix = self.get(matrix_id)
            matrix['workload_completed_at'] = utc_now()
            matrix.setdefault('timing', {})['workload_completed_at'] = matrix['workload_completed_at']
            matrix['status'] = 'finalizing'
            matrix['terminal_status'] = 'stopped' if cancelled else 'completed'
            matrix['current_cell'] = ''
            counts: dict[str, int] = {}
            total_harness = 0
            incomplete_traces = 0
            for cell in matrix['cells']:
                counts[cell['status']] = counts.get(cell['status'], 0) + 1
                summary = cell.get('summary') or {}
                total_harness += int(summary.get('harness_errors', 0))
                expected = int(summary.get('expected_trace_count') or len(cell.get('task_keys') or []))
                actual = int(summary.get('trace_count') or 0)
                if expected != actual:
                    incomplete_traces += 1
            active_cells_ms = round(sum(float(c.get('duration_ms') or 0) for c in matrix['cells']), 2)
            generation_ms = round(sum(float((c.get('timing') or {}).get('generation_ms') or 0) for c in matrix['cells']), 2)
            evaluation_ms = round(sum(float((c.get('timing') or {}).get('evaluation_ms') or 0) for c in matrix['cells']), 2)
            matrix['timing'].update({'active_cells_ms': active_cells_ms, 'generation_ms': generation_ms, 'evaluation_ms': evaluation_ms})
            matrix['summary'] = {
                'status_counts': counts,
                'completed_cells': matrix.get('completed_cells', 0),
                'total_cells': 9,
                'harness_errors': total_harness,
                'incomplete_trace_cells': incomplete_traces,
                'release_gate': 'PENDING_CLEANUP' if not cancelled and matrix.get('completed_cells') == 9 and total_harness == 0 and incomplete_traces == 0 else 'FAIL',
                'claim_boundary': 'Fast cross-runtime/model release validation. It does not close Model Selection by itself; full frozen benchmark evidence is still required.',
            }
            self.repo.write_matrix(matrix_id, matrix)
            self.repo.append_matrix_event(matrix_id, 'matrix.workload_completed', summary=matrix['summary'], timing=matrix['timing'])
        except Exception as exc:
            matrix = self._load(matrix_id) or {'matrix_run_id': matrix_id, 'cells': []}
            matrix['status'] = 'failed'
            matrix['workload_completed_at'] = utc_now()
            matrix.setdefault('timing', {})['workload_completed_at'] = matrix['workload_completed_at']
            matrix['error'] = f'{type(exc).__name__}: {exc}'
            self.repo.write_matrix(matrix_id, matrix)
            self.repo.write_error('release_matrix_failed', exc, matrix_run_id=matrix_id)
            self.repo.append_matrix_event(matrix_id, 'matrix.failed', error=matrix['error'])
        finally:
            cleanup_started = time.perf_counter()
            if self.resources is None:
                final_cleanup = {'status': 'PASS', 'cleanup_verified': True, 'mode': 'resource_supervisor_not_attached'}
            if self.resources is not None:
                try:
                    final_cleanup = self.resources.release_all(reason='matrix_finally', scope_id=resource_scope)
                    self.repo.append_matrix_event(matrix_id, 'matrix.final_resource_cleanup', cleanup=final_cleanup)
                except Exception as exc:
                    final_cleanup = {'status': 'FAIL', 'error': f'{type(exc).__name__}: {exc}'}
                    self.repo.write_error('matrix_resource_cleanup_failed', exc, matrix_run_id=matrix_id)
                if resource_scope:
                    try:
                        status = (self._load(matrix_id) or {}).get('terminal_status') or (self._load(matrix_id) or {}).get('status', 'unknown')
                        self.resources.end_scope(resource_scope, status=status, final_cleanup=final_cleanup)
                    except Exception:
                        pass
            cleanup_ms = round((time.perf_counter() - cleanup_started) * 1000, 2)
            matrix = self._load(matrix_id) or {'matrix_run_id': matrix_id, 'cells': []}
            timing = matrix.setdefault('timing', {})
            timing['final_cleanup_ms'] = cleanup_ms
            timing['finished_at'] = utc_now()
            timing['total_ms'] = round((time.perf_counter() - matrix_started_perf) * 1000, 2)
            active = float(timing.get('active_cells_ms') or 0)
            timing['overhead_ms'] = round(max(0.0, float(timing['total_ms']) - active), 2)
            matrix['completed_at'] = timing['finished_at']
            terminal_status = matrix.pop('terminal_status', None)
            if matrix.get('status') == 'finalizing':
                matrix['status'] = terminal_status or 'completed'
            summary = matrix.setdefault('summary', {})
            summary['resource_cleanup'] = final_cleanup
            if summary.get('release_gate') == 'PENDING_CLEANUP':
                summary['release_gate'] = 'PASS' if isinstance(final_cleanup, dict) and final_cleanup.get('status') == 'PASS' else 'FAIL'
            self.repo.write_matrix(matrix_id, matrix)
            self.repo.write_matrix_report(matrix_id, self._report(matrix))
            self.repo.append_matrix_event(matrix_id, 'matrix.finished', status=matrix.get('status'), summary=summary, timing=timing)
            self.repo.write_log('release_matrix_finished', matrix_run_id=matrix_id, status=matrix.get('status'), summary=summary, timing=timing)
            with self._lock:
                self._cancel.discard(matrix_id)
                if self._active_id == matrix_id:
                    self._active_id = ''

    @staticmethod
    def _report(matrix: dict[str, Any]) -> str:
        lines = [
            f"# 3×3 Release Matrix · {matrix.get('matrix_run_id', '')}", '',
            f"Status: {matrix.get('status')}",
            f"Started: {matrix.get('started_at')}",
            f"Completed: {matrix.get('completed_at')}",
            f"Release gate: {(matrix.get('summary') or {}).get('release_gate')}",
            f"Total: {float((matrix.get('timing') or {}).get('total_ms') or 0)/1000:.1f}s · active cells {float((matrix.get('timing') or {}).get('active_cells_ms') or 0)/1000:.1f}s · cleanup {float((matrix.get('timing') or {}).get('final_cleanup_ms') or 0)/1000:.1f}s", '',
            '| Model | Provider | CORE | CONTRACT | HARD |',
            '|---|---|---:|---:|---:|',
        ]
        by_row: dict[int, dict[str, dict[str, Any]]] = {}
        for cell in matrix.get('cells', []):
            by_row.setdefault(int(cell['row']), {})[cell['suite']] = cell
        for model in matrix.get('models', []):
            row = by_row.get(int(model['row']), {})
            def fmt(suite: str) -> str:
                cell = row.get(suite, {})
                summary = cell.get('summary') or {}
                return f"{cell.get('status','?')} · {float(summary.get('unit_test_pass_rate',0))*100:.1f}% tests · {float(cell.get('duration_ms') or 0)/1000:.1f}s"
            lines.append(f"| {model['model']} | {model['provider']} | {fmt('core')} | {fmt('contract')} | {fmt('hard')} |")
        lines += ['', 'This matrix is a fast sequential release gate, not the final Level 6 model-selection proof.']
        return '\n'.join(lines) + '\n'
