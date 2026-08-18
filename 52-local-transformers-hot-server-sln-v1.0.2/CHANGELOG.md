# Changelog

## 1.0.2 — 2026-08-16
- Fixed false `worker_handshake_pid_mismatch` failures with Windows/venv Python redirectors.
- Worker health now exposes `launcher_pid`, `runtime_pid` and `pid_relation`.
- Resource inspection includes both launcher and runtime interpreter PIDs.
- Preserved v1.0.1 generation-scoped IPC queues, request ids, correlation ids and bounded recovery.

## 1.0.1 — 2026-08-16

- Fixed cross-generation stdout queue reuse that could pair a new worker with stale EOF/handshake frames.
- Added worker generation ids, request ids and handshake PID consistency checks.
- Added one bounded auto-recovery restart for recoverable worker transport/process failures.
- Added prompt/result cardinality validation and end-to-end correlation ids.
- Added structured HTTP 500 diagnostics with worker state for target-PC forensics.

## 1.0.0 — 2026-08-15

- Added persistent localhost controller on `127.0.0.1:8152`.
- Added separate disposable DirectML model worker for `HuggingFaceTB/SmolLM2-135M-Instruct`.
- Added runtime registry/adoption so an already verified shared DirectML runtime can be reused.
- Added UI buttons for runtime verify/install and model load/unload.
- Added real `/api/generate` inference endpoint for project 51.
- Added idle auto-unload of the heavy worker while keeping the controller `READY`.
- Added lifecycle events, jobs, resource endpoint and versioned LocalAppData logs.
