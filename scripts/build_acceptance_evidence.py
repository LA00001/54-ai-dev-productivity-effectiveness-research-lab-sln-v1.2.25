from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / 'src'))

from ai_productivity_effectiveness_lab.coding_benchmark import evaluate
from ai_productivity_effectiveness_lab.coding_tasks import TASKS
from ai_productivity_effectiveness_lab.data import export_csv, generate_synthetic_dataset
from ai_productivity_effectiveness_lab.repository import Repository
from ai_productivity_effectiveness_lab.statistics import (
    bootstrap_difference_ci,
    cuped_adjust,
    permutation_test,
    power_mde,
    srm_test,
    variance,
)

BUILD_AT = '2026-08-14T23:26:27+03:00'


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def level2() -> Path:
    out = ROOT / 'evidence/level_02_data_observability/observability_acceptance_2026-08-14.json'
    old_home = os.environ.get('AI_TOOL_EFFECTIVENESS_HOME')
    with tempfile.TemporaryDirectory() as td:
        os.environ['AI_TOOL_EFFECTIVENESS_HOME'] = td
        repo = Repository(ROOT)
        rows = generate_synthetic_dataset(800, 20260814)
        csv_path = repo.data_dir / 'acceptance.csv'
        export_csv(rows, csv_path)
        event = {
            'experiment_id': 'acceptance-exp-001',
            'created_at': datetime.now(timezone.utc).isoformat(),
            'data_source': 'SYNTHETIC_GROUND_TRUTH',
            'metric': 'cycle_time_minutes',
        }
        repo.append_experiment(event)
        repo.write_log('acceptance_trace', experiment_id=event['experiment_id'], rows=len(rows))
        history = repo.history(10)
        log_text = repo.log_path.read_text(encoding='utf-8')
        checks = {
            'csv_export_exists': csv_path.exists() and csv_path.stat().st_size > 0,
            'history_persisted': bool(history and history[0].get('experiment_id') == 'acceptance-exp-001'),
            'log_persisted': 'acceptance_trace' in log_text,
            'row_identity_present': rows[0].task_id.startswith('task-'),
            'timestamps_present': 'created_at' in history[0] if history else False,
        }
        payload = {
            'evidence_id': 'L02-OBS-20260814-001',
            'level': 2,
            'title': 'Data & Observability persistence acceptance',
            'generated_at': BUILD_AT,
            'evidence_mode': 'AUTOMATED_LOCAL_VALIDATION',
            'checks': checks,
            'summary': {'passed': sum(checks.values()), 'total': len(checks), 'status': 'PASS' if all(checks.values()) else 'FAIL'},
            'note': 'Build-time validation of local telemetry persistence and traceability contract. It does not substitute for production retention/SLO validation.',
        }
        write_json(out, payload)
    if old_home is None:
        os.environ.pop('AI_TOOL_EFFECTIVENESS_HOME', None)
    else:
        os.environ['AI_TOOL_EFFECTIVENESS_HOME'] = old_home
    return out


