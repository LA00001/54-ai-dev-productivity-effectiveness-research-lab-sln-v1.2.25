# 3×3 Release Matrix — v1.2.5

## Goal

Fast sequential validation of one application/evaluator build across the three local runtime/provider paths used by this project and three fixed suites.

```text
                         CORE            CONTRACT          HARD / EDGE
Local Transformers          ●                 ●                 ●
Ollama                      ●                 ●                 ●
LM Studio                   ●                 ●                 ●
```

The rows are fixed runtime/provider paths: `Local Transformers`, `Ollama`, `LM Studio`. Each row has its own model field. The matrix is inspired by the mature sequential matrix pattern used in the companion enterprise AI lab, but the columns here are tailored to AI-effectiveness evaluation.

## Suites

### CORE

Ordinary correctness and baseline coding capability:

- `normalize_username`
- `moving_average`
- `latency_buckets`
- `stable_partition`

### CONTRACT

Evaluator/contract-sensitive cases:

- `top_k_frequent`
- `merge_intervals`
- `dedupe_records`
- `group_by_owner`

This suite is where import violations, requested-function extraction and non-mutation behavior are most visible.

### HARD / EDGE

Harder algorithms and boundary robustness:

- `balanced_chunks`
- `rolling_conversion`
- `retry_schedule`
- `compact_ranges`

## Sequential execution

The nine cells run one at a time. The project never intentionally keeps three models generating concurrently.

v1.2.5 uses a strict resource lifecycle around the matrix:

```text
preflight all rows
→ isolate row A
→ CORE / CONTRACT / HARD
→ verified cleanup A
→ isolate row B
→ CORE / CONTRACT / HARD
→ verified cleanup B
→ isolate row C
→ CORE / CONTRACT / HARD
→ verified cleanup C
→ final cleanup in finally
```

The matrix is blocked while a selected runtime install/repair job is active or a provider/model preflight is not ready. Each row boundary captures resource before/after snapshots and cleanup verification.

## Logging

No export action is required. Every run is automatically persisted under:

```text
<session>/matrices/<matrix-id>/
  matrix.json
  events.jsonl
  REPORT.md
  cells/
```

Each cell also has the normal benchmark trace/artifact tree. Resource samples and cleanup receipts are stored under the same session `resources/` tree.

## Release gate

The fast matrix reports PASS only when all nine cells complete and no harness errors occur. Quality can legitimately differ between models/suites; low model quality is not itself a harness failure.

The matrix does **not** by itself close Level 6. Formal model selection requires frozen full comparisons and a champion/challenger decision after Level 5 is valid.

## v1.2.5 start lifecycle

`Run 3×3` no longer performs slow resource/provider probes inside the HTTP request. The request immediately creates a matrix receipt in `PREPARING`, then background preflight checks one shared host snapshot plus one shared provider-discovery snapshot. If the explicitly selected Ollama model is the only missing prerequisite, Runtime Control automatically pulls it and Matrix re-runs preflight. Any remaining blocker is persisted as `BLOCKED` with provider/model-specific reasons in both UI and session logs.
