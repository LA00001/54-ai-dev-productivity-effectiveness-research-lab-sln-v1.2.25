# Resource Supervisor & Forensics — v1.2.5

## Purpose

`Resource Supervisor` is an always-on telemetry and lifecycle layer around local AI runtimes. It is designed to answer two questions after every run:

1. **Where did the machine resources go?**
2. **Were AI resources actually released after the workload finished or failed?**

It is an additional software guardrail, not a replacement for firmware/driver thermal protection and not a guarantee against hardware failure.

## Automatic telemetry

While the application is running, the supervisor writes resource samples automatically. No export button is required.

Normal Windows path:

```text
%LOCALAPPDATA%\AIToolEffectivenessResearchLab\logs\v1.2.5\sessions\<session-id>\resources\
```

Streams:

```text
resources/
  samples.jsonl
  events.jsonl
  scopes/
    <benchmark-or-matrix-scope>/
      samples.jsonl
      summary.json
```

## What is measured

### Host

- CPU utilization;
- physical RAM total/available/used %;
- pagefile total/free;
- logical disks: total/free space;
- host disk read/write/total B/s and queue;
- network adapter receive/send/total B/s;
- GPU controller identity/driver;
- Windows GPU Engine utilization counters;
- GPU Process Memory dedicated/shared usage where Windows exposes it;
- temperatures, fan and power sensors **only when a trustworthy provider exposes them**.

### Related processes

For AI-related processes the log attempts PID attribution of:

- process name/PID/parent PID/command line/executable;
- CPU %;
- working set / private memory;
- disk read/write B/s;
- GPU engine utilization;
- GPU dedicated/shared memory;
- TCP connection ownership and endpoints.

The supervisor also groups known processes into resource owners such as:

- `local_transformers_worker`;
- `ollama`;
- `lmstudio_llama_server`;
- `lmstudio_service`;
- `python_other`.

Network **byte rate per process** is not fabricated. The generic Windows path records adapter byte rates plus PID-owned TCP connections because those are the reliable counters available to this project without installing a packet-capture driver.

## Temperature / power / fan data

Probe order on Windows:

1. LibreHardwareMonitor WMI namespace;
2. OpenHardwareMonitor WMI namespace;
3. ACPI thermal zones as a limited fallback.

If no trustworthy sensor is available, the log contains:

```text
temperature_available = false
source = UNAVAILABLE
```

No fake temperature is generated.

## Safety policy

Default thresholds live in `data/resource_policy.json` and are copied into the user data directory for traceability.

The project intentionally does **not** abort just because CPU/GPU utilization reaches 90–100%. High utilization is normal during inference.

A workload can request an automatic abort after repeated critical samples for conditions such as:

- critically low available RAM;
- critically low pagefile while RAM is already high;
- critically low disk free space;
- critical temperature from a sufficiently trustworthy sensor.

Thresholds are project guardrails and are deliberately documented as such; they are not claimed to be hardware-vendor specifications.

## Runtime isolation and cleanup

Before a benchmark or matrix row:

```text
resource preflight
→ verify no install/repair job is active
→ verify host resource guardrails
→ release non-target AI providers
→ verify target provider/model readiness
→ run workload
```

After a benchmark/row, and again in `finally` after matrix completion/failure/stop:

```text
release target
→ verify release
→ capture after-snapshot
→ store memory delta
→ RESOURCE_CLEANUP PASS/FAIL
```

Provider-specific cleanup:

- **Local Transformers** — worker is short-lived; only the worker whose command line matches this project's exact `scripts/transformers_worker.py` is eligible for forced termination.
- **Ollama** — request `keep_alive=0`, then verify `/api/ps` no longer reports the model.
- **LM Studio** — `lms unload --all` releases model residency while the API server remains HOT/READY; loaded-model release is verified via `lms ps --json`. Normal provider isolation does not stop the LM Studio server or escalate against its service processes. The LM Studio GUI is intentionally preserved.

## Local Transformers lifecycle

The runtime and the loaded model are separate concepts.

A finished/killed inference worker must **not** turn an installed Transformers/DirectML runtime into `NOT READY`.

v1.2.5 also reuses a previously verified shared DirectML runtime instead of reinstalling it every time. Successful runtime probes are cached for a bounded period to avoid repeated slow imports between matrix cells; explicit runtime repair remains available when the runtime is actually damaged.

## Inference progress and stall investigation

The Local Transformers worker writes progress events while loading tokenizer/model/device and around each prompt. The parent logs a heartbeat with PID, elapsed time and the latest worker progress event. Per-prompt generation uses a bounded generation timeout, and the parent worker has a bounded overall timeout.

This makes these states distinguishable in logs:

- loading model;
- model loaded;
- prompt started;
- prompt completed;
- prompt failed;
- worker timeout/stall;
- resource safety abort.

## Windows-safe persistence

Matrix/resource state uses unique temporary filenames plus `os.replace()` and bounded retry on `PermissionError`. This replaces the old fixed `matrix.json.tmp` pattern that produced target-PC `WinError 5` races.

## Acceptance boundary

The build environment validates the implementation contract and automated tests. Real cleanup behavior, Windows GPU/process counters and real thermal sensor availability must still be revalidated on the target Windows machine. The project must not claim target-PC thermal coverage when the sensor source is unavailable.

## v1.2.5 storage-scope correction

Resource snapshots still enumerate every visible filesystem volume for forensics. Workload blocking is narrower: only volumes that can actually contain the project, LocalAppData state/logs/runtime, temporary files, Hugging Face cache, configured Ollama models or another explicitly configured model/cache path are considered protected workload volumes. Small OEM/recovery volumes remain visible as informational telemetry and cannot block Matrix/benchmark preflight when the workload does not use them.

## v1.2.7 · capacity lifecycle and log-safety hardening

Hardware Capacity Lab uses Resource Supervisor scopes around every target and around the full ladder. Heavy-model steps cannot bypass resource preflight, live abort checks or final cleanup.

Persisted process command lines are sanitized for common token/API-key/password/secret/auth patterns before resource snapshots are written. Classification is performed before redaction so resource-owner attribution remains useful. This is defense-in-depth, not a guarantee that arbitrary application output can never contain sensitive data; public evidence should still be reviewed/sanitized before publication.


## v1.2.8 · LM Studio HOT/READY invariant

LM Studio's API server is infrastructure, not model memory. Provider isolation may execute `lms unload --all`, but it must not execute `lms server stop` while `lmstudio_keep_server_hot=true`. Cleanup verifies two separate conditions: the API on port 1234 is reachable, and `lms ps --json` reports no loaded models. A background watchdog performs bounded self-heal if the API drops for an external reason.
