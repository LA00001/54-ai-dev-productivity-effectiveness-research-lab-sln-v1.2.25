from __future__ import annotations

import ast
import json
import random
import re
import statistics as py_statistics
import subprocess
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .ai_providers import GenerationResult, generate_many, runtime_snapshot
from .coding_tasks import select_task_keys, select_tasks
from .statistics import mean, quantile

PROFILES = {
    'plain': (
        'You are a coding assistant. Solve the task. Return only Python code defining the requested function. '
        'Do not import modules.\n\n'
    ),
    'engineering': (
        'You are a careful production Python coding assistant. Implement exactly the requested function. '
        'Check empty inputs, boundary cases, determinism, mutation, complexity and exact return types. '
        'Do not import modules or use files/network/processes. Return only final Python code.\n\n'
    ),
}

RESULT_TYPES = (
    'PASS', 'TEST_FAIL', 'CONTRACT_VIOLATION', 'SAFETY_BLOCK', 'PARSE_FAIL',
    'TIMEOUT', 'MODEL_FAIL', 'HARNESS_ERROR',
)


def prompt(task, profile: str) -> str:
    return (
        PROFILES[profile]
        + f'Function signature: {task.signature}\n'
        + f'Task: {task.description}\n'
        + 'Hidden unit tests will call this function. Return only code.'
    )


def _strip_fence(text: str) -> str:
    text = (text or '').strip()
    fenced = re.findall(r'```(?:python|py)?\s*(.*?)```', text, re.I | re.S)
    return (fenced[0] if fenced else text).strip()


def extract(text: str) -> str:
    """Compatibility helper: longest syntactically complete body from first function."""
    text = _strip_fence(text)
    definition = re.search(r'(?m)^\s*def\s+[A-Za-z_]\w*\s*\(', text)
    text = text[definition.start():].strip() if definition else text
    lines = text.splitlines()
    for end in range(len(lines), 0, -1):
        candidate = '\n'.join(lines[:end]).strip()
        try:
            ast.parse(candidate)
            return candidate
        except SyntaxError:
            pass
    return text


def _node_source(source: str, node: ast.AST) -> str:
    segment = ast.get_source_segment(source, node)
    if segment:
        return segment.strip()
    lines = source.splitlines()
    start = max(0, int(getattr(node, 'lineno', 1)) - 1)
    end = int(getattr(node, 'end_lineno', start + 1))
    return '\n'.join(lines[start:end]).strip()


def extract_target_function(text: str, function_name: str) -> dict[str, Any]:
    """Extract only the requested function and separately report output-contract violations.

    The model contract requires exactly one requested top-level function and no imports or
    executable demo/tests at module scope. We still isolate the target function so generated
    asserts/demo code can never execute inside the evaluator.
    """
    source = _strip_fence(text)
    if not source:
        return {'code': '', 'raw_code': '', 'parse_error': 'empty_output', 'violations': ['empty_output']}
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        # Fall back to the historical extractor solely to preserve useful parse diagnostics.
        candidate = extract(source)
        return {
            'code': candidate,
            'raw_code': source,
            'parse_error': f'{exc.msg}:line_{exc.lineno}',
            'violations': [],
            'target_found': bool(re.search(rf'(?m)^\s*def\s+{re.escape(function_name)}\s*\(', candidate)),
        }

    violations: list[str] = []
    target: ast.FunctionDef | None = None
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            violations.append('imports_not_allowed:' + type(node).__name__)
            continue
        if isinstance(node, ast.FunctionDef):
            if node.name == function_name and target is None:
                target = node
                if node.decorator_list:
                    violations.append('decorators_not_allowed')
            else:
                violations.append('extra_top_level_definition:' + node.name)
            continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            # Module docstring is inert and can be ignored.
            continue
        violations.append('extra_top_level_execution:' + type(node).__name__)

    # Imports nested in the requested function are also a strict benchmark-contract violation.
    if target is not None:
        for node in ast.walk(target):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                violations.append('imports_not_allowed:' + type(node).__name__)

    code = _node_source(source, target) if target is not None else ''
    return {
        'code': code,
        'raw_code': source,
        'parse_error': None,
        'violations': sorted(set(violations)),
        'target_found': target is not None,
    }


def _base_eval(status: str, total: int, *, safe: bool, errors: list[str] | None = None) -> dict:
    return {
        'status': status, 'safe': safe, 'errors': errors or [], 'passed': 0, 'total': total,
        'cases': [], 'failed_case_indexes': [],
    }


