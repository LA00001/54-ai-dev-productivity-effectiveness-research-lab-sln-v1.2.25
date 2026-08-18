# Hardware Capacity Lab — v1.2.25

## 14B Three-Quant Matrix

The new heavy-model tier evaluates three separate official Qwen2.5-Coder-14B-Instruct GGUF artifacts: `Q2_K`, `Q3_K_M`, and `Q4_K_M`. They are distinct model files and are never conflated in LM Studio matching: quantization-specific hints, filename, expected bytes, SHA-256 and source revision are pinned in the Capacity target.

Main 14B run order:

`Q2_K → Q3_K_M → Q4_K_M → 3B CONTROL`

Each quantization runs the same explicit STRICT envelope:

`0 → 1 → 2 → 5 → 12 → 24 → 36 GPU layers @ ctx1024`

followed by:

`12 GPU layers @ ctx512 · batch32/ubatch16`

Main STRICT profiles use KV cache in RAM, `parallel=1`, batch64/ubatch32, no mlock and fit off. Every successful/failed attempt has its own dynamic endpoint and its own benchmark/resource/cleanup receipt. The GGUF is acquired once per quant and reused for that quant's entire ladder.

Pinned artifacts:

| Quant | Exact bytes | SHA-256 |
|---|---:|---|
| Q2_K | 5,770,497,408 | `4542a8bb0c0ae6fb3dafeb305c61a8d6b2f894e96bb667d60cda105a1f313176` |
| Q3_K_M | 7,339,203,968 | `93b69ebf2883dcd4d8fa0ebd4b4589ae0f3eedc721ac391a46d36d90762f4640` |
| Q4_K_M | 8,988,110,272 | `c1e659736d89ac1065fb495330fb824d94001974a4bfa78e7270e43476a8d940` |

The three files total 22,097,811,648 decimal bytes (~20.58 GiB). Capacity acquisition does not invent a percentage-based or multi-GB reserve for these pinned downloads; it compares the exact missing file bytes with actual free bytes. A cached verified file is reused.

The UI reports each quant in a separate visible area and does not collapse a 14B failure into one generic line. Cards expose requested layers/context/tuning, observed runtime config, load progress/HEALTHY, benchmark quality, pass@1, latency, RAM/GPU evidence, cleanup and compact failure class with raw engine logs available under diagnostics.

## Direct STRICT benchmark routing

STRICT profiles start a dedicated bundled `llama-server` on an ephemeral loopback port. After `/health` becomes OK, Capacity Lab now validates that exact endpoint and uses its `/v1/models` id plus its own `/v1/chat/completions` route for CORE benchmark generation. It never asks LM Studio managed `:1234` whether a direct STRICT alias is visible.

Native load failures are reduced to a concise failure class in the main card (for example `VULKAN_DEVICE_OOM`). The complete stdout/stderr remains in the per-command `direct-llama.log` referenced by diagnostics.

## Stable STRICT lifecycle

Each direct llama.cpp Capacity profile runs on its own **ephemeral loopback port**. It does not reuse LM Studio managed `:1234` and does not reuse Local Model Chat `:12345`. Cleanup records PID + port and waits until that exact port is free. `PORT_COLLISION` is `INVALID_RUN`, not a model/hardware failure.

## Selection

The UI reports separate Best Quality / Best Reliability / Best Speed / Best Efficiency / Best 7B Config / Recommended Daily. Daily recommendation is quality-gated first: candidates more than 2 percentage points below the best measured combined quality are excluded before efficiency ranking.

## Capacity → Chat

Every supported STRICT card exposes **Open this profile in Local Model Chat**. The UI transfers model key, GPU layers, context, batch/uBatch, parallel, threads, Flash Attention, KV placement and fit mode. The user explicitly starts the persistent chat runtime after reviewing the settings.

## Claim boundary

Capacity evidence proves operational support on this machine under the measured configuration. It does not prove human productivity or formal Level 6 closure.
# Hardware Capacity Lab · v1.2.21

## v1.2.21 RAM telemetry-only correction

A target-PC STRICT 2% layer probe reached `LOAD PROGRESS 100%` and `INIT RESULT HEALTHY`, then the project stopped before benchmark because the generic provider preflight saw `RAM 95.6%` and `347 MB < 512 MB`. That verdict was invalid: the model had already loaded successfully.

Capacity Lab therefore has **no RAM/pagefile headroom blocker** in v1.2.21. RAM used %, available MB and pagefile remain evidence only. Persisted legacy policies are migrated to `ram_min_available_mb=0`, `pagefile_min_free_mb=0`, `pagefile_critical_free_mb=0`, with blocking disabled. The workload is allowed to continue until the model/runtime/OS itself succeeds or fails.

