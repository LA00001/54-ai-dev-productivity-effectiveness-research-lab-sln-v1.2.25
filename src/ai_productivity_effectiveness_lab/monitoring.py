from __future__ import annotations

from collections import defaultdict
from typing import Any

from .models import DevTask
from .statistics import categorical_psi, mean


def monitoring_snapshot(rows: list[DevTask]) -> dict[str, Any]:
    if not rows:
        return {"windows": [], "alerts": []}
    dates = sorted({r.event_date for r in rows})
    cutoff = dates[max(1, len(dates) // 2) - 1]
    reference = [r for r in rows if r.event_date <= cutoff]
    current = [r for r in rows if r.event_date > cutoff]
    psi = categorical_psi((r.complexity for r in reference), (r.complexity for r in current))

    by_date: dict[str, list[DevTask]] = defaultdict(list)
    for row in rows:
        by_date[row.event_date].append(row)
    windows: list[dict[str, Any]] = []
    for day in sorted(by_date)[-21:]:
        bucket = by_date[day]
        c = [r.cycle_minutes for r in bucket if r.cohort == "control"]
        t = [r.cycle_minutes for r in bucket if r.cohort == "ai"]
        uplift = ((mean(c) - mean(t)) / mean(c) * 100.0) if c and t and mean(c) else 0.0
        defect_rate = sum(r.defects_7d for r in bucket) / len(bucket)
        windows.append({"date": day, "rows": len(bucket), "cycle_time_uplift_pct": uplift, "defect_rate": defect_rate})

    alerts: list[dict[str, str]] = []
    if psi >= 0.25:
        alerts.append({"severity": "high", "code": "COMPOSITION_DRIFT", "message": f"Complexity PSI={psi:.3f} >= 0.25"})
    elif psi >= 0.10:
        alerts.append({"severity": "medium", "code": "COMPOSITION_DRIFT", "message": f"Complexity PSI={psi:.3f} >= 0.10"})
    recent = windows[-7:]
    if recent and mean([x["cycle_time_uplift_pct"] for x in recent]) < 2.0:
        alerts.append({"severity": "medium", "code": "UPLIFT_DECAY", "message": "7-day average cycle-time uplift is below 2%."})
    return {
        "complexity_psi": psi,
        "reference_period_end": cutoff,
        "windows": windows,
        "alerts": alerts,
        "alert_count": len(alerts),
    }