def evaluate(root: Path, task, code: str) -> dict:
    total = len(task.cases)
    try:
        proc = subprocess.run(
            [sys.executable, '-I', '-S', str(root / 'scripts' / 'sandbox_worker.py')],
            input=json.dumps({'code': code, 'function_name': task.function_name, 'cases': list(task.cases)}),
            capture_output=True,
            text=True,
            timeout=2.5,
        )
    except subprocess.TimeoutExpired:
        return _base_eval('TIMEOUT', total, safe=False, errors=['sandbox_timeout'])
    if proc.returncode:
        return _base_eval('HARNESS_ERROR', total, safe=False, errors=['sandbox_exit:' + str(proc.returncode)])
    try:
        result = json.loads(proc.stdout)
    except Exception:
        return _base_eval('HARNESS_ERROR', total, safe=False, errors=['sandbox_invalid_json'])
    status = str(result.get('status') or '')
    if status not in RESULT_TYPES:
        if not result.get('safe', False):
            status = 'SAFETY_BLOCK'
        elif int(result.get('passed', 0)) == int(result.get('total', total)):
            status = 'PASS'
        else:
            status = 'TEST_FAIL'
        result['status'] = status
    return result


def _failure_counts(rows: list[dict]) -> dict[str, int]:
    counts = Counter(str(row.get('result_type') or 'HARNESS_ERROR') for row in rows)
    return {kind: counts.get(kind, 0) for kind in RESULT_TYPES}


def summarize(rows: list[dict]) -> dict:
    if not rows:
        return {
            'runs': 0, 'success_rate': 0, 'test_pass_rate': 0, 'mean_latency_ms': 0,
            'median_latency_ms': 0, 'safety_pass_rate': 0, 'contract_pass_rate': 0,
            'completion_tokens': 0, 'failure_counts': _failure_counts([]),
        }
    return {
        'runs': len(rows),
        'success_rate': mean([1.0 if row['success'] else 0.0 for row in rows]),
        'test_pass_rate': mean([row['test_pass_ratio'] for row in rows]),
        'mean_latency_ms': mean([row['generation_latency_ms'] for row in rows]),
        'median_latency_ms': py_statistics.median([row['generation_latency_ms'] for row in rows]),
        'safety_pass_rate': mean([1.0 if row['safe'] else 0.0 for row in rows]),
        'contract_pass_rate': mean([1.0 if row.get('contract_valid') else 0.0 for row in rows]),
        'completion_tokens': sum(row['completion_tokens'] or 0 for row in rows),
        'failure_counts': _failure_counts(rows),
    }


def _paired_bootstrap_ci(deltas: list[float], iterations: int = 2000, seed: int = 991) -> dict[str, float]:
    if not deltas:
        return {'low': 0.0, 'high': 0.0, 'confidence': 0.95, 'iterations': 0}
    rnd = random.Random(seed)
    n = len(deltas)
    effects = []
    runs = max(500, min(iterations, 5000))
    for _ in range(runs):
        effects.append(mean([deltas[rnd.randrange(n)] for _ in range(n)]))
    return {'low': quantile(effects, 0.025), 'high': quantile(effects, 0.975), 'confidence': 0.95, 'iterations': runs}


def _paired_signflip_p(deltas: list[float], iterations: int = 4000, seed: int = 992) -> float:
    if not deltas:
        return 1.0
    observed = abs(mean(deltas))
    if observed <= 1e-15:
        return 1.0
    rnd = random.Random(seed)
    runs = max(1000, min(iterations, 10000))
    extreme = 0
    for _ in range(runs):
        candidate = mean([delta if rnd.random() < 0.5 else -delta for delta in deltas])
        if abs(candidate) >= observed - 1e-12:
            extreme += 1
    return (extreme + 1) / (runs + 1)


