from __future__ import annotations
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class CodingTask:
    key: str
    title: str
    difficulty: str
    suite: str
    function_name: str
    signature: str
    description: str
    cases: tuple[dict[str, Any], ...]

    def public(self) -> dict[str, Any]:
        row = asdict(self)
        row.pop('cases', None)
        return row


TASKS = (
    CodingTask(
        'normalize_username', 'Normalize username', 'easy', 'core', 'normalize_username',
        'normalize_username(value: str) -> str',
        'Trim whitespace, lowercase, replace each run of non-alphanumeric characters with one underscore, then strip leading/trailing underscores.',
        (
            {'args': ['  John.Doe  '], 'expected': 'john_doe'},
            {'args': ['AI---Research'], 'expected': 'ai_research'},
            {'args': ['___Hello World___'], 'expected': 'hello_world'},
            {'args': ['abc123'], 'expected': 'abc123'},
        ),
    ),
    CodingTask(
        'moving_average', 'Moving average', 'easy', 'core', 'moving_average',
        'moving_average(values: list[float], window: int) -> list[float]',
        'Return simple moving averages for each complete window. Return [] when window <= 0, too large, or values is empty.',
        (
            {'args': [[1, 2, 3, 4], 2], 'expected': [1.5, 2.5, 3.5]},
            {'args': [[5, 5, 5], 3], 'expected': [5.0]},
            {'args': [[1, 2], 3], 'expected': []},
            {'args': [[], 2], 'expected': []},
        ),
    ),
    CodingTask(
        'top_k_frequent', 'Top-K frequent', 'medium', 'contract', 'top_k_frequent',
        'top_k_frequent(items: list[str], k: int) -> list[str]',
        'Return up to k values by frequency descending, then lexicographically ascending for ties. k <= 0 returns []. Do not import modules.',
        (
            {'args': [['b', 'a', 'b', 'c', 'a', 'b'], 2], 'expected': ['b', 'a']},
            {'args': [['x', 'y', 'y', 'x'], 2], 'expected': ['x', 'y']},
            {'args': [['a'], 0], 'expected': []},
            {'args': [[], 3], 'expected': []},
        ),
    ),
    CodingTask(
        'merge_intervals', 'Merge intervals', 'medium', 'contract', 'merge_intervals',
        'merge_intervals(intervals: list[list[int]]) -> list[list[int]]',
        'Merge overlapping or touching integer intervals. Input may be unsorted. Do not mutate input.',
        (
            {'args': [[[1, 3], [2, 6], [8, 10], [10, 12]]], 'expected': [[1, 6], [8, 12]], 'check_unchanged_args': [0]},
            {'args': [[[5, 7], [1, 2]]], 'expected': [[1, 2], [5, 7]], 'check_unchanged_args': [0]},
            {'args': [[[1, 1], [2, 2]]], 'expected': [[1, 2]], 'check_unchanged_args': [0]},
            {'args': [[]], 'expected': [], 'check_unchanged_args': [0]},
        ),
    ),
    CodingTask(
        'dedupe_records', 'Deduplicate records', 'medium', 'contract', 'dedupe_records',
        'dedupe_records(records: list[dict]) -> list[dict]',
        'Records have id and updated_at integer fields. Keep greatest updated_at for every id and return by id ascending. Do not mutate input.',
        (
            {
                'args': [[
                    {'id': 2, 'updated_at': 1, 'v': 'a'},
                    {'id': 1, 'updated_at': 4, 'v': 'x'},
                    {'id': 2, 'updated_at': 3, 'v': 'b'},
                ]],
                'expected': [
                    {'id': 1, 'updated_at': 4, 'v': 'x'},
                    {'id': 2, 'updated_at': 3, 'v': 'b'},
                ],
                'check_unchanged_args': [0],
            },
            {'args': [[]], 'expected': [], 'check_unchanged_args': [0]},
        ),
    ),
    CodingTask(
        'balanced_chunks', 'Balanced chunks', 'medium', 'hard', 'balanced_chunks',
        'balanced_chunks(items: list, parts: int) -> list[list]',
        'Split into exactly min(parts,len(items)) non-empty chunks; sizes differ by at most one; preserve order. Return [] for invalid input.',
        (
            {'args': [[1, 2, 3, 4, 5], 2], 'expected': [[1, 2, 3], [4, 5]]},
            {'args': [[1, 2, 3], 5], 'expected': [[1], [2], [3]]},
            {'args': [[], 3], 'expected': []},
            {'args': [[1, 2], 0], 'expected': []},
        ),
    ),
    CodingTask(
        'rolling_conversion', 'Rolling conversion rate', 'hard', 'hard', 'rolling_conversion_rate',
        'rolling_conversion_rate(events: list[int], window: int) -> list[float]',
        'events contains 0/1. Return conversion rate for each complete window in O(n). Invalid window returns [].',
        (
            {'args': [[1, 0, 1, 1, 0], 3], 'expected': [2 / 3, 2 / 3, 2 / 3], 'float_tol': 1e-9},
            {'args': [[1, 1], 1], 'expected': [1.0, 1.0]},
            {'args': [[1], 2], 'expected': []},
            {'args': [[], 1], 'expected': []},
        ),
    ),
    CodingTask(
        'retry_schedule', 'Exponential retry schedule', 'hard', 'hard', 'retry_schedule',
        'retry_schedule(base_ms: int, attempts: int, cap_ms: int) -> list[int]',
        'Return base_ms*2**i delays capped at cap_ms. Any non-positive argument returns []. Avoid unnecessarily huge intermediates.',
        (
            {'args': [100, 5, 1000], 'expected': [100, 200, 400, 800, 1000]},
            {'args': [500, 3, 300], 'expected': [300, 300, 300]},
            {'args': [10, 0, 100], 'expected': []},
            {'args': [0, 3, 100], 'expected': []},
        ),
    ),
    CodingTask(
        'latency_buckets', 'Latency buckets', 'easy', 'core', 'latency_buckets',
        'latency_buckets(values: list[float]) -> dict[str, int]',
        'Count into fast (<100), normal (100..499), slow (>=500). Ignore negative values.',
        (
            {'args': [[20, 99, 100, 499, 500, -1]], 'expected': {'fast': 2, 'normal': 2, 'slow': 1}},
            {'args': [[]], 'expected': {'fast': 0, 'normal': 0, 'slow': 0}},
            {'args': [[100, 500]], 'expected': {'fast': 0, 'normal': 1, 'slow': 1}},
        ),
    ),
    CodingTask(
        'compact_ranges', 'Compact integer ranges', 'hard', 'hard', 'compact_ranges',
        'compact_ranges(values: list[int]) -> list[str]',
        'Deduplicate/sort integers; compact consecutive runs as start-end, singleton as n.',
        (
            {'args': [[1, 2, 3, 5, 7, 8, 8]], 'expected': ['1-3', '5', '7-8']},
            {'args': [[4]], 'expected': ['4']},
            {'args': [[]], 'expected': []},
            {'args': [[-2, -1, 0, 2]], 'expected': ['-2-0', '2']},
        ),
    ),
    CodingTask(
        'group_by_owner', 'Aggregate by owner', 'medium', 'contract', 'group_by_owner',
        'group_by_owner(rows: list[dict]) -> dict[str, dict[str, float]]',
        'Rows have owner, minutes, defects. Aggregate count, total_minutes and total_defects by owner; total_minutes is float.',
        (
            {
                'args': [[
                    {'owner': 'a', 'minutes': 10, 'defects': 1},
                    {'owner': 'b', 'minutes': 5.5, 'defects': 0},
                    {'owner': 'a', 'minutes': 2, 'defects': 0},
                ]],
                'expected': {
                    'a': {'count': 2, 'total_minutes': 12.0, 'total_defects': 1},
                    'b': {'count': 1, 'total_minutes': 5.5, 'total_defects': 0},
                },
            },
            {'args': [[]], 'expected': {}},
        ),
    ),
    CodingTask(
        'stable_partition', 'Stable partition', 'easy', 'core', 'stable_partition',
        'stable_partition(values: list[int], threshold: int) -> list[int]',
        'Return values below threshold first and values >= threshold second, preserving relative order.',
        (
            {'args': [[5, 1, 4, 2, 7, 3], 4], 'expected': [1, 2, 3, 5, 4, 7]},
            {'args': [[], 10], 'expected': []},
            {'args': [[1, 2, 3], 10], 'expected': [1, 2, 3]},
        ),
    ),
)

SUITES = {
    'core': tuple(task.key for task in TASKS if task.suite == 'core'),
    'contract': tuple(task.key for task in TASKS if task.suite == 'contract'),
    'hard': tuple(task.key for task in TASKS if task.suite == 'hard'),
}


def task_catalog() -> list[dict[str, Any]]:
    return [task.public() for task in TASKS]


def select_tasks(limit: int):
    return list(TASKS[: max(1, min(int(limit), len(TASKS)))])


def select_task_keys(keys: list[str] | tuple[str, ...]):
    wanted = list(dict.fromkeys(str(key) for key in keys))
    by_key = {task.key: task for task in TASKS}
    missing = [key for key in wanted if key not in by_key]
    if missing:
        raise ValueError('unknown_task_keys:' + ','.join(missing))
    return [by_key[key] for key in wanted]


def select_suite(name: str):
    key = str(name).strip().lower()
    if key not in SUITES:
        raise ValueError('unknown_suite:' + key)
    return select_task_keys(SUITES[key])
