# v1.2.25

- Added **14B Three-Quant Capacity Matrix** for official Qwen2.5-Coder-14B-Instruct GGUF `Q2_K`, `Q3_K_M`, and `Q4_K_M`.
- Pinned exact filename, byte size, SHA-256 and source revision for every 14B artifact.
- Added per-quant STRICT ladders `0/1/2/5/12/24/36 GPU layers` at ctx1024 plus `12 layers / ctx512` recovery.
- 14B now uses the proven heavy-model acquire/reuse + direct STRICT dynamic-port benchmark path; it cannot fall back to the old managed LM Studio preparation branch.
- Added `14b_three_quant` and `full_capacity` run plans. Main 14B plan executes Q2 → Q3 → Q4 → 3B control; FULL executes proven 7B → all three 14B quants → 3B → references.
- Added separate 14B hardware-envelope summaries per quant and persisted successful 14B STRICT profiles for Local Model Chat.
- Added detailed 14B UI zones with requested/observed config, acquisition, health, quality, latency, RAM/GPU, cleanup and failure class.
- Added Local Model Chat 14B presets and disabled both Capacity start buttons while a run is active.
- Fixed terminal measured failures (for example Vulkan OOM) so they do not incorrectly keep the ladder `INCOMPLETE`.

# v1.2.24

- Fixed Direct STRICT benchmark routing: HEALTHY dynamic llama.cpp endpoints no longer run the managed LM Studio `model_not_visible` preflight.
- Added direct `/health` + `/v1/models` preflight and benchmark model-id resolution on the exact probe port.
- Preserved direct-strict runtime labeling through benchmark evidence.
- Replaced giant native stderr cards with compact failure summaries; raw engine output remains in the referenced forensic log.

# v1.2.23

- Stable dynamic-port Capacity lifecycle, quality-gated selection, Capacity→Chat integration, live Pyramid evidence.

# v1.2.23

- Added **15 Local Model Chat**: persistent Direct AI Chat against the same bundled Vulkan llama.cpp runtime used by STRICT Capacity Lab profiles.
- Added visible load controls for model, GPU layers, context, batch/uBatch, parallel, threads, Flash Attention, KV placement, mlock, fit and dedicated port.
- Added 7B presets for 1/2/3/7/14/21 GPU layers plus memory-tuned and 0-layer control.
- Added generation controls, system prompt, multi-turn history, clear/new-chat and explicit model stop.
- Chat uses port 12345 by default and does not stop the normal LM Studio managed server on :1234.
- Direct llama.cpp runtime now supports caller-scoped alias cleanup so `chat-*` and `capacity-*` processes do not kill each other.

# v1.2.21

- Strict llama.cpp probes now force `--fit off` and use `--no-ui`.
- Added explicit direct-engine failure classes, including Vulkan device OOM vs generic 0xC0000409 fast-fail.
- Reworked Memory Tuned into a reproducible strict 14-layer / ctx1024 / batch64-32 / KV-RAM profile.
- Best-quality ties now prefer lower latency instead of target order.

## 1.2.21 — 2026-08-17

- Removed the arbitrary RAM preflight stop from Capacity Lab: no 512 MB minimum and no 95% RAM hard gate.
- RAM/pagefile pressure is telemetry-only; a model that reaches HEALTHY is allowed to proceed to the benchmark.
- Legacy LocalAppData resource policies are migrated to `ram_min_available_mb=0`, `pagefile_min_free_mb=0`, and non-blocking RAM/pagefile mode.
- Disk remains telemetry-only for cached model loads; concrete free-byte checks remain only for new downloads.
- Preserves v1.2.19 STRICT 7B layer-offload profiles and 3B control baseline.

## 1.2.19 — 2026-08-17
- Replaced misleading LM Studio-managed low-GPU ratio probes with deterministic strict layer-offload probes using the bundled Vulkan llama.cpp runtime.
- 1/2/3/7/14/21 GPU layers for ~2/5/10/25/50/75%; KV→RAM, parallel=1, batch 128/64, NO mlock.
- UI now distinguishes layer offload from GPU utilization and reports process GPU engine peak separately.
- Strict profiles skip the non-representative LM Studio CLI estimate and benchmark directly through the strict OpenAI-compatible server.
- Strict capacity processes are alias-scoped and stopped before restoring LM Studio managed server state.

