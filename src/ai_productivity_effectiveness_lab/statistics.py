from __future__ import annotations

import math
import random
from collections.abc import Iterable, Sequence


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def variance(xs: Sequence[float], sample: bool = True) -> float:
    if len(xs) < (2 if sample else 1):
        return 0.0
    m = mean(xs)
    denom = len(xs) - 1 if sample else len(xs)
    return sum((x - m) ** 2 for x in xs) / denom


def stddev(xs: Sequence[float]) -> float:
    return math.sqrt(max(0.0, variance(xs)))


def quantile(xs: Sequence[float], q: float) -> float:
    if not xs:
        return 0.0
    ordered = sorted(xs)
    q = min(1.0, max(0.0, q))
    pos = (len(ordered) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    if lo == hi:
        return float(ordered[lo])
    w = pos - lo
    return float(ordered[lo] * (1 - w) + ordered[hi] * w)


def covariance(xs: Sequence[float], ys: Sequence[float]) -> float:
    n = min(len(xs), len(ys))
    if n < 2:
        return 0.0
    mx, my = mean(xs[:n]), mean(ys[:n])
    return sum((x - mx) * (y - my) for x, y in zip(xs[:n], ys[:n])) / (n - 1)


def normal_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def normal_two_sided_p(z: float) -> float:
    return max(0.0, min(1.0, 2.0 * (1.0 - normal_cdf(abs(z)))))


def difference_in_means(control: Sequence[float], treatment: Sequence[float]) -> dict[str, float]:
    mc, mt = mean(control), mean(treatment)
    effect = mt - mc
    pct = (effect / abs(mc) * 100.0) if mc else 0.0
    se = math.sqrt((variance(control) / max(1, len(control))) + (variance(treatment) / max(1, len(treatment))))
    z = effect / se if se > 0 else 0.0
    return {
        "control_mean": mc,
        "treatment_mean": mt,
        "effect": effect,
        "effect_pct": pct,
        "standard_error": se,
        "z_approx": z,
        "normal_approx_p_value": normal_two_sided_p(z),
    }


def cohens_d(control: Sequence[float], treatment: Sequence[float]) -> float:
    if len(control) < 2 or len(treatment) < 2:
        return 0.0
    vc, vt = variance(control), variance(treatment)
    pooled_num = (len(control) - 1) * vc + (len(treatment) - 1) * vt
    pooled_den = len(control) + len(treatment) - 2
    pooled = math.sqrt(max(0.0, pooled_num / pooled_den)) if pooled_den > 0 else 0.0
    return (mean(treatment) - mean(control)) / pooled if pooled else 0.0


def hedges_g(control: Sequence[float], treatment: Sequence[float]) -> float:
    d = cohens_d(control, treatment)
    df = len(control) + len(treatment) - 2
    correction = 1.0 - 3.0 / (4.0 * df - 1.0) if df > 1 else 1.0
    return d * correction


def bootstrap_difference_ci(
    control: Sequence[float],
    treatment: Sequence[float],
    iterations: int = 1200,
    confidence: float = 0.95,
    seed: int = 42,
) -> dict[str, float]:
    if not control or not treatment:
        return {"low": 0.0, "high": 0.0, "confidence": confidence, "iterations": 0}
    rnd = random.Random(seed)
    nc, nt = len(control), len(treatment)
    effects: list[float] = []
    for _ in range(max(200, min(iterations, 5000))):
        c = [control[rnd.randrange(nc)] for _ in range(nc)]
        t = [treatment[rnd.randrange(nt)] for _ in range(nt)]
        effects.append(mean(t) - mean(c))
    alpha = (1.0 - confidence) / 2.0
    return {
        "low": quantile(effects, alpha),
        "high": quantile(effects, 1.0 - alpha),
        "confidence": confidence,
        "iterations": len(effects),
    }


def permutation_test(
    control: Sequence[float],
    treatment: Sequence[float],
    iterations: int = 1200,
    seed: int = 43,
) -> float:
    if not control or not treatment:
        return 1.0
    rnd = random.Random(seed)
    observed = abs(mean(treatment) - mean(control))
    values = list(control) + list(treatment)
    nc = len(control)
    extreme = 0
    runs = max(200, min(iterations, 5000))
    for _ in range(runs):
        rnd.shuffle(values)
        diff = abs(mean(values[nc:]) - mean(values[:nc]))
        if diff >= observed - 1e-12:
            extreme += 1
    return (extreme + 1) / (runs + 1)


def cuped_adjust(values: Sequence[float], covariate: Sequence[float]) -> tuple[list[float], float, float]:
    n = min(len(values), len(covariate))
    if n == 0:
        return [], 0.0, 0.0
    y = list(values[:n])
    x = list(covariate[:n])
    vx = variance(x)
    theta = covariance(y, x) / vx if vx > 1e-12 else 0.0
    mx = mean(x)
    adjusted = [yi - theta * (xi - mx) for yi, xi in zip(y, x)]
    before = variance(y)
    after = variance(adjusted)
    reduction = (1.0 - after / before) * 100.0 if before > 1e-12 else 0.0
    return adjusted, theta, reduction


def srm_test(control_n: int, treatment_n: int, expected_treatment_share: float = 0.5) -> dict[str, float | bool]:
    total = control_n + treatment_n
    if total <= 0:
        return {"chi_square": 0.0, "p_value": 1.0, "alert": False}
    et = total * expected_treatment_share
    ec = total - et
    chi = ((treatment_n - et) ** 2 / et if et else 0.0) + ((control_n - ec) ** 2 / ec if ec else 0.0)
    # Chi-square(df=1) survival function has a closed form.
    p = math.erfc(math.sqrt(max(0.0, chi) / 2.0))
    return {"chi_square": chi, "p_value": p, "alert": p < 0.01}


def standardized_mean_difference(control: Sequence[float], treatment: Sequence[float]) -> float:
    denom = math.sqrt((variance(control) + variance(treatment)) / 2.0)
    return (mean(treatment) - mean(control)) / denom if denom > 1e-12 else 0.0


def power_mde(sd: float, n_per_group: int, alpha: float = 0.05, power: float = 0.80) -> dict[str, float]:
    # Normal approximation. Constants cover the most common interview/use case.
    z_alpha = 1.959963984540054 if abs(alpha - 0.05) < 1e-9 else 1.96
    z_power = 0.8416212335729143 if abs(power - 0.80) < 1e-9 else 0.84
    n = max(2, int(n_per_group))
    mde = (z_alpha + z_power) * sd * math.sqrt(2.0 / n)
    return {
        "sd": sd,
        "n_per_group": n,
        "alpha": alpha,
        "power": power,
        "mde_absolute": mde,
    }


def categorical_psi(reference: Iterable[str], current: Iterable[str]) -> float:
    from collections import Counter

    ref = Counter(reference)
    cur = Counter(current)
    keys = set(ref) | set(cur)
    nr, nc = sum(ref.values()), sum(cur.values())
    if nr == 0 or nc == 0:
        return 0.0
    psi = 0.0
    eps = 1e-6
    for key in keys:
        pr = max(eps, ref[key] / nr)
        pc = max(eps, cur[key] / nc)
        psi += (pc - pr) * math.log(pc / pr)
    return psi
