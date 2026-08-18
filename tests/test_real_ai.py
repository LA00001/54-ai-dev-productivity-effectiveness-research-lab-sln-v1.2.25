from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch

from ai_productivity_effectiveness_lab.ai_providers import GenerationResult
import ai_productivity_effectiveness_lab.ai_providers as providers
from ai_productivity_effectiveness_lab.coding_benchmark import evaluate, extract, extract_target_function, run_benchmark
from ai_productivity_effectiveness_lab.coding_tasks import TASKS, task_catalog
from ai_productivity_effectiveness_lab.human_import import parse_human_experiment_csv

ROOT = Path(__file__).resolve().parents[1]


class RealAITests(unittest.TestCase):
    def test_task_catalog_has_real_hidden_cases(self):
        self.assertGreaterEqual(len(task_catalog()), 12)
        self.assertTrue(all(task.cases for task in TASKS))
        self.assertEqual({task.suite for task in TASKS}, {'core', 'contract', 'hard'})

    def test_extract_code_fence(self):
        self.assertTrue(extract('text\n```python\ndef f():\n return 1\n```').startswith('def f'))

    def test_safe_generated_code_is_really_executed(self):
        task = next(task for task in TASKS if task.key == 'moving_average')
        code = (
            'def moving_average(values, window):\n'
            '    if window <= 0 or window > len(values): return []\n'
            '    return [sum(values[i:i+window])/window for i in range(len(values)-window+1)]\n'
        )
        result = evaluate(ROOT, task, code)
        self.assertTrue(result['safe'])
        self.assertEqual(result['status'], 'PASS')
        self.assertEqual(result['passed'], result['total'])

    def test_lambda_sort_key_is_allowed_and_evaluated(self):
        task = next(task for task in TASKS if task.key == 'top_k_frequent')
        code = (
            'def top_k_frequent(items, k):\n'
            '    if k <= 0: return []\n'
            '    counts = {}\n'
            '    for item in items: counts[item] = counts.get(item, 0) + 1\n'
            '    return sorted(counts, key=lambda x: (-counts[x], x))[:k]\n'
        )
        result = evaluate(ROOT, task, code)
        self.assertTrue(result['safe'])
        self.assertNotIn('SAFETY_BLOCK', result['status'])
        self.assertEqual(result['status'], 'PASS')

    def test_dangerous_import_inside_is_safety_blocked_by_worker(self):
        task = TASKS[0]
        result = evaluate(ROOT, task, 'def normalize_username(value):\n    import os\n    return value')
        self.assertFalse(result['safe'])
        self.assertEqual(result['status'], 'SAFETY_BLOCK')
        self.assertTrue(any('Import' in error for error in result['errors']))

    def test_import_output_is_contract_violation_not_nameerror_test_fail(self):
        fake = [GenerationResult(
            'from collections import Counter\n\ndef top_k_frequent(items, k):\n    return [x for x,_ in Counter(items).most_common(k)]',
            10, 'ollama', 'stub'
        )]
        with patch('ai_productivity_effectiveness_lab.coding_benchmark.generate_many', return_value=fake):
            result = run_benchmark(ROOT, {
                'provider': 'ollama', 'model': 'stub', 'task_keys': ['top_k_frequent'],
                'ab': False, 'profile': 'engineering',
            })
        row = result['rows'][0]
        self.assertEqual(row['result_type'], 'CONTRACT_VIOLATION')
        self.assertTrue(any(v.startswith('imports_not_allowed') for v in row['contract_violations']))

    def test_top_level_assert_is_never_executed(self):
        text = (
            'def moving_average(values, window):\n'
            '    if window<=0 or window>len(values): return []\n'
            '    return [sum(values[i:i+window])/window for i in range(len(values)-window+1)]\n'
            'assert False, "model demo must not execute"\n'
        )
        extracted = extract_target_function(text, 'moving_average')
        self.assertIn('extra_top_level_execution:Assert', extracted['violations'])
        result = evaluate(ROOT, next(t for t in TASKS if t.key == 'moving_average'), extracted['code'])
        self.assertEqual(result['status'], 'PASS')

    def test_non_mutation_contract_is_hidden_tested(self):
        task = next(t for t in TASKS if t.key == 'merge_intervals')
        code = (
            'def merge_intervals(intervals):\n'
            '    intervals.sort()\n'
            '    out=[]\n'
            '    for cur in intervals:\n'
            '        if not out or out[-1][1] < cur[0]-1: out.append(cur[:])\n'
            '        else: out[-1][1]=max(out[-1][1],cur[1])\n'
            '    return out\n'
        )
        result = evaluate(ROOT, task, code)
        self.assertEqual(result['status'], 'TEST_FAIL')
        self.assertTrue(any(c.get('failure_type') == 'INPUT_MUTATION' for c in result['cases']))

    def test_syntax_error_is_parse_fail(self):
        task = TASKS[0]
        result = evaluate(ROOT, task, 'def normalize_username(value)\n return value')
        self.assertEqual(result['status'], 'PARSE_FAIL')

    def test_hidden_test_failure_is_reported_without_expected_value(self):
        task = next(task for task in TASKS if task.key == 'moving_average')
        result = evaluate(ROOT, task, 'def moving_average(values, window):\n    return []')
        self.assertEqual(result['status'], 'TEST_FAIL')
        self.assertTrue(result['failed_case_indexes'])
        failed = [case for case in result['cases'] if not case['ok']]
        self.assertTrue(failed)
        self.assertNotIn('expected', failed[0])
        self.assertNotIn('actual', failed[0])
        self.assertIn('failure_type', failed[0])

    def test_human_csv_import(self):
        lines = ['task_id,cohort,cycle_minutes,pre_cycle_minutes']
        for i in range(12):
            lines.append(f't{i},{"control" if i < 6 else "ai"},{100-i},{110-i}')
        rows, info = parse_human_experiment_csv('\n'.join(lines))
        self.assertEqual(len(rows), 12)
        self.assertEqual(info['source'], 'REAL_HUMAN_IMPORT')



    def test_hot_server_status_keeps_ready_when_model_unloaded(self):
        health={
            'service':'READY','version':'1.0.2',
            'runtime':{'status':'VERIFIED','python':'C:/rt/python.exe','probe':{'directml':True}},
            'worker':{'state':'STOPPED','pid':None,'model':None},
            'model':{'state':'UNLOADED','id':None,'default':'HuggingFaceTB/SmolLM2-135M-Instruct','cached':True},
        }
        with patch.object(providers,'_request',return_value=health):
            row=providers._transformers_server_row('HuggingFaceTB/SmolLM2-135M-Instruct')
        self.assertTrue(row['available'])
        self.assertTrue(row['runtime_ready'])
        self.assertEqual(row['model_state'],'UNLOADED')
        self.assertEqual(row['runtime']['server_state'],'READY')

    def test_old_hot_server_version_is_not_accepted_for_release_runs(self):
        health={
            'service':'READY','version':'1.0.0',
            'runtime':{'status':'VERIFIED','python':'C:/rt/python.exe','probe':{'directml':True}},
            'worker':{'state':'STOPPED','pid':None,'model':None},
            'model':{'state':'UNLOADED','id':None,'default':'HuggingFaceTB/SmolLM2-135M-Instruct','cached':True},
        }
        with patch.object(providers,'_request',return_value=health):
            row=providers._transformers_server_row('HuggingFaceTB/SmolLM2-135M-Instruct')
        self.assertFalse(row['available'])
        self.assertFalse(row['compatible'])
        self.assertEqual(row['required_server_version'],'1.0.2')
        self.assertIn('устарел', row['runtime']['note'])

    def test_transformers_http500_becomes_harness_error_with_correlation(self):
        err = providers.ProviderHTTPError('http://127.0.0.1:8152/api/generate', 500, 'worker crashed', '{"detail":"worker crashed"}', 'corr-500')
        with patch.object(providers, '_request', side_effect=err):
            rows = providers.generate_many(ROOT, 'transformers', 'm', ['one','two'], correlation_id='corr-500')
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r.error_kind == 'HARNESS_ERROR' for r in rows))
        self.assertTrue(all(r.correlation_id == 'corr-500' for r in rows))
        self.assertEqual(rows[0].runtime['http_status'], 500)
        self.assertIn('worker crashed', rows[0].runtime['http_body_preview'])


    def test_transformers_empty_hot_server_batch_is_harness_error_not_model_degraded(self):
        response={'error':None,'results':[],'runtime':{'worker':{'state':'LOADED'}}}
        with patch.object(providers,'_request',return_value=response):
            rows=providers.generate_many(ROOT,'transformers','m',['one','two'],correlation_id='corr-empty')
        self.assertEqual(len(rows),2)
        self.assertTrue(all(r.error_kind=='HARNESS_ERROR' for r in rows))
        self.assertTrue(all('expected=2 actual=0' in (r.error or '') for r in rows))

    def test_transformers_generation_uses_hot_server_api(self):
        response={'error':None,'results':[{'text':'def add(a,b): return a+b','latency_ms':12.0,'provider':'transformers','model':'m','error':None,'prompt_tokens':5,'completion_tokens':8,'runtime':{'engine':'Local Transformers Hot Server'}}]}
        with patch.object(providers,'_request',return_value=response) as req:
            rows=providers.generate_many(ROOT,'transformers','m',['write code'],max_new_tokens=64)
        self.assertEqual(rows[0].provider,'transformers')
        self.assertIn('/api/generate',req.call_args.args[0])