def _paired_comparison(rows: list[dict], a_profile: str, b_profile: str) -> dict | None:
    a = {row['task']: row for row in rows if row['profile'] == a_profile}
    b = {row['task']: row for row in rows if row['profile'] == b_profile}
    keys = [key for key in a if key in b]
    if not keys:
        return None
    deltas = [b[key]['test_pass_ratio'] - a[key]['test_pass_ratio'] for key in keys]
    pass_deltas = [(1.0 if b[key]['success'] else 0.0) - (1.0 if a[key]['success'] else 0.0) for key in keys]
    wins = sum(delta > 1e-12 for delta in deltas)
    losses = sum(delta < -1e-12 for delta in deltas)
    ties = len(deltas) - wins - losses
    effect = mean(deltas)
    return {
        'metric': 'unit_test_pass_ratio', 'a_profile': a_profile, 'b_profile': b_profile,
        'paired': True, 'pairing_unit': 'coding_task', 'task_pairs': len(keys),
        'raw': {
            'control_mean': mean([a[key]['test_pass_ratio'] for key in keys]),
            'treatment_mean': mean([b[key]['test_pass_ratio'] for key in keys]),
            'effect': effect, 'pass_at_1_delta': mean(pass_deltas),
        },
        'bootstrap_ci': _paired_bootstrap_ci(deltas),
        'permutation_p_value': _paired_signflip_p(deltas),
        'wins': wins, 'ties': ties, 'losses': losses,
        'note': (
            'Paired A/B: engineering minus plain on the same coding tasks. CI resamples task-level paired deltas; '
            'p-value uses a paired sign-flip randomization test. This is model/prompt evidence, not a causal estimate '
            'of human developer productivity.'
        ),
    }


def _reported_backend(provider: str, requested_backend: str, result: GenerationResult) -> str:
    if provider == 'transformers':
        return str((result.runtime or {}).get('backend') or requested_backend)
    if provider == 'ollama':
        return 'managed_by_ollama'
    if provider == 'lmstudio':
        return str((result.runtime or {}).get('backend') or 'managed_by_lmstudio')
    return 'unknown'


def _result_type(generation: GenerationResult, extraction: dict[str, Any], evaluation: dict) -> str:
    if generation.error:
        return generation.error_kind if generation.error_kind in RESULT_TYPES else 'MODEL_FAIL'
    if extraction.get('parse_error') and not extraction.get('target_found'):
        return 'PARSE_FAIL'
    if not extraction.get('code'):
        return 'MODEL_FAIL' if extraction.get('target_found') is False else 'PARSE_FAIL'
    status = str(evaluation.get('status') or 'HARNESS_ERROR')
    if status in {'HARNESS_ERROR', 'TIMEOUT', 'PARSE_FAIL', 'SAFETY_BLOCK'}:
        return status
    if extraction.get('violations'):
        return 'CONTRACT_VIOLATION'
    return status if status in RESULT_TYPES else 'HARNESS_ERROR'