Thermal critical telemetry remains a separate signal. Missing-model downloads retain their byte-accurate disk guard.

## v1.2.19 strict layer-offload correction

The v1.2.18 target-PC trace showed `--n-gpu-layers 1` together with `--batch-size 2048 --ubatch-size 512 --parallel 4 --kv-offload --mlock`. That configuration is why the old card labelled “GPU 2%” could still consume almost all RAM and heavily exercise the GPU. The percentage was a layer-offload request, not a utilization cap.

Explicit low/partial profiles launch the LM Studio-bundled Vulkan `llama-server.exe` directly with a deterministic profile: exact `--n-gpu-layers`, `--no-kv-offload`, `--parallel 1`, `--batch-size 128`, `--ubatch-size 64`, no `--mlock`, explicit context, and a dedicated alias. The model file remains the already verified LM Studio GGUF. AUTO/MAX remain managed LM Studio comparison probes.

Mapping: `~2%=1 layer`, `~5%=2`, `~10%=3`, `~25%=7`, `~50%=14`, `~75%=21`. The UI explicitly says these percentages are **not GPU-utilization limits**. GPU engine utilization and GPU memory are measured separately.

## v1.2.18 disk-preflight correction

Disk free **percentage is not a model-load safety gate**. Resource Supervisor records disk state for forensics but does not place disk-space observations in the workload `critical` list. A cached/verified 7B therefore cannot be classified `LOAD_FAILED_RESOURCE_PRESSURE` merely because C: is near 5% free.

Disk capacity is checked only during real acquisition of a missing model, using absolute bytes: `expected_download_bytes + download_reserve_gb`. That guard is independent from the runtime RAM/GPU/thermal preflight.

## v1.2.17 low-to-high ladder + v1.2.16 forensic attribution rules

- **MODEL GPU PEAK** is derived only from Windows GPU counters whose PID matches a live `lmstudio_llama_server` process in the current capacity scope. Unmatched/stale host counters are never added to model memory.
- **HOST GPU Δ** is retained separately as host-level context and is explicitly not a per-model measurement.
- **OBSERVED ACTUAL** is parsed from the live `llama-server` command line: GPU-layer count, context, batch/ubatch, Flash Attention, KV-offload policy and llama.cpp runtime. This survives a pre-HEALTHY crash.
- **LOAD PROGRESS** is streamed from `lms load`; the maximum percentage is preserved in the failed job diagnostics.
- **GPU layers OFF** means `--n-gpu-layers 0`. It does not imply that KV cache or every GPU allocation is disabled; those are reported from the observed runtime configuration.
- LM Studio REST errors preserve the full HTTP error body instead of reducing a diagnostic response to `HTTP 500`.
- LOW-confidence invariant estimates remain raw evidence only and are not used as measured per-profile GPU consumption.

## v1.2.15 7B-first recovery matrix

The primary question is now: **which 7B load profile is stable on this machine?** Capacity Lab resolves the verified 7B Q4_K_M artifact once, then runs eleven isolated 7B profiles before the 3B control baseline. Each mode has a separate resource scope and a mandatory unload/cleanup verification before the next mode.

`2%/2048 → 5%/2048 → 10%/2048 → 25%/2048 → 50%/2048 → 75%/2048 → AUTO(no --gpu)/2048 → MAX/2048 → GPU layers OFF/2048 → 50%/1024 → MEMORY-TUNED AUTO/1024 → 3B MAX control`

The memory-tuned profile uses LM Studio's load API with `eval_batch_size=128`, `flash_attention=true`, `offload_kv_cache_to_gpu=false`, and `echo_load_config=true`. CLI profiles use explicit `--gpu` values and `--context-length`; `lms ps --json` is captured after load so requested and observed configuration are not conflated.

A native `llama-server ... exited before becoming healthy` failure is classified as `ENGINE_LOAD_CRASH` rather than automatically declaring the entire 7B class a hardware limit. Explicit memory/resource guard failures are `LOAD_FAILED_RESOURCE_PRESSURE`. Stable modes are classified as `SUPPORTED_AUTO_GPU`, `SUPPORTED_FULL_GPU`, `SUPPORTED_PARTIAL_GPU`, or `SUPPORTED_CPU_HEAVY` (with `SUPPORTED_DEGRADED` retained for excessive RAM/latency pressure).


### v1.2.15 diagnostics hardening

