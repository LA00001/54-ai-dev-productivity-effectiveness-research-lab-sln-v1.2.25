# Release 1.2.5 — Matrix Start & Preflight Reliability

This release is a direct response to a target-PC v1.2.4 failure where the 3×3 button appeared dead. Deep logs proved that the UI emitted two start requests, but each synchronous preflight spent ~35 seconds probing and then returned HTTP 400.

## Root causes proven by target-PC logs

1. A small unrelated `D:` volume (4 GB total, ~1 GB free) was treated as workload-critical even though project/runtime/log/cache paths were on `C:`.
2. `qwen2.5-coder:1.5b` was selected for Ollama but not yet installed locally.
3. Preflight was synchronous, so the UI looked frozen while the server was working.
4. The failure reason lived mostly in a short toast instead of a persistent Matrix state.

## v1.2.5 behavior

- Click returns immediately with `PREPARING`.
- One shared resource snapshot is used for the three-provider preflight.
- Only workload-relevant storage volumes can block the run; unrelated recovery/OEM volumes stay forensic-only.
- A missing explicitly selected Ollama model is automatically pulled by Runtime Control and fully logged.
- If a non-remediable blocker remains, Matrix becomes `BLOCKED` and keeps the exact provider/model/reason visible until the next run.
- No manual JSON export is required; all preparation jobs and preflight receipts remain in session logs.

## Claim boundary

Automated tests prove the lifecycle and policy logic in the build environment. A fresh target-PC run is still required before closing the outstanding REAL benchmark revalidation gate.