class BenchmarkPipelineTests(unittest.TestCase):
    def test_full_benchmark_pipeline_with_stubbed_model_transport(self):
        outputs = [
            'from collections import Counter\ndef normalize_username(value):\n return value',
            'def moving_average(values, window):\n'
            '    if window<=0 or window>len(values): return []\n'
            '    return [sum(values[i:i+window])/window for i in range(len(values)-window+1)]',
        ]
        fake = [
            GenerationResult(outputs[0], 12, 'transformers', 'stub', runtime={'engine': 'stub', 'backend': 'cpu'}),
            GenerationResult(outputs[1], 18, 'transformers', 'stub', runtime={'engine': 'stub', 'backend': 'cpu'}),
        ]
        with patch('ai_productivity_effectiveness_lab.coding_benchmark.generate_many', return_value=fake):
            result = run_benchmark(ROOT, {
                'provider': 'transformers', 'model': 'stub', 'backend': 'cpu',
                'tasks': 2, 'ab': False, 'profile': 'engineering',
            })
        self.assertEqual(result['data_source'], 'REAL_LOCAL_LLM_BENCHMARK')
        self.assertEqual(len(result['rows']), 2)
        self.assertEqual(result['rows'][0]['result_type'], 'CONTRACT_VIOLATION')
        self.assertEqual(result['rows'][1]['result_type'], 'PASS')
        self.assertTrue(result['rows'][1]['generated_code'])

    def test_ollama_does_not_report_transformers_directml_backend(self):
        fake = [GenerationResult(
            'def normalize_username(value):\n    return value.strip().lower()',
            10, 'ollama', 'stub', runtime={'engine': 'Ollama', 'backend': 'managed_by_ollama'},
        )]
        with patch('ai_productivity_effectiveness_lab.coding_benchmark.generate_many', return_value=fake):
            result = run_benchmark(ROOT, {
                'provider': 'ollama', 'model': 'stub', 'backend': 'directml',
                'tasks': 1, 'ab': False, 'profile': 'engineering',
            })
        self.assertEqual(result['backend'], 'managed_by_ollama')
        self.assertIsNone(result['requested_transformers_backend'])

    def test_ab_uses_paired_task_comparison(self):
        fake = [
            GenerationResult('def normalize_username(value):\n    return value', 10, 'ollama', 'stub'),
            GenerationResult(
                'def moving_average(values, window):\n'
                '    if window<=0 or window>len(values): return []\n'
                '    return [sum(values[i:i+window])/window for i in range(len(values)-window+1)]',
                10, 'ollama', 'stub'),
            GenerationResult(
                "def normalize_username(value):\n"
                "    out = ''\n"
                "    pending = False\n"
                "    for ch in value.strip().lower():\n"
                "        if ch.isalnum():\n"
                "            if pending and out: out += '_'\n"
                "            out += ch; pending = False\n"
                "        else: pending = True\n"
                "    return out.strip('_')", 10, 'ollama', 'stub'),
            GenerationResult(
                'def moving_average(values, window):\n'
                '    if window<=0 or window>len(values): return []\n'
                '    return [sum(values[i:i+window])/window for i in range(len(values)-window+1)]',
                10, 'ollama', 'stub'),
        ]
        with patch('ai_productivity_effectiveness_lab.coding_benchmark.generate_many', return_value=fake):
            result = run_benchmark(ROOT, {'provider': 'ollama', 'model': 'stub', 'tasks': 2, 'ab': True})
        comparison = result['comparison']
        self.assertTrue(comparison['paired'])
        self.assertEqual(comparison['pairing_unit'], 'coding_task')
        self.assertEqual(comparison['task_pairs'], 2)
        self.assertGreaterEqual(comparison['wins'], 1)


if __name__ == '__main__':
    unittest.main()
