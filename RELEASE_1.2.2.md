# Release 1.2.2 — Deep Observability & Self-Contained Handoff

This release turns logging from a launcher trace into a complete research audit trail.

## Core rule

A screenshot is no longer the primary carrier of experiment evidence. Every material action is written automatically to the current versioned session and can be packaged into one Handoff ZIP.

## Deep logging streams

- `events/application.jsonl` — domain/application events.
- `http/requests.jsonl` — method, path, status, duration, bytes and safe request summary.
- `ui/events.jsonl` — tab navigation, runtime actions and benchmark configuration changes.
- `runtime/events.jsonl` — provider jobs and progress.
- `runtime/jobs/*.json` — durable job receipts.
- `runtime/commands/**` — commands plus stdout/stderr and durations.
- `benchmarks/<id>/configuration.json` — frozen benchmark contract.
- `benchmarks/<id>/inference.jsonl` — exact prompts, raw model responses, tokens, latency and runtime.
- `benchmarks/<id>/generated_code/*.py` — code actually evaluated.
- `benchmarks/<id>/task_results/*.json` + `task-traces.jsonl` — hidden-test outcomes and failure taxonomy.
- `benchmarks/<id>/statistics.json` — pass rates and paired A/B statistics.
- `experiments/<id>/analysis.json` — full statistical experiment result.
- `datasets/` — the dataset used by the session and its summary.
- `system/` — environment, runtime status, health, dashboard, bias, monitoring, acceptance and maturity snapshots.
- `errors/errors.jsonl` — full Python tracebacks.

## One-button handoff

`12 Logs & Handoff` and the global `Собрать HANDOFF ZIP` button create a single archive with a SHA-256 file manifest. The package is designed to be sufficient for technical diagnosis and evidence review without long screenshots, except for visual/layout defects.

## Compatibility

The existing Acceptance Center and embedded `evidence/` tree are preserved. Handoff logs are operational evidence; formally closing a pyramid level still requires reviewed evidence to be promoted into the project `evidence/` tree in a subsequent release.