- `AUTO` no longer passes the literal string `--gpu auto`; on the target CLI that argument is invalid, so automatic placement is represented by omitting the GPU flag entirely.
- A `PermissionError`/`WinError 5` while replacing `capacity.json` no longer changes the model verdict. The in-memory run record remains authoritative, persistence is retried/falls back, and the UI records a telemetry warning.
- LM Studio memory estimates include confidence and reported offload. If a LOW-confidence estimate remains identical across different requested GPU ratios, the run marks it `LOW_NOT_RATIO_SENSITIVE`; it is not treated as a precise per-ratio GPU prediction.
- Failed load attempts retain elapsed initialization time, command-start state, healthy state, and parsed native engine exit information.

## Purpose

The 3×3 Release Matrix asks whether the build/runtime/evaluator is healthy. Hardware Capacity Lab asks a different question: **what model class can this Windows machine operate safely and usefully?** It does not close Level 6 and does not claim developer-productivity uplift.

## Default ladder

**Stage 1 — 7B Recovery Matrix:** 2%, 5%, 10%, 25%, 50%, 75%, AUTO (no `--gpu` flag), MAX, GPU layers OFF, 50%/ctx1024, and MEMORY TUNED AUTO/ctx1024. All eleven modes reuse one verified Qwen2.5-Coder 7B Q4_K_M artifact/model key and are strictly sequential with cleanup between attempts.

**Stage 2 — control:** LM Studio · Qwen2.5-Coder 3B Instruct Q4_K_M · GPU MAX.

**Stage 3 — references:** Local Transformers SmolLM2-135M-Instruct, Ollama qwen2.5-coder:1.5b, and LM Studio Qwen2.5 1.5B Instruct.

Only one target/profile is prepared for workload at a time.


## v1.2.13 verified-cache recovery and pause/resume

A target-PC v1.2.11 run completed the 3B Range transfer, but a stale SHA-256 pin caused the valid file to be rejected. v1.2.13 pins the 3B/7B URLs to immutable Hugging Face revisions and uses the current published Q4_K_M digests. A complete local file is verified before any download; a successful verification creates a small `.verified.json` receipt keyed by size and mtime, so later runs avoid re-hashing unchanged multi-gigabyte files.

A verified GGUF is never re-downloaded because LM Studio registration failed. v1.2.13 uses direct catalog hard-link registration under `ai-effectiveness-lab/<repo>` first, then a 15-second `lms import --hard-link` fallback. Network acquisition remains resumable Range-first, with curl only as fallback.

The Capacity UI exposes **Pause download / Resume download** while a heavy-model download job is active. Pause waits at safe chunk boundaries and preserves the current file; Resume continues from the saved offset.

## Resilient automatic model acquisition

No manual 3B/7B download is part of the normal workflow. For a missing LM Studio target v1.2.9 executes this bounded chain:

```text
LOCAL CATALOG
  ↓ missing
LM STUDIO REST DOWNLOAD
  ↓ stall/failure
LMS GET · explicit https://huggingface.co/...@q4_k_m
  ↓ failure
RESUMABLE DIRECT GGUF DOWNLOAD
  ↓
LMS IMPORT --user-repo ... --yes
  ↓
LOCAL CATALOG VERIFICATION
```

Native LM Studio progress is sampled and logged at a bounded cadence. No byte progress for four minutes triggers fallback; the native phase is capped at fifteen minutes even if it crawls slowly. The direct fallback persists partial bytes under LocalAppData and resumes with HTTP Range requests when supported. Final size is checked against the known Q4_K_M target size before import.

The target-PC v1.2.8 run proved why this distinction matters: 3B remained at 22/1840 MB until the old two-hour timeout; 7B reached 50/4466 MB and then the native job failed. The old bare repository fallback then failed artifact resolution. Those outcomes are acquisition failures, **not evidence that the GPU/RAM cannot run 3B or 7B**.

## Autonomous heavy-model lifecycle

After acquisition succeeds the application performs: disk guard → memory estimate → unload previous models → load with requested GPU offload `max`, fixed context and TTL → provider preflight → frozen 4-task CORE benchmark → unload → resource-scope finalization.

If a smaller LM Studio step reaches a demonstrated hard hardware/memory limit, larger LM Studio steps are marked `SKIPPED_BY_LOWER_LIMIT` rather than deliberately pressuring the host.

## Result semantics

Capacity status and model quality are separate dimensions.

