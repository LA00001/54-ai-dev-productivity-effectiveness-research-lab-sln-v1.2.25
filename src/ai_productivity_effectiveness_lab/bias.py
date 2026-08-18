from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from .experiment import analyze_metric, segmented_effects
from .models import DevTask


def composition_report(rows: list[DevTask], metric_key: str = "cycle_time_minutes") -> dict[str, Any]:
    pooled = analyze_metric(rows, metric_key, iterations=500, cuped=False)
    segments = segmented_effects(rows, metric_key, "complexity")
    control = [r for r in rows if r.cohort == "control"]
    treatment = [r for r in rows if r.cohort == "ai"]
    cc = Counter(r.complexity for r in control)
    tc = Counter(r.complexity for r in treatment)
    keys = sorted(set(cc) | set(tc))

    weighted_directional = 0.0
    total_weight = 0.0
    by_key = {str(s["segment"]): s for s in segments}
    for k in keys:
        if k not in by_key:
            continue
        w = (cc[k] + tc[k]) / max(1, len(rows))
        weighted_directional += w * float(by_key[k]["directional_uplift_pct"])
        total_weight += w
    standardized = weighted_directional / total_weight if total_weight else 0.0
    pooled_dir = float(pooled["directional_uplift_pct"])
    sign_reversal = (pooled_dir > 0 > standardized) or (pooled_dir < 0 < standardized)

    return {
        "pooled_directional_uplift_pct": pooled_dir,
        "standardized_segment_uplift_pct": standardized,
        "simpson_sign_reversal": sign_reversal,
        "complexity_distribution": {
            "control": {k: cc[k] / max(1, len(control)) for k in keys},
            "ai": {k: tc[k] / max(1, len(treatment)) for k in keys},
        },
        "segments": segments,
        "note": "Сравнение pooled и standardized effect помогает заметить риск композиционного смещения/Simpson's paradox.",
    }


def developer_heterogeneity(rows: list[DevTask]) -> dict[str, Any]:
    by_dev: dict[str, list[DevTask]] = defaultdict(list)
    for row in rows:
        by_dev[row.developer_id].append(row)
    effects: list[float] = []
    for bucket in by_dev.values():
        c = [r.cycle_minutes for r in bucket if r.cohort == "control"]
        t = [r.cycle_minutes for r in bucket if r.cohort == "ai"]
        if len(c) >= 4 and len(t) >= 4:
            mc = sum(c) / len(c)
            mt = sum(t) / len(t)
            if mc:
                effects.append((mc - mt) / mc * 100.0)
    effects.sort()
    if not effects:
        return {"developers": 0, "median_uplift_pct": 0.0, "share_negative": 0.0}
    mid = effects[len(effects) // 2]
    return {
        "developers": len(effects),
        "median_uplift_pct": mid,
        "share_negative": sum(x < 0 for x in effects) / len(effects),
        "p10_uplift_pct": effects[max(0, int(len(effects) * 0.1) - 1)],
        "p90_uplift_pct": effects[min(len(effects) - 1, int(len(effects) * 0.9))],
    }