## 1.2.18 — 2026-08-17
- Removed disk free-percentage from workload blocking. A cached/verified model can no longer fail Capacity preflight merely because a large Windows volume is near 5% free.
- Disk status is telemetry-only for model execution; new downloads keep a byte-accurate expected-file-size + reserve guard.
- Resource Supervisor UI no longer advertises a 5% disk requirement.
- Added regressions for the observed 23.4 GiB / ~5% target-PC case and for genuine insufficient-download-space blocking.

## 1.2.17 — 2026-08-17
- Reordered the real 7B Capacity Lab execution from low to high offload: 2% → 5% → 10% → 25% → 50% → 75% → AUTO → MAX.
- Reordered UI zones to match backend execution exactly; 3B remains after all 7B modes.
- Preserved v1.2.16 process-scoped GPU attribution, streamed load progress, observed runtime config, and HTTP error-body diagnostics.

## 1.2.16 — 2026-08-17
- Fixed Capacity GPU attribution: model GPU memory is now scoped to live `llama-server` PIDs; host/stale GPU counters are reported separately.
- Captures observed llama-server load config (`n_gpu_layers`, ctx, batch, Flash, KV policy, runtime) even when HEALTHY is never reached.
- Streams `lms load` and persists maximum real load percentage plus command PID on failure.
- Preserves LM Studio REST HTTP error bodies for memory-tuned diagnostics.
- Includes forced stage/end snapshots in scope peaks/observations.
- Fixed Windows PowerShell telemetry payload so collected per-process performance and TCP data is actually returned to Python.
- Corrected GPU OFF semantics to GPU-layer-off control; KV/cache policy is reported independently from observed runtime config.
- Capacity UI separates MODEL GPU PEAK from HOST GPU Δ and marks LOW invariant estimates NON-COMPARATIVE.
- Added regression tests for PID-scoped GPU accounting, observed llama config parsing, and HTTP 500 body retention.

## 1.2.15 — 2026-08-16

- Fixes target-PC AUTO mode: automatic LM Studio GPU placement now omits `--gpu` instead of passing the invalid literal `--gpu auto`.
- Expands the 7B-first matrix to eleven profiles before 3B control: AUTO, MAX, 75%, 50%, 25%, 10%, 5%, 2%, GPU OFF, 50%/ctx1024, and MEMORY TUNED AUTO/ctx1024.
- Fixes the Windows `capacity.json` persistence race (`PermissionError` / `WinError 5`): telemetry file-lock failures are isolated from model/runtime verdicts and surfaced as persistence warnings.
- Adds live in-memory Capacity records so UI/status progression does not depend on a successful atomic JSON rename on every telemetry update.
- Records failed-load lifetime and initialization diagnostics, including command-start state, healthy state and parsed native engine exit code/instance.
- Marks LOW-confidence LM Studio estimates that are identical across differing offload ratios as non-ratio-sensitive; they are no longer presented as precise partial-GPU predictions.
- Adds explicit low-GPU and CPU-control UI zones plus per-profile GPU memory peak and estimate-confidence display.
- Keeps verified 7B acquisition/model-key reuse, cleanup boundaries, 3B control and later reference baselines intact.

## 1.2.14 — 2026-08-16

- Hardware Capacity Lab is now **7B-first**; 3B runs only after the full 7B recovery stage.
- Adds seven independent 7B profiles: AUTO, MAX, 75%, 50%, 25%, reduced-context 50%/1024, and MEMORY TUNED AUTO/1024 with Flash Attention, eval batch 128 and KV cache in RAM.
- Reuses the resolved/verified 7B model key across profiles; no repeated multi-GB download/import inside one Capacity run.
- Persists requested vs actual LM Studio load configuration separately.
- Adds `SUPPORTED_AUTO_GPU`, `SUPPORTED_FULL_GPU`, `SUPPORTED_PARTIAL_GPU`, `SUPPORTED_CPU_HEAVY`, `LOAD_FAILED_RESOURCE_PRESSURE`, and `ENGINE_LOAD_CRASH`.
- Capacity UI now has separate 7B Recovery / 3B Control / Reference Baseline areas.
- Keeps v1.2.13 verified-cache, resilient transfer, Pause/Resume and cleanup behavior intact.

## 1.2.13 — 2026-08-16

