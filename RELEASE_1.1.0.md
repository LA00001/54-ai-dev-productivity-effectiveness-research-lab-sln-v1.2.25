# Release 1.1.0 — Real AI Evaluation Layer

Released: 2026-08-14

## Added

- REAL LOCAL LLM Benchmark as the first UI tab.
- Local Transformers provider with explicit DirectML/CPU backend and no hidden fallback.
- Automatic discovery of the existing AgenticAIResearchChatLab shared DirectML runtime.
- Ollama and LM Studio real local-provider adapters.
- 12-task hidden-test Python coding suite.
- plain vs engineering prompt-profile A/B benchmark.
- generated-code extraction, AST safety gate and isolated timeout worker.
- pass@1, test-pass, safety, latency and token telemetry plus per-task traces.
- persistent real-AI benchmark history/reports.
- browser import of real `control vs ai` human telemetry.
- explicit `REAL_LOCAL_LLM_BENCHMARK`, `SYNTHETIC_RCT`, `REAL_HUMAN_IMPORT` provenance labels.
- reusable DirectML runtime installer and human CSV template.
- new regression tests for AI evaluation and real-data import.

## Changed

The synthetic dashboard can no longer be visually mistaken for a real AI result. The UI explains exactly what each source can and cannot prove.
