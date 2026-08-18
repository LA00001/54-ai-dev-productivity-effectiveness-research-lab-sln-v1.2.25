# Release 1.2.14 — 7B-First Adaptive Hardware Recovery

## Why this release exists

Target-PC v1.2.13 evidence moved the problem beyond download/import: Qwen2.5-Coder 7B Q4_K_M is complete, SHA-256 verified and registered, but the `GPU MAX / ctx 2048` load reaches native `llama-server` and exits before healthy. The LM Studio estimator reported about 4.36 GiB GPU memory for that profile, so one aggressive load attempt is not enough to label the whole 7B class unsupported.

## New capacity order

1. 7B AUTO / ctx 2048
2. 7B GPU MAX / ctx 2048
3. 7B GPU 75% / ctx 2048
4. 7B GPU 50% / ctx 2048
5. 7B GPU 25% / ctx 2048
6. 7B GPU 50% / ctx 1024
7. 7B MEMORY TUNED / AUTO / ctx 1024 / batch 128 / Flash Attention / KV cache in RAM
8. 3B GPU MAX control baseline
9. SmolLM2 135M reference
10. Ollama Qwen Coder 1.5B reference
11. LM Studio Qwen 1.5B reference

## Recovery mechanics

- 7B acquisition/model discovery happens once per Capacity run; later 7B modes reuse the resolved model key.
- Verified local GGUF cache remains authoritative and is not re-downloaded between modes.
- Every mode gets its own Resource Supervisor scope, estimate, load, real CORE benchmark, cleanup and receipt.
- Cleanup is mandatory before the next mode.
- `lms load --gpu auto|max|0.75|0.50|0.25 --context-length ...` drives the standard profiles.
- MEMORY TUNED uses LM Studio `/api/v1/models/load` with `eval_batch_size=128`, `flash_attention=true`, `offload_kv_cache_to_gpu=false`, `echo_load_config=true`.
- `lms ps --json` / echoed `load_config` is persisted as `actual_load_config` separately from `requested_load_config`.

## Classification

- `SUPPORTED_AUTO_GPU`
- `SUPPORTED_FULL_GPU`
- `SUPPORTED_PARTIAL_GPU`
- `SUPPORTED_CPU_HEAVY`
- `SUPPORTED_DEGRADED`
- `LOAD_FAILED_RESOURCE_PRESSURE`
- `ENGINE_LOAD_CRASH`
- existing download/import/runtime/cleanup statuses remain available

## UI

Hardware Capacity Lab is now visibly split into:

- **STAGE 1 · 7B RECOVERY MATRIX** — seven mode cards in a grid;
- **STAGE 2 · 3B CONTROL BASELINE**;
- **STAGE 3 · REFERENCE BASELINES**.

Each 7B card shows requested GPU/context, estimated GPU memory, tuning flags, actual config, benchmark metrics, resource peaks and failure text.

## Claim boundary

Build tests prove the orchestration, persistence, UI contract and runtime parameter plumbing. They do not claim which 7B mode is stable on the target Iris Xe machine until a fresh v1.2.14 Capacity Lab is run there.
