# v1.2.21 — engine-log hardening and strict memory-tuned recovery

This release is driven by the real v1.2.20 Capacity Lab evidence from Intel Iris Xe / 8 GB RAM.

## Fixes

- STRICT llama.cpp now explicitly uses `--fit off` when `--n-gpu-layers` is fixed. This removes the contradictory auto-fit attempt (`n_gpu_layers already set by user`) from controlled probes.
- Replaced deprecated `--no-webui` with `--no-ui`.
- Direct llama.cpp failures are classified (`VULKAN_DEVICE_OOM`, `VULKAN_HOST_OOM`, `ENGINE_FAST_FAIL_0xC0000409`, `ENGINE_EXIT_1`) and persisted in runtime diagnostics.
- `MEMORY TUNED` no longer uses the opaque LM Studio managed REST defaults. It is now a reproducible STRICT profile: 14 GPU layers, ctx 1024, KV in RAM, batch 64, ubatch 32, parallel 1, no mlock, fit off.
- Best-quality ties now break by lower latency rather than whichever target happened to appear first in the ladder.

## Evidence interpretation

- `Failed to allocate pinned memory ... ErrorOutOfDeviceMemory` is treated as real Vulkan device-memory pressure.
- `0xC0000409` without an explicit memory message remains an engine fast-fail, not automatically relabeled as OOM.
- `control-looking token ... type will be overridden` is retained as a model/runtime warning and is not treated as the load failure cause.
