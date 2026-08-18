from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(slots=True)
class DevTask:
    task_id: str
    event_date: str
    developer_id: str
    team: str
    task_type: str
    complexity: str
    cohort: str
    ai_tool: str
    pre_cycle_minutes: float
    cycle_minutes: float
    review_minutes: float
    rework_minutes: float
    defects_7d: int
    tests_failed: int
    pr_size_lines: int
    ai_active_minutes: float
    ai_suggestions: int
    ai_suggestions_accepted: int
    ai_cost_usd: float
    satisfaction: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
