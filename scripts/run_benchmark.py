from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_productivity_effectiveness_lab.data import generate_synthetic_dataset
from ai_productivity_effectiveness_lab.experiment import analyze_metric, balance_diagnostics


def main() -> None:
    rows_count = 25000
    t0 = time.perf_counter()
    rows = generate_synthetic_dataset(rows_count, 20260814)
    generated_ms = (time.perf_counter() - t0) * 1000
    t1 = time.perf_counter()
    analysis = analyze_metric(rows, "cycle_time_minutes", iterations=400)
    analysis_ms = (time.perf_counter() - t1) * 1000
    result = {
        "rows": rows_count,
        "generation_ms": round(generated_ms, 2),
        "analysis_ms": round(analysis_ms, 2),
        "directional_uplift_pct": round(analysis["directional_uplift_pct"], 4),
        "permutation_p_value": analysis["permutation_p_value"],
        "balance": balance_diagnostics(rows),
        "note": "Local deterministic benchmark; not a distributed/YQL cluster performance claim."
    }
    out = ROOT / "reports" / "sample_local_benchmark.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
