# Release v1.2.22 — Local Model Chat

## New

- New left navigation tab **15 Local Model Chat**.
- Direct persistent chat against the same LM Studio bundled Vulkan `llama-server` used by STRICT Capacity Lab profiles.
- Dedicated chat port `12345` by default; the managed LM Studio server on `1234` is not stopped for chat mode.
- Visible manual load controls: model, GPU layers, context, batch/uBatch, parallel, threads, Flash Attention, KV cache placement, mlock, fit and port.
- Presets for 1/2/3/7/14/21 GPU layers, 0-layer CPU/RAM control and the memory-tuned 14-layer profile.
- Generation controls: system prompt, temperature, top-p, max tokens and optional seed.
- Conversation history is persisted under the application LocalAppData reports directory and reused in subsequent turns.
- Start/apply settings replaces stale `chat-*` llama-server processes without touching Capacity Lab `capacity-*` workers.

## Runtime hardening

- Direct llama.cpp command now accepts explicit threads, mlock and fit parameters while preserving Capacity Lab defaults (`threads=4`, `mlock=false`, `fit=off`).
- Direct-load action can run on an isolated port without unloading/stopping the normal LM Studio managed server.
- Direct-stop action now scans a caller-selected alias prefix, so Local Model Chat cleanup is isolated from Capacity Lab cleanup.

## Claim boundary

Local Model Chat is a raw inference surface. It does not imply benchmark correctness, grounding, factuality or production reliability. Capacity Lab/REAL AI Benchmark remain the measurement surfaces.