- Verified 3B/7B GGUF cache is now treated as acquisition-complete; import/registration is a separate visible phase.
- Eliminates `lms import` from the heavy-model fast path: verified 3B/7B GGUFs are hard-linked directly into an isolated LM Studio catalog namespace; CLI import is only a 15-second fallback with 2-second heartbeat.
- Uses LM Studio's documented publisher/repo/file model layout with a direct NTFS hard link first under `ai-effectiveness-lab/<repo>`, avoiding collisions with stale native download jobs; the authoritative LocalAppData GGUF is never moved.
- The experimental `lms import --hard-link` command is only a short bounded fallback if direct catalog registration is not discovered.
- Heavy-model direct acquisition no longer launches LM Studio native fallback jobs, preventing stale duplicate download tasks after a verified GGUF already exists.
- Adds `IMPORT_FAIL` taxonomy, dedicated `runtime/lmstudio-imports/<job>.jsonl` forensic traces, detailed catalog-link/discovery events, and faster 500 ms Capacity UI polling.
- Adds target-PC evidence that the 3B artifact is SHA-256 verified at 1,929,903,072 bytes while LM Studio registration remained the failing stage in v1.2.12.

## 1.2.12 — 2026-08-16
- Fixed target-PC 3B false `DOWNLOAD_FAIL`: the completed local GGUF digest matched the current LM Studio Community artifact, while v1.2.11 carried a stale SHA-256 pin.
- Pinned 3B/7B heavy artifacts to immutable Hugging Face revisions and current SHA-256 values.
- Added cache-first acquisition: verified local GGUF skips all network paths and proceeds directly to unattended LM Studio import.
- Added cached `.verified.json` hash receipts keyed by bytes + mtime to avoid re-hashing unchanged multi-GB files.
- A verified GGUF is never re-downloaded because LM Studio import failed; import is retried in place and the cache is preserved.
- Range chunks remain primary; curl is fallback only and legacy-unsupported `--tcp-keepalive` is removed.
- Added Capacity Lab Pause / Resume download control with safe chunk-boundary pausing and persisted partial bytes.
- Transient network/reset/read failures now retry indefinitely with bounded backoff and resume from the exact saved byte offset until the user pauses/stops or the artifact completes.
- Capacity Stop cancels the active download cooperatively without deleting the partial GGUF; the next run resumes it.
- Heavy-first order remains 3B → 7B → 135M → Ollama 1.5B → LM Studio 1.5B.

## 1.2.11 — 2026-08-16
- FAST START: 3B/7B download is dispatched before heavy Windows resource snapshots/provider isolation.
- Capacity isolation reuses one precheck snapshot instead of repeated WMI captures; first-download latency is recorded.
- Windows curl resume gets low-speed detection and a 60-second no-progress failover to Range chunks.

- Fixed target-PC Hugging Face `WinError 10054` large-file transport failure.
- Added Windows `curl.exe` resume/retry/HTTP1.1 as the primary heavy-GGUF transport.
- Added independent 8 MiB HTTP Range chunk fallback with per-chunk retries.
- Preserve partial downloads across runs and keep SHA-256 verification mandatory.
- Delete a complete-but-corrupt GGUF before rebuilding it, preventing poisoned EOF resume.
- Heavy-first Capacity order remains 3B → 7B → 135M → Ollama 1.5B → LM Studio 1.5B.

## 1.2.10 — 2026-08-16
- Heavy candidates 3B/7B moved to the front of Capacity Lab.
- Direct resumable Hugging Face GGUF acquisition is now the first path for 3B/7B.
- LM Studio native download demoted to a short last fallback after repeated target-PC stalls.
- 7B receives an independent hardware estimate even if 3B reaches a safe hardware limit.

# Changelog

## 1.2.9 — 2026-08-16

- Fixed the real target-PC Capacity Lab acquisition regression from v1.2.8: 3B stalled at 22/1840 MB for about two hours and 7B reached 50/4466 MB before the LM Studio native job failed; neither model reached memory estimate or inference.
- Replaced the old ambiguous bare-repository `lms get` fallback with an explicit Hugging Face URL plus quantization.
- Added bounded LM Studio native-download behavior: four-minute no-progress stall guard, fifteen-minute native phase cap, throttled progress logs and transfer-rate reporting.
- Added a third automatic fallback: resumable direct GGUF download into LocalAppData followed by unattended `lms import --user-repo ... --yes`.
- Added `DOWNLOAD_FAIL` as a first-class Capacity status. Download/acquisition failure is no longer mislabeled `RUNTIME_FAIL` or `HARDWARE_LIMIT`.
- Sweet Spot is now `PROVISIONAL / LADDER INCOMPLETE` whenever any required candidate was not measured; unmeasured targets are listed explicitly.
- Added exact Q4_K_M filenames and target-size guards for Qwen2.5-Coder 3B/7B.
- Main project now requires Local Transformers Hot Server v1.0.2+, avoiding the known v1.0.1 Windows launcher/runtime PID regression.
- Added append-only target-PC evidence for the clean v1.2.8 3×3 PASS and for the heavy-model acquisition failure, plus v1.2.9 build acceptance evidence.
- 3B/7B support is intentionally **not claimed** until a fresh target-PC Capacity Lab reaches estimate/load/inference.