def level3() -> Path:
    out = ROOT / 'evidence/level_03_statistics/statistics_ground_truth_acceptance_2026-08-14.json'
    control = [100.0 + (i % 7) for i in range(100)]
    treatment = [80.0 + (i % 7) for i in range(100)]
    ci = bootstrap_difference_ci(control, treatment, 1200, seed=1)
    p = permutation_test(control, treatment, 1200, seed=2)
    x = [float(i) for i in range(1, 101)]
    y = [2.5 * i + (i % 5) for i in x]
    adjusted, theta, reduction = cuped_adjust(y, x)
    balanced = srm_test(500, 500)
    skewed = srm_test(800, 200)
    mde_small = power_mde(20, 100)['mde_absolute']
    mde_large = power_mde(20, 1000)['mde_absolute']
    checks = {
        'known_negative_effect_ci_excludes_zero': ci['high'] < 0,
        'known_negative_effect_permutation_significant': p < 0.01,
        'cuped_reduces_variance': reduction > 90 and variance(adjusted) < variance(y),
        'balanced_allocation_no_srm_alert': balanced['alert'] is False,
        'skewed_allocation_srm_alert': skewed['alert'] is True,
        'mde_improves_with_sample_size': mde_large < mde_small,
    }
    payload = {
        'evidence_id': 'L03-STAT-20260814-001',
        'level': 3,
        'title': 'Experiment & Statistics known-ground-truth acceptance',
        'generated_at': BUILD_AT,
        'evidence_mode': 'SYNTHETIC_GROUND_TRUTH',
        'known_effect_case': {'control_mean_approx': 103, 'treatment_mean_approx': 83, 'bootstrap_ci': ci, 'permutation_p_value': p},
        'cuped_case': {'theta': theta, 'variance_reduction_pct': reduction},
        'srm_case': {'balanced': balanced, 'skewed': skewed},
        'power_case': {'n100_mde': mde_small, 'n1000_mde': mde_large},
        'checks': checks,
        'summary': {'passed': sum(checks.values()), 'total': len(checks), 'status': 'PASS' if all(checks.values()) else 'FAIL'},
        'claim_boundary': 'Validates the mathematics against known synthetic ground truth; it is not evidence that real developers become faster.',
    }
    write_json(out, payload)
    return out


def level4() -> Path:
    out = ROOT / 'evidence/level_04_evaluator/evaluator_regression_acceptance_2026-08-14.json'
    by_key = {t.key: t for t in TASKS}
    lambda_code = (
        'def top_k_frequent(items, k):\n'
        '    if k <= 0: return []\n'
        '    counts = {}\n'
        '    for item in items: counts[item] = counts.get(item, 0) + 1\n'
        '    return sorted(counts, key=lambda x: (-counts[x], x))[:k]\n'
    )
    lambda_result = evaluate(ROOT, by_key['top_k_frequent'], lambda_code)
    import_result = evaluate(ROOT, TASKS[0], 'import os\ndef normalize_username(value): return value')
    syntax_result = evaluate(ROOT, TASKS[0], 'def normalize_username(value)\n return value')
    test_fail = evaluate(ROOT, by_key['moving_average'], 'def moving_average(values, window):\n    return []')
    checks = {
        'safe_lambda_passes': lambda_result['status'] == 'PASS' and lambda_result['safe'],
        'dangerous_import_blocks': import_result['status'] == 'SAFETY_BLOCK' and not import_result['safe'],
        'syntax_error_classified_parse_fail': syntax_result['status'] == 'PARSE_FAIL',
        'incorrect_solution_classified_test_fail': test_fail['status'] == 'TEST_FAIL',
        'hidden_failure_does_not_expose_expected': all('expected' not in c and 'actual' not in c for c in test_fail.get('cases', [])),
    }
    payload = {
        'evidence_id': 'L04-EVAL-20260814-001',
        'level': 4,
        'title': 'Evaluator regression & measurement-bias acceptance',
        'generated_at': BUILD_AT,
        'evidence_mode': 'REAL_CODE_EXECUTION_AUTOMATED',
        'cases': {
            'safe_lambda': {'status': lambda_result['status'], 'passed': lambda_result['passed'], 'total': lambda_result['total']},
            'dangerous_import': {'status': import_result['status'], 'errors': import_result['errors']},
            'syntax_error': {'status': syntax_result['status']},
            'wrong_solution': {'status': test_fail['status'], 'failed_case_indexes': test_fail['failed_case_indexes']},
        },
        'checks': checks,
        'summary': {'passed': sum(checks.values()), 'total': len(checks), 'status': 'PASS' if all(checks.values()) else 'FAIL'},
    }
    write_json(out, payload)
    return out


