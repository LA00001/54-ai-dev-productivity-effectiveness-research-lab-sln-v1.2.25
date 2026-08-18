# Release v1.2.24 — Direct STRICT Benchmark Routing Fix

- Fixes the v1.2.23 regression where a HEALTHY STRICT llama.cpp probe was checked against LM Studio managed `:1234` and falsely failed with `provider_preflight:lmstudio_model_not_visible`.
- STRICT preflight now follows the exact dynamic endpoint returned by the direct loader: `/health` + `/v1/models`.
- CORE benchmark generation uses that same dynamic `/v1` endpoint and the model id actually exposed by the direct server.
- Direct llama.cpp benchmark runtime is reported as `direct_strict_llama_cpp`, not `managed_by_lmstudio`.
- Native direct-load exceptions no longer embed several kilobytes of stderr in Capacity cards. Full stderr/stdout stays in `runtime-commands/<job>/*.direct-llama.log`.
- `VULKAN_DEVICE_OOM` and related native failures are rendered as compact, classified explanations with a diagnostics/log reference.
- Preserves dynamic-port isolation, Capacity→Local Model Chat transfer, quality-gated selection, proven-profile persistence, and non-blocking RAM/disk telemetry from v1.2.23.
