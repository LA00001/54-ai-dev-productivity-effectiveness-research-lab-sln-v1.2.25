# Release 1.2.16 — 7B Forensic Attribution Fix

This release is driven by the real v1.2.15 target-PC Capacity Lab run. The run proved that the 3B control is healthy and high-quality, while several 7B profiles reached late load stages before `llama-server` exited. It also exposed measurement defects that made the GPU columns misleading. v1.2.16 fixes the instrument before drawing any new hardware-limit conclusion.

## Fixed defects

1. **Cross-process GPU memory contamination** — the previous Capacity peak used the sum of Windows GPU Process Memory counters for the host. Stale/unrelated PIDs could therefore appear as 3+ GiB even for the GPU-layer-off control. Model GPU memory is now scoped to live `lmstudio_llama_server` PIDs only; host GPU counters are separate evidence.
2. **Observed runtime configuration was lost on failed loads** — `actual_load_config` was initialized to `None`, and `setdefault()` did not replace it. The observed llama-server command line now becomes the actual forensic configuration whenever a successful LM Studio load config is unavailable.
3. **Buffered `lms load` hid near-load progress** — the CLI is now streamed and the maximum real `Loading ... N%` is persisted even on a non-zero exit.
4. **LM Studio HTTP 500 body was discarded** — REST load errors now read and persist the response body before raising.
5. **Forced stage snapshots were excluded from scope aggregation** — stage/end snapshots now contribute to peaks and observed runtime configuration rather than existing only in raw logs.
6. **PowerShell per-process data was collected but not returned** — `process_perf` and `tcp_connections` are now included in the probe JSON so PID-attributed CPU/I/O/TCP telemetry works as intended.
7. **GPU OFF wording was too strong** — `--gpu off` is now shown as `GPU layers OFF`; observed KV policy is reported independently.
8. **LOW estimator values looked comparable** — invariant LOW-confidence estimates remain visible as raw evidence but are clearly marked `NON-COMPARATIVE`.

## Capacity UI additions

- `LOAD PROGRESS` and `NEAR-LOAD` marker for failed 7B attempts.
- `ENGINE EXIT` in decimal and hexadecimal.
- `OBSERVED ACTUAL`: `n_gpu_layers`, context, KV policy, Flash Attention and batch from the live llama-server process.
- `OBSERVED RUNTIME`: exact llama.cpp backend family/version seen in the process command line.
- `MODEL GPU PEAK`: current llama-server PID only; shows N/A when Windows does not expose a matching PID counter.
- `HOST GPU Δ`: separate host-level counter delta, never presented as model memory.

## Validation

The automated suite covers the 7B-first order, single verified-GGUF reuse, explicit GPU/context plumbing, Windows persistence recovery, estimator comparability, PID-scoped GPU attribution, llama-server config parsing and HTTP error-body preservation. A fresh target-PC Capacity run is still required to determine which 7B configuration is actually stable.