def static_receipts() -> list[Path]:
    p1 = ROOT / 'evidence/level_01_runtime_control/runtime_target_pc_receipt_2026-08-14.json'
    write_json(p1, {
        'evidence_id': 'L01-RUNTIME-20260814-001',
        'level': 1,
        'title': 'Target-PC Ollama runtime receipt',
        'observed_at': '2026-08-14T22:46:31+03:00',
        'evidence_mode': 'REAL_TARGET_PC_SCREENSHOT',
        'provider': 'Ollama',
        'provider_status': 'READY',
        'model': 'qwen2.5:1.5b',
        'runtime_owner': 'managed_by_ollama',
        'screenshot': 'target_pc_ollama_ready_2026-08-14.png',
        'claim_boundary': 'Proves that the primary Ollama provider and model were available on the target PC. It does not yet prove every optional provider/action in Runtime Control.',
    })
    p5 = ROOT / 'evidence/level_05_real_ai_benchmark/real_qwen_benchmark_receipt_2026-08-14.json'
    write_json(p5, {
        'evidence_id': 'L05-AI-20260814-001',
        'level': 5,
        'title': 'Real Qwen2.5 1.5B coding benchmark target-PC receipt',
        'observed_at': '2026-08-14T22:55:42+03:00',
        'evidence_mode': 'REAL_TARGET_PC_SCREENSHOT',
        'provider': 'Ollama',
        'model': 'qwen2.5:1.5b',
        'tasks': 12,
        'profiles': {
            'plain': {'pass_at_1_pct': 25.0, 'unit_tests_passed_pct': 39.58, 'mean_generation_latency_ms': 9417},
            'engineering': {'pass_at_1_pct': 25.0, 'unit_tests_passed_pct': 50.0, 'mean_generation_latency_ms': 11150},
        },
        'paired_ab': {'test_pass_effect_pp': 10.42, 'permutation_p_value': 0.5869, 'bootstrap_ci_pp': [-21.5, 41.0], 'wins': 5, 'ties': 4, 'losses': 3},
        'screenshot': 'qwen2.5-1.5b_real_benchmark_2026-08-14.png',
        'claim_boundary': 'Real model/code/test/latency evidence for this coding suite. It does not prove human productivity uplift.',
    })
    return [p1, p5]


def build_index(paths: list[Path]) -> None:
    artifacts = []
    for path in sorted(paths):
        rel = path.relative_to(ROOT / 'evidence').as_posix()
        data = json.loads(path.read_text(encoding='utf-8')) if path.suffix == '.json' else {}
        artifacts.append({
            'evidence_id': data.get('evidence_id') or path.stem,
            'level': int(data.get('level') or int(rel.split('/')[0].split('_')[1])),
            'title': data.get('title') or path.name,
            'path': rel,
            'kind': path.suffix.lstrip('.').upper(),
            'timestamp': data.get('observed_at') or data.get('generated_at') or BUILD_AT,
            'evidence_mode': data.get('evidence_mode', 'ATTACHMENT'),
            'sha256': sha256(path),
            'bytes': path.stat().st_size,
        })
    # Add screenshots as independent linked artifacts.
    for path in sorted((ROOT / 'evidence').rglob('*.png')):
        rel = path.relative_to(ROOT / 'evidence').as_posix()
        lvl = int(rel.split('/')[0].split('_')[1])
        artifacts.append({
            'evidence_id': path.stem,
            'level': lvl,
            'title': path.name,
            'path': rel,
            'kind': 'PNG',
            'timestamp': '2026-08-14T22:55:42+03:00' if lvl == 5 else '2026-08-14T22:46:31+03:00',
            'evidence_mode': 'REAL_TARGET_PC_SCREENSHOT',
            'sha256': sha256(path),
            'bytes': path.stat().st_size,
        })
    write_json(ROOT / 'evidence/index.json', {
        'schema_version': 1,
        'policy': 'append-only; every closed level must reference at least one in-project artifact whose SHA-256 verifies',
        'generated_at': BUILD_AT,
        'artifacts': sorted(artifacts, key=lambda x: (x['level'], x['timestamp'], x['path'])),
    })


def main() -> None:
    generated = static_receipts() + [level2(), level3(), level4()]
    build_index(generated)
    print('acceptance evidence generated')

if __name__ == '__main__':
    main()