- `SUPPORTED`: operationally stable under current policy.
- `SUPPORTED_DEGRADED`: completed, but latency or resource pressure crossed the warning policy.
- `HARDWARE_LIMIT`: memory/disk/resource estimator or load proves the step is outside the safe envelope.
- `DOWNLOAD_FAIL`: the model could not be acquired/verified, so hardware capability was **not measured**.
- `RESOURCE_GUARD_ABORT`: live critical resource guard requested a bounded stop.
- `RESOURCE_LEAK_SUSPECTED`: workload ended but release verification failed.
- `RUNTIME_FAIL`: provider/runtime/infrastructure failed after acquisition for a reason that is not a demonstrated hardware limit.
- `SKIPPED_BY_LOWER_LIMIT`: a smaller model already proved the larger step should not be attempted.
- `QUALITY_OK` / `MODEL_DEGRADED`: separate benchmark-quality labels.

## Sweet Spot

After cleanly supported targets finish, a frozen policy combines quality, speed and RAM pressure into an **operational** score. The report also names best-quality and best-speed targets separately.

If any required target is `DOWNLOAD_FAIL`, `RUNTIME_FAIL`, `RESOURCE_GUARD_ABORT`, `RESOURCE_LEAK_SUSPECTED` or `STOPPED`, selection is `INCOMPLETE`. The UI may display the highest-scoring completed model, but labels it **PROVISIONAL / LADDER INCOMPLETE** and lists unmeasured candidates. It is not a final champion verdict.

This remains a pre-stage for model selection; it is not a substitute for the full comparable repeated Level 6 benchmark.

## Evidence and logs

Each run automatically creates:

```text
capacity-labs/<capacity-run-id>/
  capacity.json
  events.jsonl
  REPORT.md
  targets/
    01-....json
    ...
```

Runtime download jobs preserve method/fallback/progress events automatically. Normal benchmark and resource scopes remain alongside the capacity run. No Export button is required.


## v1.2.11 transport hardening

The target PC reproduced `WinError 10054` during a direct Hugging Face stream. Heavy-model provisioning now uses two independent resumable transports before falling back to LM Studio acquisition: (1) `curl.exe` with `-C -`, retry-all-errors and HTTP/1.1; (2) 8 MiB Range chunks with per-chunk retries. A reset therefore retries only the current transport/chunk instead of restarting the full GGUF.

## v1.2.10 urgent target-PC fix

Heavy candidates run first: **3B → 7B → 135M → Ollama 1.5B → LM Studio 1.5B**.
For missing 3B/7B, the first acquisition path is the project's resumable direct Hugging Face GGUF downloader followed by unattended `lms import`. LM Studio native download is a short, final fallback only. Each heavy target receives its own resource estimate; a 3B hardware limit does not silently skip the 7B receipt.

## v1.2.11 fast-start provisioning

The target PC also exposed a separate UX/performance defect: starting Capacity Lab could spend roughly five minutes in resource preparation before the first heavy-model download was visible. That work was unnecessary for acquisition. v1.2.11 dispatches 3B/7B acquisition before full resource telemetry and provider isolation, then performs the authoritative resource guard immediately before estimate/load. Provider isolation reuses the precheck snapshot and avoids duplicate full Windows telemetry captures. `capacity.json` records `timing.first_download_dispatch_ms`.

The download transport is now two-stage: Windows `curl.exe` with resume/HTTP/1.1/retry plus a 60-second no-progress fuse, followed by short independent HTTP Range chunks. A broken connection therefore cannot consume several hidden minutes before failover.


## v1.2.13 import recovery

A verified GGUF and a model registered in LM Studio are now distinct states. The Capacity Lab shows `IMPORT` after SHA-256 verification. Direct catalog hard-link registration is attempted first under LM Studio's documented `publisher/repo/file.gguf` structure. If it is not discovered, `lms import --hard-link` is a 20-second bounded fallback with heartbeat every two seconds. The LocalAppData cache remains intact in both paths. Import errors are classified as `IMPORT_FAIL`, never `DOWNLOAD_FAIL` or `HARDWARE_LIMIT`.

### Import forensics

Verified heavy-model registration writes a dedicated `runtime/lmstudio-imports/<job>.jsonl` trace with source SHA/bytes, resolved model roots, target link, catalog probe row counts, heartbeat/timeout and final model key. Capacity UI polls every 500 ms while the import phase is active.

## v1.2.21 engine-log interpretation

Controlled STRICT probes disable llama.cpp auto-fit because the GPU layer count is intentionally fixed by the experiment. Vulkan pinned-memory `ErrorOutOfDeviceMemory` is recorded as resource pressure. Windows `0xC0000409` without a preceding explicit allocator error is recorded separately as an engine fast-fail. Memory Tuned is a strict, reproducible profile rather than a managed LM Studio AUTO load.
