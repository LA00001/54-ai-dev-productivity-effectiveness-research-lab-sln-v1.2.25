# Release 1.2.3 — Evaluator Hardening & 3×3 Release Matrix

## Why this release exists

A real target-PC LM Studio run from v1.2.2 proved that the deep logs were useful: they exposed measurement defects that were not visible in the aggregate dashboard. This release treats those findings as superseding evidence instead of hiding them.

## Evaluator fixes

- New `CONTRACT_VIOLATION` taxonomy.
- Model imports are detected as contract violations; they are not silently stripped and later reported as ordinary test failures.
- Only the requested function is isolated and executed. Model-generated top-level asserts/demo code never runs.
- Hidden tests support input-immutability checks; `merge_intervals`/`dedupe_records` now catch mutation where the task contract forbids it.
- More hidden cases across the 12-task frozen suite.
- Exact raw output, isolated function and contract diagnostics remain separately logged.

## Evidence revalidation

- Level 4 is revalidated by a real-code regression receipt embedded in `evidence/`.
- The original v1.2.2 target-PC finding is embedded next to the repair evidence.
- Level 5 is explicitly `REVALIDATION_REQUIRED` until a fresh target-PC real benchmark is run with this evaluator.
- Level 6 is blocked by Level 5 instead of appearing independently “in progress”.

## 3×3 Release Matrix

New `13 3×3 Release Matrix` runs three configurable model/provider configurations across:

- CORE quality;
- CONTRACT/evaluator behavior;
- HARD/EDGE robustness.

All nine cells run sequentially. Matrix state, events, report and cell receipts are automatically persisted in the current session logs. The matrix is a fast build-validation gate, not a replacement for full Level 6 model-selection evidence.

## UI / observability

- Pyramid has `Evidence →` links into Acceptance Center.
- `12 Logs & Diagnostics` documents always-on logging and the current session path.
- The prominent Handoff build button is removed. Logs exist regardless of any export action.

## Verification

See `TEST_RESULTS.txt` for the final regression/compile/UI/API checks performed on the release artifact.
