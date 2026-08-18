from __future__ import annotations

import ast
import copy
import json
import math
import sys

# Best-effort local evaluator; not a hardened security boundary.
DENIED_NAMES = {
    'eval', 'exec', 'compile', 'open', 'input', '__import__', 'globals', 'locals',
    'vars', 'breakpoint', 'help', 'getattr', 'setattr', 'delattr', 'dir', 'type',
    'object', 'super', 'memoryview',
}

SAFE_BUILTINS = {
    'abs': abs, 'all': all, 'any': any, 'bool': bool, 'dict': dict,
    'enumerate': enumerate, 'filter': filter, 'float': float, 'int': int,
    'isinstance': isinstance, 'iter': iter, 'len': len, 'list': list,
    'map': map, 'max': max, 'min': min, 'next': next, 'pow': pow,
    'range': range, 'reversed': reversed, 'round': round, 'set': set,
    'sorted': sorted, 'str': str, 'sum': sum, 'tuple': tuple, 'zip': zip,
    'Exception': Exception, 'ValueError': ValueError, 'TypeError': TypeError,
    'KeyError': KeyError, 'IndexError': IndexError, 'ZeroDivisionError': ZeroDivisionError,
}

# Lambda is intentionally allowed: using it as a sort key is normal Python.
DENIED_AST = (
    ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.ClassDef, ast.With,
    ast.AsyncWith, ast.AsyncFunctionDef, ast.Await, ast.Yield, ast.YieldFrom,
)


def validate_ast(tree: ast.AST) -> list[str]:
    errors: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, DENIED_AST):
            errors.append('forbidden_ast:' + type(node).__name__)
        if isinstance(node, ast.Name) and (node.id in DENIED_NAMES or node.id.startswith('__')):
            errors.append('forbidden_name:' + node.id)
        if isinstance(node, ast.Attribute) and node.attr.startswith('_'):
            errors.append('forbidden_attribute:' + node.attr)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in DENIED_NAMES:
            errors.append('forbidden_call:' + node.func.id)
    return sorted(set(errors))


def equivalent(actual, expected, tolerance: float = 1e-9) -> bool:
    if isinstance(expected, float) and isinstance(actual, (int, float)):
        return math.isclose(float(actual), expected, rel_tol=tolerance, abs_tol=tolerance)
    if isinstance(expected, list) and isinstance(actual, list) and len(actual) == len(expected):
        return all(equivalent(a, e, tolerance) for a, e in zip(actual, expected))
    if isinstance(expected, dict) and isinstance(actual, dict) and actual.keys() == expected.keys():
        return all(equivalent(actual[key], expected[key], tolerance) for key in expected)
    return actual == expected


def emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def main() -> None:
    payload = json.loads(sys.stdin.read() or '{}')
    code = str(payload.get('code', ''))
    function_name = str(payload.get('function_name', ''))
    cases = payload.get('cases', [])

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        emit({
            'status': 'PARSE_FAIL', 'safe': False, 'errors': [f'syntax:{exc.msg}'],
            'passed': 0, 'total': len(cases), 'cases': [], 'failed_case_indexes': [],
        })
        return

    safety_errors = validate_ast(tree)
    if safety_errors:
        emit({
            'status': 'SAFETY_BLOCK', 'safe': False, 'errors': safety_errors,
            'passed': 0, 'total': len(cases), 'cases': [], 'failed_case_indexes': [],
        })
        return

    namespace = {'__builtins__': SAFE_BUILTINS}
    try:
        exec(compile(tree, '<ai-generated>', 'exec'), namespace, namespace)
        function = namespace.get(function_name)
        if not callable(function):
            emit({
                'status': 'MODEL_FAIL', 'safe': True,
                'errors': ['function_not_found:' + function_name],
                'passed': 0, 'total': len(cases), 'cases': [], 'failed_case_indexes': [],
            })
            return
    except Exception as exc:
        emit({
            'status': 'MODEL_FAIL', 'safe': True,
            'errors': [f'load:{type(exc).__name__}: {exc}'],
            'passed': 0, 'total': len(cases), 'cases': [], 'failed_case_indexes': [],
        })
        return

    passed = 0
    details: list[dict] = []
    failed_indexes: list[int] = []
    for index, case in enumerate(cases, start=1):
        args = copy.deepcopy(case.get('args', []))
        kwargs = copy.deepcopy(case.get('kwargs', {}))
        before_args = copy.deepcopy(args)
        before_kwargs = copy.deepcopy(kwargs)
        try:
            actual = function(*args, **kwargs)
            ok = equivalent(actual, case.get('expected'), float(case.get('float_tol', 1e-9)))
            mutation_indexes = []
            for arg_index in case.get('check_unchanged_args', []) or []:
                try:
                    if args[int(arg_index)] != before_args[int(arg_index)]:
                        mutation_indexes.append(int(arg_index))
                except Exception:
                    mutation_indexes.append(int(arg_index))
            kwargs_mutated = bool(case.get('check_unchanged_kwargs')) and kwargs != before_kwargs
            if mutation_indexes or kwargs_mutated:
                ok = False
                failed_indexes.append(index)
                details.append({
                    'case_index': index, 'ok': False, 'failure_type': 'INPUT_MUTATION',
                    'error': 'Function mutated an input that the task contract requires to remain unchanged.',
                    'mutated_arg_indexes': mutation_indexes,
                    'kwargs_mutated': kwargs_mutated,
                })
                continue
            passed += int(ok)
            if ok:
                details.append({'case_index': index, 'ok': True, 'failure_type': None, 'error': None})
            else:
                failed_indexes.append(index)
                details.append({
                    'case_index': index, 'ok': False, 'failure_type': 'ASSERTION_MISMATCH',
                    'error': 'Returned value did not satisfy the hidden assertion.',
                })
        except Exception as exc:
            failed_indexes.append(index)
            details.append({
                'case_index': index, 'ok': False, 'failure_type': type(exc).__name__,
                'error': f'{type(exc).__name__}: {exc}',
            })

    status = 'PASS' if passed == len(cases) else 'TEST_FAIL'
    emit({
        'status': status, 'safe': True, 'errors': [], 'passed': passed, 'total': len(cases),
        'cases': details, 'failed_case_indexes': failed_indexes,
    })


if __name__ == '__main__':
    main()
