from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from .metrics import METRICS
from .models import DevTask
from .statistics import (
    bootstrap_difference_ci,
    cuped_adjust,
    difference_in_means,
    hedges_g,
    permutation_test,
    srm_test,
    standardized_mean_difference,
)


def _metric_values(rows: list[DevTask], metric_key: str) -> tuple[list[float], list[float], list[float], list[float]]:
    metric = METRICS[metric_key]
    control = [metric.extractor(r) for r in rows if r.cohort == "control"]
    treatment = [metric.extractor(r) for r in rows if r.cohort == "ai"]
    pre_control = [r.pre_cycle_minutes for r in rows if r.cohort == "control"]
    pre_treatment = [r.pre_cycle_minutes for r in rows if r.cohort == "ai"]
    return control, treatment, pre_control, pre_treatment


def _directional_uplift(effect_pct: float, direction: str) -> float:
    return -effect_pct if direction == "lower" else effect_pct


def analyze_metric(rows: list[DevTask], metric_key: str, iterations: int = 1000, cuped: bool = True) -> dict[str, Any]:
    if metric_key not in METRICS:
        raise KeyError(metric_key)
    metric = METRICS[metric_key]
    control, treatment, pre_control, pre_treatment = _metric_values(rows, metric_key)
    if not control or not treatment:
        raise ValueError("Both control and AI cohorts are required")

    raw = difference_in_means(control, treatment)
    ci = bootstrap_difference_ci(control, treatment, iterations=iterations)
    perm_p = permutation_test(control, treatment, iterations=iterations)
    result: dict[str, Any] = {
        "metric": {
            "key": metric.key, "name": metric.name, "direction": metric.direction,
            "unit": metric.unit, "family": metric.family, "guardrail": metric.guardrail,
        },
        "n": {"control": len(control), "ai": len(treatment)},
        "raw": raw,
        "directional_uplift_pct": _directional_uplift(raw["effect_pct"], metric.direction),
        "bootstrap_ci": ci,
        "permutation_p_value": perm_p,
        "cohens_d": standardized_mean_difference(control, treatment),
        "hedges_g": hedges_g(control, treatment),
    }

    # CUPED is most meaningful for cycle time because the covariate is pre-period cycle time.
    if cuped and metric_key == "cycle_time_minutes":
        combined_y = control + treatment
        combined_x = pre_control + pre_treatment
        adjusted, theta, reduction = cuped_adjust(combined_y, combined_x)
        ac, at = adjusted[: len(control)], adjusted[len(control):]
        cuped_raw = difference_in_means(ac, at)
        result["cuped"] = {
            "theta": theta,
            "variance_reduction_pct": reduction,
            "effect": cuped_raw,
            "bootstrap_ci": bootstrap_difference_ci(ac, at, iterations=iterations, seed=144),
            "permutation_p_value": permutation_test(ac, at, iterations=iterations, seed=145),
        }
    return result


def balance_diagnostics(rows: list[DevTask]) -> dict[str, Any]:
    control = [r for r in rows if r.cohort == "control"]
    treatment = [r for r in rows if r.cohort == "ai"]
    srm = srm_test(len(control), len(treatment))
    covariates: dict[str, Any] = {}
    for name, extractor in {
        "pre_cycle_minutes": lambda r: r.pre_cycle_minutes,
        "pr_size_lines": lambda r: float(r.pr_size_lines),
    }.items():
        c = [extractor(r) for r in control]
        t = [extractor(r) for r in treatment]
        covariates[name] = {"smd": standardized_mean_difference(c, t), "balanced": abs(standardized_mean_difference(c, t)) < 0.1}

    for name, extractor in {
        "complexity": lambda r: r.complexity,
        "task_type": lambda r: r.task_type,
        "team": lambda r: r.team,
    }.items():
        cc, tt = Counter(extractor(r) for r in control), Counter(extractor(r) for r in treatment)
        categories = sorted(set(cc) | set(tt))
        covariates[name] = {
            "control_share": {k: cc[k] / max(1, len(control)) for k in categories},
            "ai_share": {k: tt[k] / max(1, len(treatment)) for k in categories},
            "max_abs_share_delta": max((abs(cc[k] / max(1, len(control)) - tt[k] / max(1, len(treatment))) for k in categories), default=0.0),
        }
    return {"srm": srm, "covariates": covariates}


def segmented_effects(rows: list[DevTask], metric_key: str, segment: str) -> list[dict[str, Any]]:
    allowed = {"team", "task_type", "complexity"}
    if segment not in allowed:
        raise ValueError(f"segment must be one of {sorted(allowed)}")
    buckets: dict[str, list[DevTask]] = defaultdict(list)
    for row in rows:
        buckets[str(getattr(row, segment))].append(row)
    out: list[dict[str, Any]] = []
    for key, bucket in sorted(buckets.items()):
        if sum(r.cohort == "control" for r in bucket) < 20 or sum(r.cohort == "ai" for r in bucket) < 20:
            continue
        analysis = analyze_metric(bucket, metric_key, iterations=400, cuped=False)
        out.append({
            "segment": key,
            "rows": len(bucket),
            "control_mean": analysis["raw"]["control_mean"],
            "ai_mean": analysis["raw"]["treatment_mean"],
            "effect": analysis["raw"]["effect"],
            "effect_pct": analysis["raw"]["effect_pct"],
            "directional_uplift_pct": analysis["directional_uplift_pct"],
            "p_value": analysis["permutation_p_value"],
            "ci_low": analysis["bootstrap_ci"]["low"],
            "ci_high": analysis["bootstrap_ci"]["high"],
        })
    return out


def decision_report(rows: list[DevTask], iterations: int = 800) -> dict[str, Any]:
    primary = analyze_metric(rows, "cycle_time_minutes", iterations=iterations, cuped=True)
    review = analyze_metric(rows, "review_minutes", iterations=max(400, iterations // 2), cuped=False)
    defects = analyze_metric(rows, "defects_7d", iterations=max(400, iterations // 2), cuped=False)
    quality = analyze_metric(rows, "quality_score", iterations=max(400, iterations // 2), cuped=False)

    primary_significant = primary["permutation_p_value"] < 0.05 and primary["directional_uplift_pct"] > 3.0
    guardrail_failures: list[str] = []
    if review["directional_uplift_pct"] < -5 and review["permutation_p_value"] < 0.05:
        guardrail_failures.append("review_minutes")
    if defects["directional_uplift_pct"] < -5 and defects["permutation_p_value"] < 0.05:
        guardrail_failures.append("defects_7d")
    if quality["directional_uplift_pct"] < -2 and quality["permutation_p_value"] < 0.05:
        guardrail_failures.append("quality_score")

    if guardrail_failures:
        verdict = "STOP_OR_INVESTIGATE"
        rationale = "Есть статистически заметное ухудшение guardrail-метрик."
    elif primary_significant:
        verdict = "SHIP_WITH_MONITORING"
        rationale = "Primary speed metric улучшилась, критичные guardrails не нарушены."
    else:
        verdict = "INCONCLUSIVE"
        rationale = "Недостаточно доказательств practically significant улучшения primary metric."
    return {
        "verdict": verdict,
        "rationale": rationale,
        "primary": primary,
        "guardrails": {"review_minutes": review, "defects_7d": defects, "quality_score": quality},
        "guardrail_failures": guardrail_failures,
        "balance": balance_diagnostics(rows),
    }
