# Release 1.2.0 — Runtime Control & Maturity Roadmap

Build date: **2026-08-14 (Europe/Moscow)**.

## Goal

Make the project self-operating from the web UI and make the route to the target research platform visible, evidence-based and timestamped.

## Runtime Control

- Local Transformers: install/repair shared DirectML runtime, download model, health check.
- Ollama: start service, pull selected model, unload selected model, health check.
- LM Studio: start/stop Local Server through the installed `lms` CLI, health check.
- All long actions run as background jobs with progress, status, timestamps and runtime-control logs.
- Provider hardware provenance remains honest: Ollama/LM Studio are provider-managed; DirectML selector applies only to Local Transformers.
- No `.cmd` file is included as a user workflow.

## Maturity & Roadmap

A new tab displays the nine-layer target architecture from Runtime Control to Measurable Business Effect. Each level has:

- current status;
- concrete completed evidence;
- the next acceptance criterion.

The tab also includes a Moscow-time change history and version-oriented future plan, plus the live runtime-job acceptance ledger.

## Preserved real-AI evidence

The v1.1.1 evaluator fixes remain in place: safe lambda expressions, explicit failure taxonomy, generated-code diagnostics and task-paired A/B statistics.
