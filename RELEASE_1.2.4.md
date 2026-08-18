# Release 1.2.4 — Resource Supervisor & Forensics

## Why this release exists

Target-PC v1.2.3 tests exposed a new class of risk: AI processes could retain RAM/GPU resources after a row, Local Transformers runtime readiness could oscillate around repair/probe operations, matrix execution could begin while runtime repair was active, and matrix persistence hit a Windows `PermissionError` race.

v1.2.4 turns resource control and resource forensics into a first-class subsystem.

## Added

- Always-on `Resource Supervisor` with automatic samples and per-workload scopes.
- New UI tab `14 Resource Supervisor`.
- CPU, physical RAM, pagefile, disk capacity/I/O, network adapter rates, GPU controller/engine/process-memory counters.
- Related-process attribution for CPU/RAM/disk/GPU and PID-owned TCP connections.
- Hardware temperature/power/fan probes through LibreHardwareMonitor/OpenHardwareMonitor when available, with ACPI fallback and explicit `UNAVAILABLE` otherwise.
- Resource safety preflight for benchmark and 3×3 Matrix.
- Sequential provider isolation and verified cleanup.
- Guaranteed final cleanup from `finally` paths.
- Resource before/after snapshots, memory delta and `RESOURCE_CLEANUP PASS/FAIL` receipts.
- Local Transformers worker heartbeat/progress trail and bounded generation/worker timeout.
- Reuse/cache of already verified shared Transformers/DirectML runtime probes.
- Windows-safe atomic JSON persistence with unique temp files + retry.

## Provider cleanup

- Local Transformers: only this project's exact short-lived worker is eligible for forced termination.
- Ollama: unload + `/api/ps` verification.
- LM Studio: `unload --all`, optional server stop, bounded final service/inference process escalation while preserving the GUI.

## Claim boundary

This release does not claim that all target-PC hardware sensors are available. If temperature cannot be obtained from a trustworthy sensor source, the value is stored as unavailable and no temperature-based claim is made.

The automated build validates the supervisor logic. Target Windows resource-release and sensor behavior remains a real-machine revalidation item and is expected to produce the next embedded evidence receipt.
