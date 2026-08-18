# Release 1.2.8 · Hot Runtime Reliability

v1.2.8 is a target-PC regression patch built from the real v1.2.7 3×3 run.

## Why this release exists

The v1.2.7 matrix exposed two infrastructure defects that must not be confused with model quality:

1. Local Transformers returned `worker_died rc=None`; the controller snapshot also showed a process PID different from the PID reported by the worker runtime, consistent with stale cross-generation IPC frames in Hot Server v1.0.0.
2. Resource isolation explicitly executed `lms unload --all` **and** `lms server stop`, so the project itself made LM Studio `NOT READY` when moving between rows/tabs.

## Fixed in project 53

- LM Studio is now a **managed-hot API service**. Workload cleanup unloads models but does not stop port `1234`.
- Background keepalive/self-heal starts LM Studio Local Server again if the endpoint drops for an external reason.
- Runtime UI no longer offers the routine `Stop Local Server` action; when recovery is in progress it shows `RECOVERING` instead of a misleading passive `NOT READY`.
- LM Studio cleanup verifies model residency with `lms ps --json` while independently verifying that the API endpoint remains reachable.
- A Local Transformers response with fewer results than requested is converted into one `HARNESS_ERROR` trace per requested task.
- A release-matrix cell with incomplete task traces is always `infra_fail`; it can never be displayed as `MODEL_DEGRADED` merely because the result list is empty.
- Release-gate PASS now requires both `HARNESS_ERROR=0` and complete trace cardinality for every cell.

## Companion dependency

Use **52 · Local Transformers Hot Server v1.0.1** with this release. v1.0.1 isolates worker IPC by process generation, verifies handshake PID/request ids, validates result cardinality and performs one bounded worker recovery.

## Claim boundary

Build/regression tests prove the implementation rules above. They do **not** claim the target Windows/Iris Xe machine has already passed the repaired 3×3. Level 5 remains `REVALIDATION_REQUIRED` until a fresh real target-PC run has complete traces, `HARNESS_ERROR=0` and verified resource cleanup.

## Companion version gate

The main application now treats Local Transformers Hot Server versions older than **v1.0.1** as incompatible for release runs. This prevents an old v1.0.0 worker protocol from being accidentally reused with the repaired matrix.
