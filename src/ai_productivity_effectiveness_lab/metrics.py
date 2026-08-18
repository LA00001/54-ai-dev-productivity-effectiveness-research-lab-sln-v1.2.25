from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .models import DevTask


@dataclass(frozen=True, slots=True)
class MetricDefinition:
    key: str
    name: str
    direction: str
    unit: str
    family: str
    description: str
    guardrail: bool
    extractor: Callable[[DevTask], float]


def _quality_score(row: DevTask) -> float:
    penalty = row.defects_7d * 18.0 + row.tests_failed * 4.0 + min(20.0, row.rework_minutes / 12.0)
    return max(0.0, 100.0 - penalty)


def _acceptance(row: DevTask) -> float:
    return row.ai_suggestions_accepted / row.ai_suggestions if row.ai_suggestions else 0.0


METRICS: dict[str, MetricDefinition] = {
    "cycle_time_minutes": MetricDefinition(
        "cycle_time_minutes", "Cycle time", "lower", "min", "speed",
        "Время выполнения задачи от начала работы до готовности к review.", False, lambda r: r.cycle_minutes,
    ),
    "review_minutes": MetricDefinition(
        "review_minutes", "Review latency", "lower", "min", "speed",
        "Время code review. Показывает, не переносит ли AI нагрузку с автора на ревьюера.", True, lambda r: r.review_minutes,
    ),
    "rework_minutes": MetricDefinition(
        "rework_minutes", "Rework", "lower", "min", "quality",
        "Повторная работа после замечаний и неудачных попыток.", True, lambda r: r.rework_minutes,
    ),
    "defects_7d": MetricDefinition(
        "defects_7d", "Defects in 7d", "lower", "count/task", "quality",
        "Дефекты, обнаруженные в течение семи дней после завершения задачи.", True, lambda r: float(r.defects_7d),
    ),
    "quality_score": MetricDefinition(
        "quality_score", "Quality score", "higher", "score", "quality",
        "Синтетический quality composite: дефекты, failed tests и rework.", True, _quality_score,
    ),
    "satisfaction": MetricDefinition(
        "satisfaction", "Developer satisfaction", "higher", "1..5", "experience",
        "Самооценка полезности рабочего процесса разработчиком.", True, lambda r: r.satisfaction,
    ),
    "ai_acceptance_rate": MetricDefinition(
        "ai_acceptance_rate", "AI suggestion acceptance", "higher", "share", "adoption",
        "Доля принятых AI-подсказок. Диагностическая метрика только для treatment.", False, _acceptance,
    ),
    "ai_cost_usd": MetricDefinition(
        "ai_cost_usd", "AI cost", "lower", "USD/task", "economics",
        "Синтетическая стоимость AI на одну задачу.", True, lambda r: r.ai_cost_usd,
    ),
}


def catalog() -> list[dict[str, object]]:
    return [
        {
            "key": m.key,
            "name": m.name,
            "direction": m.direction,
            "unit": m.unit,
            "family": m.family,
            "description": m.description,
            "guardrail": m.guardrail,
        }
        for m in METRICS.values()
    ]