## 1.2.8 — 2026-08-16

- Fixed v1.2.7 target-PC regression where Resource Supervisor stopped the LM Studio Local Server during provider isolation.
- LM Studio is now managed as HOT/READY infrastructure: cleanup unloads models only, verifies `lms ps --json`, and auto-recovers port 1234 if it drops.
- Removed routine LM Studio server-stop control from the runtime UI; transient recovery is shown as `RECOVERING`.
- Hardened Local Transformers result cardinality: missing results become per-task `HARNESS_ERROR`, never `MODEL_DEGRADED`.
- Release Matrix now treats incomplete task traces as `infra_fail` and blocks PASS even when explicit HARNESS counters are zero.
- Added sanitized target-PC regression receipts plus v1.2.8 build-acceptance evidence.
- Requires companion Local Transformers Hot Server v1.0.1 for worker-generation IPC isolation and bounded auto-recovery.
- Main app now rejects Hot Server versions older than v1.0.1 for release runs, preventing accidental reuse of the stale v1.0.0 IPC protocol.

## 1.2.7 — 2026-08-15

- Added **Hardware Capacity Lab**: an autonomous 5-step ladder from SmolLM2 135M through Qwen2.5-Coder 7B with strict sequential lifecycle and machine-capacity classification.
- LM Studio ladder targets 1.5B/3B/7B are discovered/downloaded automatically; heavy targets use Q4_K_M, memory estimate, `GPU=max`, bounded context and TTL, then verified cleanup.
- Added `SUPPORTED`, `SUPPORTED_DEGRADED`, `HARDWARE_LIMIT`, `RUNTIME_FAIL`, `RESOURCE_GUARD_ABORT`, `RESOURCE_LEAK_SUSPECTED` and lower-limit skip semantics; model quality remains a separate `QUALITY_OK` / `MODEL_DEGRADED` dimension.
- Added operational Sweet Spot selection using frozen quality/speed/resource weights, while explicitly preserving the Level 6 claim boundary.
- Added Matrix **Timing 2.0**: start/finish/total/preflight/active-cell/generation/evaluation/cleanup/overhead timings plus per-cell phase timing in UI and reports.
- Hardened Local Transformers HTTP failure attribution: one trace is preserved per requested task, HTTP/server failures become `HARNESS_ERROR`, and a correlation id flows benchmark → provider → Hot Server request → evidence.
- Added automatic credential-like redaction for persisted process command lines while retaining resource-owner attribution.
- Capacity artifacts are written automatically under session `capacity-labs/`; no manual export/download ritual is required.
- Fixed GitHub CI package import setup (`pip install -e .`) and added JS syntax validation.
- Added v1.2.7 build evidence and regression coverage; target-PC Level 5 revalidation remains intentionally open until a fresh real run has HARNESS_ERROR=0 and verified cleanup.

## 1.2.6 — 2026-08-15

- Split Local Transformers into separate **52 · Local Transformers Hot Server** on `127.0.0.1:8152`; the main project now talks to it only over HTTP.
- `SERVER READY`, `RUNTIME VERIFIED`, `WORKER RUNNING/STOPPED`, and `MODEL LOADED/UNLOADED` are independent states; unloading SmolLM2 no longer turns provider readiness into `NOT READY`.
- Removed heavy torch/transformers imports from normal `/api/ai/status` polling in project 51.
- Matrix/resource lifecycle for Local Transformers uses `/api/model/unload`; project 51 no longer kills arbitrary Python processes.
- Fixed the target-PC v1.2.5 3×3 preflight crash: `provider_status` is imported inside `matrix_preflight`.

## 1.2.5 — 2026-08-15

- Fixed a real target-PC 3×3 start failure found in v1.2.4 logs. The button did click twice, but synchronous preflight took 35–37 seconds and returned HTTP 400.
- Resource disk guardrails now block only workload-relevant volumes (project/runtime/log/cache/temp/model storage). Unrelated OEM/recovery volumes remain in forensics but cannot block AI workloads.
- Matrix start now returns immediately in `PREPARING` state; slow preflight runs in the background and remains visible in the Matrix panel.
- Matrix preflight reuses one host/resource snapshot for all three providers instead of repeating expensive Windows probes three times.
- If the explicitly selected Ollama model is missing, Matrix automatically starts the managed `ollama_pull` runtime job, exposes its progress, re-runs preflight and then continues.
- Remaining preflight blockers are persisted as `BLOCKED` with provider/model-specific reasons; they no longer disappear in a short toast.
- Resource Supervisor UI reports free space for workload-protected volumes instead of the minimum across unrelated volumes.
- Added target-PC v1.2.4 finding evidence and automated v1.2.5 preflight regression evidence.

