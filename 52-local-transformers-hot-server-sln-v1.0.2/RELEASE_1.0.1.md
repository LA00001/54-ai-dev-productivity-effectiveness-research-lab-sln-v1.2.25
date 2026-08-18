# Release 1.0.1 · Worker IPC Reliability

This patch is driven by a real target-PC 3×3 matrix failure observed in project 53 v1.2.7.

## Fixed

- Every model-worker process generation now owns a fresh stdout queue. Stale EOF/handshake frames from an older worker cannot be consumed by a newly started process.
- Worker handshake PID is verified against the actual child PID.
- Every command carries a request id; unrelated protocol frames are ignored rather than misattributed.
- `generate_many` verifies one result per requested prompt and performs one bounded worker restart for recoverable transport/process failures.
- Correlation ids flow from project 53 through HTTP -> controller -> worker -> result/error logs.
- HTTP 500 responses now include structured error type, stage, worker state and correlation id while the full traceback remains in local logs.
- Stopping/unloading a worker resets IPC state so a future worker starts cleanly.

## Claim boundary

These changes are regression-tested in the build environment. A fresh Windows + DirectML target-PC matrix run is still required to prove that the previously observed `worker_died rc=None` failure no longer occurs on the user's machine.
