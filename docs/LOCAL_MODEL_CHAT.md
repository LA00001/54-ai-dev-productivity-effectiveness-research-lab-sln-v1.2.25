# Local Model Chat — v1.2.25

`15 Local Model Chat` is a raw, persistent inference surface for locally installed LM Studio GGUF models.

## Why it exists

Hardware Capacity Lab intentionally loads a model, benchmarks it, and cleans it up. Local Model Chat reuses the same strict llama.cpp runtime but keeps it alive between conversational turns so a proven profile can be tested manually.

## Default proven 7B profile

- Qwen2.5-Coder 7B Q4_K_M (select from local LM Studio catalog)
- 14 GPU layers (~50% of model layers; **not** a 50% GPU-utilization cap)
- context 2048
- KV cache in RAM
- Flash Attention ON
- batch 128
- uBatch 64
- parallel 1
- threads 4
- mlock OFF
- fit OFF
- dedicated server port 12345

## Manual controls

The UI exposes model key, GPU layers, context, batch/uBatch, parallel, threads, Flash Attention, KV placement, mlock, fit and port. Generation controls expose visible system prompt, temperature, top-p, max tokens and optional seed.

The chat process uses a `chat-*` llama-server alias. Capacity Lab uses `capacity-*`; cleanup is alias-scoped so one surface does not intentionally kill the other. Starting Capacity/Matrix/REAL AI benchmark is blocked while Local Model Chat is active so measurement runs are not contaminated by a live chat model.

## Storage

Conversation state is persisted locally under the application's LocalAppData reports directory as `local-model-chat.json`. HTTP/application/runtime logs continue to use the existing versioned session log tree.

## Claim boundary

This is RAW model output. A fluent chat answer is not benchmark evidence and is not automatically grounded, fact-checked or reliability-tested.

## 14B presets in v1.2.25

The chat exposes 14B starter presets for 5 / 12 / 24 GPU layers at ctx1024. A successful Capacity card remains the preferred source: **Open this profile in Local Model Chat** transfers the actually proven quantization/model key and STRICT configuration.