## 1.2.4 — 2026-08-15

- Added always-on Resource Supervisor & Forensics for CPU/RAM/pagefile/GPU/disk/network/process/sensor telemetry.
- Added PID-attributed AI-process CPU/RAM/disk/GPU counters and TCP connection ownership; unavailable per-process network byte rates are not fabricated.
- Added temperature/power/fan probes through LibreHardwareMonitor/OpenHardwareMonitor with ACPI fallback and explicit `UNAVAILABLE` semantics.
- Added resource preflight and provider isolation before benchmark/matrix workloads.
- Added verified cleanup after each benchmark/provider row and guaranteed final cleanup in `finally` paths.
- Added Local Transformers worker heartbeat/progress and bounded generation timeout.
- Reuse verified shared DirectML runtimes instead of repeatedly reinstalling them; successful runtime probes are cached for a bounded period.
- Fixed Windows matrix/state persistence using unique temp files + `os.replace()` + bounded retry.
- Added `14 Resource Supervisor` UI and automatic resource logs under every session.

## 1.2.3 — 2026-08-15

- Hardened evaluator with `CONTRACT_VIOLATION`, target-function-only extraction and non-mutation checks.
- Reopened Level 5 for revalidation after target-PC evaluator findings.
- Added sequential 3×3 Release Matrix with CORE / CONTRACT / HARD suites and automatic matrix logging.
- Added Pyramid → Acceptance Center evidence navigation.



## 1.2.2 — 2026-08-15

- Deep structured logging across application, HTTP, UI, runtime, benchmark, experiments, datasets and errors.
- Full benchmark artifacts: exact prompts, raw responses, generated Python, per-task hidden-test diagnostics, statistics and runtime metadata.
- Runtime commands persist stdout/stderr and job receipts.
- Added `12 Logs & Handoff` with logging-completeness counters.
- Added one-click self-contained Handoff ZIP with SHA-256 manifest.
- Handoff snapshots current health/runtime/dashboard/bias/monitoring/acceptance/maturity state.

## 1.2.1 — 2026-08-14
- Added `10 Acceptance Center` with strict evidence-backed closure gates.
- Added `11 Pyramid & Guide` as a separate 1–8 roadmap with detailed per-level descriptions.
- Added append-only `evidence/` bundled into the release ZIP.
- Added SHA-256 verification for every indexed proof artifact.
- Added `/api/acceptance`, `/api/evidence/index` and safe `/evidence/...` links.
- Added embedded target-PC receipts/screenshots for runtime and the real Qwen benchmark.
- Added machine-readable acceptance reports for observability, statistics and evaluator quality.
- Formal next gate is Level 6 · Model Comparison & Selection.

## 1.2.0 — 2026-08-14
- Moved runtime install/start/pull/stop/repair actions into provider cards in the web UI.
- Added runtime background jobs, progress, timestamps and persistent runtime-control event history.
- Added first maturity roadmap surface.
- Removed project `.cmd` workflow from the release.

## 1.1.1 — 2026-08-14
- Fixed evaluator measurement bias: safe `ast.Lambda` is no longer blocked.
- Added explicit PASS/TEST_FAIL/SAFETY_BLOCK/PARSE_FAIL/TIMEOUT/MODEL_FAIL/HARNESS_ERROR taxonomy.
- Added generated-code and hidden-test diagnostics UI without leaking hidden answers.
- Corrected Ollama/LM Studio backend provenance and added best-effort Ollama runtime metadata.
- Replaced independent prompt A/B statistics with task-paired bootstrap + sign-flip permutation.
- Made the 12-task full suite the default and added regression coverage.

## 1.1.0 — 2026-08-14
- Added real local LLM coding benchmark with Transformers/DirectML, Ollama and LM Studio providers.
- Added safe generated-code evaluation, hidden unit tests and real execution traces.
- Added A/B prompt-profile evaluation and persisted benchmark reports.
- Added real human control-vs-AI CSV import.
- Added explicit data-source provenance across the UI.

## 1.0.0 — 2026-08-14
- Initial experiment/statistics/YQL research lab.
