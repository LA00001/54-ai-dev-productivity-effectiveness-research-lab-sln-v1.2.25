# Deep Observability — v1.2.5

## Always-on principle

Logs are written automatically while the application runs. No `Export JSON` or `Build Handoff` click is needed for the underlying evidence to exist.

Normal Windows launcher location:

```text
%LOCALAPPDATA%\AIToolEffectivenessResearchLab\logs\v1.2.5\sessions\<session-id>\
```

## Captured streams

## Resource forensics

v1.2.5 adds an always-on `resources/` stream with host/resource samples, PID-attributed AI-process metrics, workload scopes and before/after cleanup receipts. It is intended to answer where CPU/RAM/GPU/disk/network resources went and whether they were released after success/failure/stop. Temperature/power/fan values are recorded only when a real sensor provider exposes them; unavailable values remain explicit. See `docs/RESOURCE_SUPERVISOR.md`.


- application/domain events;
- HTTP status/duration/safe request summaries;
- UI navigation and configuration changes;
- runtime jobs, commands, progress, stdout/stderr;
- benchmark frozen configuration;
- exact prompts;
- raw model responses;
- extracted/isolated generated code;
- hidden-test results and input-mutation findings;
- failure/contract taxonomy;
- tokens and latency;
- paired A/B statistics;
- 3×3 matrix states/events/cells;
- experiment outputs;
- dataset/provenance snapshots;
- system/runtime/acceptance/maturity snapshots;
- full errors/tracebacks;
- always-on resource samples/events/scopes and cleanup receipts.

## Handoff workflow

When external review is needed, archive the relevant session folder or the version log folder and send that ZIP. The product does not depend on a dedicated UI button to make the logs exist.

A screenshot remains useful only for a visual defect that cannot be reconstructed from structured logs (layout, clipping, wrong styling, etc.).

## Benchmark tree

```text
benchmarks/<benchmark-id>/
  configuration.json
  inference.jsonl
  raw_responses/
  generated_code/
  task_results/
  task-traces.jsonl
  statistics.json
  failure-taxonomy.json
  runtime.json
  summary.json
  benchmark-full.json
```

## Matrix tree

```text
matrices/<matrix-id>/
  matrix.json
  events.jsonl
  REPORT.md
  cells/
```

These files are designed to make a long UI screenshot unnecessary for technical analysis.

## v1.2.7 additions

Matrix receipts now carry Timing 2.0 and per-cell correlation ids. Hardware Capacity Lab adds a sibling tree:

```text
capacity-labs/<run-id>/
  capacity.json
  events.jsonl
  REPORT.md
  targets/
```

The target receipts record lifecycle phases and timings for download, estimate, load, benchmark and cleanup. Full benchmark/resource streams remain in their normal trees so the capacity summary never replaces forensic detail.

Resource-process command lines are credential-redacted before persistence for common CLI/environment secret patterns.
