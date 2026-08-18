from __future__ import annotations

import csv
import math
import random
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from .models import DevTask
from .statistics import mean, quantile

TEAMS = ["Maps", "Dispatch", "Payments", "Growth", "Platform"]
TASK_TYPES = ["feature", "bugfix", "refactor", "tests", "analytics"]
COMPLEXITIES = ["low", "medium", "high"]


def _clamp(value: float, low: float, high: float) -> float:
    return min(high, max(low, value))


def generate_synthetic_dataset(rows: int = 6000, seed: int = 20260814) -> list[DevTask]:
    rows = max(800, min(int(rows), 50000))
    rnd = random.Random(seed)
    developers = [f"dev-{i:03d}" for i in range(1, 181)]
    dev_skill = {d: rnd.gauss(0.0, 0.18) for d in developers}
    start = date(2026, 6, 15)
    result: list[DevTask] = []

    complexity_factor = {"low": 0.72, "medium": 1.0, "high": 1.62}
    task_factor = {"feature": 1.22, "bugfix": 0.90, "refactor": 1.08, "tests": 0.78, "analytics": 0.86}
    ai_effect = {"low": 0.82, "medium": 0.89, "high": 0.99}

    for i in range(rows):
        dev = developers[i % len(developers)] if i < len(developers) else rnd.choice(developers)
        team = rnd.choices(TEAMS, weights=[22, 23, 17, 18, 20])[0]
        task_type = rnd.choices(TASK_TYPES, weights=[38, 22, 14, 14, 12])[0]
        complexity = rnd.choices(COMPLEXITIES, weights=[35, 45, 20])[0]
        cohort = "ai" if rnd.random() < 0.5 else "control"
        ai_tool = "assistant-x" if cohort == "ai" else "none"
        day = start + timedelta(days=rnd.randrange(60))

        base = 132.0 * complexity_factor[complexity] * task_factor[task_type]
        skill_multiplier = math.exp(dev_skill[dev])
        pre = max(18.0, rnd.lognormvariate(math.log(base * skill_multiplier), 0.28))
        natural = max(15.0, rnd.lognormvariate(math.log(base * skill_multiplier), 0.31))

        # Mild learning curve: the tool becomes more useful after the first weeks.
        rollout = (day - start).days / 59.0
        treatment_mult = 1.0
        if cohort == "ai":
            treatment_mult = ai_effect[complexity] * (1.0 - 0.025 * rollout)
        cycle = natural * treatment_mult

        review = rnd.lognormvariate(math.log(37.0 * complexity_factor[complexity]), 0.32)
        rework = rnd.lognormvariate(math.log(19.0 * complexity_factor[complexity]), 0.45)
        defect_prob = {"low": 0.035, "medium": 0.075, "high": 0.15}[complexity]
        if cohort == "ai" and complexity == "high":
            defect_prob *= 1.10
        elif cohort == "ai":
            defect_prob *= 0.95
        defects = 1 if rnd.random() < defect_prob else 0
        if defects and rnd.random() < 0.10:
            defects += 1
        tests_failed = int(rnd.random() < ({"low": 0.05, "medium": 0.09, "high": 0.17}[complexity]))

        if cohort == "ai":
            suggestions = rnd.randint(4, 34)
            acceptance_base = {"low": 0.68, "medium": 0.56, "high": 0.39}[complexity]
            accepted = sum(1 for _ in range(suggestions) if rnd.random() < acceptance_base)
            ai_active = rnd.uniform(6.0, 28.0) * complexity_factor[complexity]
            cost = ai_active * rnd.uniform(0.006, 0.016)
            satisfaction = _clamp(rnd.gauss(4.15 if complexity != "high" else 3.72, 0.55), 1.0, 5.0)
        else:
            suggestions = accepted = 0
            ai_active = cost = 0.0
            satisfaction = _clamp(rnd.gauss(3.78, 0.58), 1.0, 5.0)

        pr_size = int(max(15, rnd.lognormvariate(math.log(145 * complexity_factor[complexity]), 0.55)))
        result.append(
            DevTask(
                task_id=f"task-{i+1:06d}", event_date=day.isoformat(), developer_id=dev, team=team,
                task_type=task_type, complexity=complexity, cohort=cohort, ai_tool=ai_tool,
                pre_cycle_minutes=round(pre, 3), cycle_minutes=round(cycle, 3), review_minutes=round(review, 3),
                rework_minutes=round(rework, 3), defects_7d=defects, tests_failed=tests_failed, pr_size_lines=pr_size,
                ai_active_minutes=round(ai_active, 3), ai_suggestions=suggestions, ai_suggestions_accepted=accepted,
                ai_cost_usd=round(cost, 4), satisfaction=round(satisfaction, 3),
            )
        )
    return result


def dataset_summary(rows: list[DevTask]) -> dict[str, object]:
    cycle = [r.cycle_minutes for r in rows]
    dates = [r.event_date for r in rows]
    cohorts = Counter(r.cohort for r in rows)
    return {
        "rows": len(rows),
        "developers": len({r.developer_id for r in rows}),
        "teams": len({r.team for r in rows}),
        "date_from": min(dates) if dates else None,
        "date_to": max(dates) if dates else None,
        "cohorts": dict(cohorts),
        "cycle_time": {"mean": mean(cycle), "p50": quantile(cycle, 0.5), "p95": quantile(cycle, 0.95)},
        "task_types": dict(Counter(r.task_type for r in rows)),
        "complexity": dict(Counter(r.complexity for r in rows)),
    }


def export_csv(rows: list[DevTask], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = list(rows[0].to_dict().keys())
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(row.to_dict())
