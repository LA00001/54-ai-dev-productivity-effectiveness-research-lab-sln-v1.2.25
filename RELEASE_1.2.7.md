# Release 1.2.7 · Reliability, Capacity & Evidence

Date: 2026-08-15

## Release intent

Turn the v1.2.6 cross-runtime research lab into a more fault-attributable and machine-aware platform without weakening the frozen evaluator or claiming results that have not been revalidated on the target PC.

## Major additions

- Hardware Capacity Lab with five sequential targets from 135M through 7B.
- Automatic LM Studio discovery/download for the 1.5B/3B/7B ladder targets.
- Q4_K_M heavy-model policy, pre-load memory estimate, requested `GPU=max`, bounded context/TTL and verified cleanup.
- Capacity-vs-quality taxonomy and operational Sweet Spot scoring.
- Matrix Timing 2.0 with start/finish/total/active-cell/generation/evaluation/cleanup/overhead timing.
- Per-cell correlation id and phase timing.
- Local Transformers HTTP/server failures preserved as `HARNESS_ERROR`, not `MODEL_DEGRADED`.
- Credential-like process-command-line redaction before resource telemetry persistence.
- Automatic `capacity-labs/` evidence/log tree.

## Safety behavior

A heavy model is not considered a success merely because a process starts. Capacity classification evaluates benchmark completion, resource pressure and cleanup. A demonstrated smaller-model hardware limit suppresses larger LM Studio attempts. Resource Supervisor remains responsible for preflight, live safety abort signals, provider isolation and release verification.

## Claim boundary

This release adds build-time capability and regression evidence only. The real target-PC Level 5 gate remains `REVALIDATION_REQUIRED` until a fresh full 12-task run under v1.2.7 has complete traces, `HARNESS_ERROR=0`, contract/non-mutation diagnostics and verified cleanup. Hardware Capacity Lab does not itself close Level 6 or Level 7.

## Verification

See `TEST_RESULTS.txt` for the exact automated test result and `MANIFEST.sha256` for release-file integrity.
