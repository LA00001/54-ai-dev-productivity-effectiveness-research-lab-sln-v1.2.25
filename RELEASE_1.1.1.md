# Release 1.1.1 — Evaluator Integrity & Traceability

This release is a direct response to the first real Ollama benchmark run.

## Fixed

- Removed false-positive safety blocking of ordinary `ast.Lambda` expressions.
- Ollama/LM Studio runs no longer inherit the Transformers `DirectML` backend label.
- Parse, model, safety, test, timeout and harness failures are now distinguished.

## Added

- Per-task generated-code viewer in the browser.
- Hidden-test failure diagnostics without leaking hidden test inputs or expected values.
- Provider/runtime metadata on each trace.
- Ollama `/api/ps` runtime enrichment when available.
- Paired prompt A/B: task-paired bootstrap CI, sign-flip permutation p-value and wins/ties/losses.
- Full 12-task benchmark selected by default.
- Regression tests for Lambda safety, taxonomy, hidden-test non-leakage and provider backend provenance.

## Claim boundary

A real local LLM benchmark supports claims about the observed model/configuration on the coding suite. Human productivity claims still require real control-vs-AI telemetry.