def run_benchmark(root: Path, payload: dict, repo=None, resource_supervisor=None) -> dict:
    provider = str(payload.get('provider', 'transformers'))
    model = str(payload.get('model', 'HuggingFaceTB/SmolLM2-135M-Instruct')).strip()
    requested_backend = str(payload.get('backend', 'directml'))
    max_new_tokens = max(64, min(int(payload.get('max_new_tokens', 220)), 768))
    ab = bool(payload.get('ab', True))
    profiles = ['plain', 'engineering'] if ab else [str(payload.get('profile', 'engineering'))]
    if not model:
        raise ValueError('model is required')
    if any(profile not in PROFILES for profile in profiles):
        raise ValueError('unknown prompt profile')

    task_keys = payload.get('task_keys')
    if task_keys:
        if not isinstance(task_keys, (list, tuple)):
            raise ValueError('task_keys_must_be_array')
        tasks = select_task_keys(task_keys)
    else:
        task_count = max(1, min(int(payload.get('tasks', 12)), 12))
        tasks = select_tasks(task_count)

    benchmark_id = 'ai-' + uuid.uuid4().hex[:10]
    correlation_id = str(payload.get('correlation_id') or ('bench-' + uuid.uuid4().hex[:16]))
    configuration = {
        'benchmark_id': benchmark_id,
        'started_at': datetime.now(timezone.utc).isoformat(),
        'provider': provider,
        'model': model,
        'requested_backend': requested_backend if provider == 'transformers' else None,
        'task_count': len(tasks),
        'task_keys': [task.key for task in tasks],
        'max_new_tokens': max_new_tokens,
        'ab': ab,
        'profiles': profiles,
        'allow_download': bool(payload.get('allow_download', False)),
        'data_source': 'REAL_LOCAL_LLM_BENCHMARK',
        'matrix_run_id': payload.get('matrix_run_id'),
        'matrix_cell_id': payload.get('matrix_cell_id'),
        'suite': payload.get('suite'),
        'evaluator_contract_version': 'v1.2.4',
        'resource_scope_id': payload.get('resource_scope_id'),
        'correlation_id': correlation_id,
    }
    if repo is not None:
        repo.begin_benchmark(benchmark_id, configuration)
        repo.write_log('benchmark_configuration_frozen', **configuration)

    coordinates: list[tuple[Any, str]] = []
    prompts: list[str] = []
    for profile in profiles:
        for task in tasks:
            coordinates.append((task, profile))
            prompts.append(prompt(task, profile))

    benchmark_started_at = datetime.now(timezone.utc).isoformat()
    started = time.perf_counter()
    generation_started = time.perf_counter()
    resource_scope_id = payload.get('resource_scope_id')
    if resource_supervisor is not None and resource_scope_id:
        abort = resource_supervisor.should_abort(resource_scope_id)
        if abort:
            raise RuntimeError('resource_safety_abort:' + abort)
        resource_supervisor.stage(resource_scope_id, 'generation_started', provider=provider, model=model, prompt_count=len(prompts))
    progress_path = (repo.benchmarks_dir / benchmark_id / 'transformers-worker-progress.jsonl') if (repo is not None and provider == 'transformers') else None
    generation_timeout_s = 120.0
    if resource_supervisor is not None:
        generation_timeout_s = float(resource_supervisor.policy.get('transformers_generation_timeout_seconds', 120.0))
    def heartbeat(info):
        if repo is not None:
            repo.write_log('transformers_worker_heartbeat', benchmark_id=benchmark_id, **info)
        if resource_supervisor is not None and resource_scope_id:
            abort = resource_supervisor.should_abort(resource_scope_id)
            if abort:
                resource_supervisor.stage(resource_scope_id, 'safety_abort_pending', reason=abort, worker=info)
    base_url = str(payload.get('base_url') or '').strip() or None
    generations = generate_many(
        root, provider, model, prompts, backend=requested_backend,
        max_new_tokens=max_new_tokens, allow_download=bool(payload.get('allow_download', False)),
        progress_path=progress_path, generation_timeout_s=generation_timeout_s, heartbeat=heartbeat if provider == 'transformers' else None,
        correlation_id=correlation_id, base_url=base_url,
    )
    generation_ms = round((time.perf_counter() - generation_started) * 1000, 2)
    evaluation_started = time.perf_counter()
    if resource_supervisor is not None and resource_scope_id:
        resource_supervisor.stage(resource_scope_id, 'generation_completed', provider=provider, model=model, result_count=len(generations))
        abort = resource_supervisor.should_abort(resource_scope_id)
        if abort:
            raise RuntimeError('resource_safety_abort:' + abort)
    rows: list[dict] = []
    for index, ((task, profile), generation, prompt_text) in enumerate(zip(coordinates, generations, prompts), start=1):
        if repo is not None:
            repo.log_benchmark_inference(
                benchmark_id, index,
                {'task': task.key, 'title': task.title, 'difficulty': task.difficulty, 'suite': task.suite, 'profile': profile, 'prompt': prompt_text},
                {
                    'provider': generation.provider, 'model': generation.model,
                    'latency_ms': round(generation.latency_ms, 3),
                    'prompt_tokens': generation.prompt_tokens, 'completion_tokens': generation.completion_tokens,
                    'generation_error': generation.error, 'runtime': generation.runtime or {},
                    'raw_response': generation.text or '',
                },
            )

        extraction = extract_target_function(generation.text, task.function_name)
        code = str(extraction.get('code') or '')
        if generation.error:
            evaluation = _base_eval(generation.error_kind if generation.error_kind in RESULT_TYPES else 'MODEL_FAIL', len(task.cases), safe=False, errors=[generation.error])
        elif extraction.get('parse_error') and not extraction.get('target_found'):
            evaluation = _base_eval('PARSE_FAIL', len(task.cases), safe=False, errors=[str(extraction['parse_error'])])
        elif not code:
            evaluation = _base_eval('MODEL_FAIL', len(task.cases), safe=True, errors=['requested_function_not_found:' + task.function_name])
        else:
            evaluation = evaluate(root, task, code)

        passed = int(evaluation.get('passed', 0))
        total = max(1, int(evaluation.get('total', len(task.cases))))
        safe = bool(evaluation.get('safe', False))
        result_type = _result_type(generation, extraction, evaluation)
        failed_tests = [case for case in evaluation.get('cases', []) if not case.get('ok', False)]
        violations = [str(v) for v in extraction.get('violations', [])]
        row = {
            'task': task.key, 'title': task.title, 'difficulty': task.difficulty, 'suite': task.suite,
            'profile': profile, 'provider': generation.provider, 'model': generation.model,
            'backend': _reported_backend(provider, requested_backend, generation),
            'runtime': generation.runtime or {},
            'generation_latency_ms': round(generation.latency_ms, 3),
            'prompt_tokens': generation.prompt_tokens, 'completion_tokens': generation.completion_tokens,
            'generation_error': generation.error,
            'generation_error_kind': generation.error_kind,
            'correlation_id': generation.correlation_id or correlation_id,
            'safe': safe,
            'contract_valid': not violations and bool(extraction.get('target_found')) and not extraction.get('parse_error'),
            'contract_violations': violations,
            'contract_parse_error': extraction.get('parse_error'),
            'safety_errors': [str(item) for item in evaluation.get('errors', [])] if result_type == 'SAFETY_BLOCK' else [],
            'evaluation_errors': [str(item) for item in evaluation.get('errors', [])],
            'hidden_test_cases': list(evaluation.get('cases', [])),
            'failed_tests': failed_tests,
            'failed_case_indexes': list(evaluation.get('failed_case_indexes', [])),
            'tests_passed': passed, 'tests_total': total, 'test_pass_ratio': passed / total,
            'success': result_type == 'PASS', 'result_type': result_type,
            'code_chars': len(code), 'generated_code': code[:12000],
            'raw_extracted_code': str(extraction.get('raw_code') or '')[:12000],
            'raw_response_preview': (generation.text or '')[:1600],
        }
        rows.append(row)
        if repo is not None:
            repo.log_benchmark_trace(benchmark_id, index, row)
            repo.write_log(
                'benchmark_task_completed', benchmark_id=benchmark_id, index=index, task=task.key,
                suite=task.suite, profile=profile, result_type=result_type, contract_valid=row['contract_valid'],
                contract_violations=violations, tests_passed=passed, tests_total=total, safe=safe,
                latency_ms=round(generation.latency_ms, 3), prompt_tokens=generation.prompt_tokens,
                completion_tokens=generation.completion_tokens,
            )

    groups = {profile: summarize([row for row in rows if row['profile'] == profile]) for profile in profiles}
    comparison = _paired_comparison(rows, profiles[0], profiles[1]) if len(profiles) == 2 else None
    evaluation_ms = round((time.perf_counter() - evaluation_started) * 1000, 2)
    runtime = next((generation.runtime for generation in generations if generation.runtime), {}) or {}
    runtime = runtime_snapshot(provider, model, runtime)
    backend = _reported_backend(provider, requested_backend, generations[0]) if generations else requested_backend
    total_ms = round((time.perf_counter() - started) * 1000, 2)
    benchmark_completed_at = datetime.now(timezone.utc).isoformat()

    return {
        'benchmark_id': benchmark_id, 'created_at': datetime.now(timezone.utc).isoformat(),
        'data_source': 'REAL_LOCAL_LLM_BENCHMARK', 'real_ai': True,
        'provider': provider, 'model': model, 'backend': backend,
        'requested_transformers_backend': requested_backend if provider == 'transformers' else None,
        'runtime': runtime, 'task_count': len(tasks), 'task_keys': [task.key for task in tasks],
        'profiles': profiles, 'duration_ms': total_ms,
        'correlation_id': correlation_id,
        'timing': {
            'started_at': benchmark_started_at, 'completed_at': benchmark_completed_at,
            'generation_ms': generation_ms, 'evaluation_ms': evaluation_ms, 'total_ms': total_ms,
        },
        'groups': groups, 'comparison': comparison, 'rows': rows,
        'failure_taxonomy': {
            'PASS': 'Requested function obeyed the output contract and all hidden tests passed.',
            'TEST_FAIL': 'Requested function obeyed the output contract but one or more hidden assertions failed.',
            'CONTRACT_VIOLATION': 'Model output violated the benchmark contract (for example imports or top-level demo/assert code). The requested function is isolated before evaluation so extra code never executes.',
            'SAFETY_BLOCK': 'AST policy blocked a risky construct inside the isolated requested function before execution.',
            'PARSE_FAIL': 'Generated output could not be parsed into the requested function.',
            'TIMEOUT': 'Sandbox worker exceeded the execution timeout.',
            'MODEL_FAIL': 'Model/provider failed or did not define the requested callable.',
            'HARNESS_ERROR': 'Benchmark infrastructure failed; do not attribute this outcome to the model.',
        },
        'evaluator_contract': {
            'version': 'v1.2.4',
            'target_function_only': True,
            'top_level_execution_never_runs': True,
            'imports_are_contract_violations': True,
            'input_mutation_checks': True,
        },
        'claims': {
            'supported': 'Observed local model code-generation quality, contract compliance, evaluator failures, safety checks and latency on this benchmark run.',
            'not_supported': 'A causal claim that developers become faster; that requires real control-vs-AI human telemetry.',
        },
    }
