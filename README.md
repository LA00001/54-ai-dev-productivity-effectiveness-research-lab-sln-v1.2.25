# 54 — AI Dev Productivity Effectiveness Research Lab v1.2.25


> **v1.2.25 14B Three-Quant Capacity Matrix:** Hardware Capacity Lab умеет автоматически скачать, SHA-256 проверить и отдельно исследовать три официальные Qwen2.5-Coder-14B GGUF: `Q2_K`, `Q3_K_M`, `Q4_K_M`. Каждый GGUF скачивается один раз и затем переиспользуется в STRICT ladder `0 → 1 → 2 → 5 → 12 → 24 → 36 GPU layers` плюс отдельный `ctx512` recovery. Основной 14B-план идёт `Q2_K → Q3_K_M → Q4_K_M → 3B CONTROL`; FULL-план сохраняет доказанный 7B-контур перед 14B.

## v1.2.25 — 14B Three-Quant Capacity Matrix

- Official source: `Qwen/Qwen2.5-Coder-14B-Instruct-GGUF`.
- `Q2_K`: 5,770,497,408 bytes · pinned SHA-256 `4542a8bb…3176`.
- `Q3_K_M`: 7,339,203,968 bytes · pinned SHA-256 `93b69ebf…4640`.
- `Q4_K_M`: 8,988,110,272 bytes · pinned SHA-256 `c1e65973…d940`.
- Every quant gets its own detailed UI zone with DOWNLOAD / VERIFY+REGISTER / STRICT LOAD / HEALTH / CORE BENCHMARK / CLEANUP, requested vs observed config, RAM/GPU, latency, quality and failure class.
- 14B STRICT uses dynamic loopback ports, KV→RAM, parallel=1, no mlock, fit off, main ctx1024 + recovery ctx512.
- No arbitrary disk percentage/reserve is added for these three pinned files: the acquisition guard compares exact expected model bytes against actually free bytes.

### Retained v1.2.24 direct routing

Новая вкладка **15 Local Model Chat** переносит удобный Direct AI Chat из Enterprise Sales AI Agent Platform в текущую исследовательскую лабораторию, но привязывает его к воспроизводимому STRICT runtime Capacity Lab. По умолчанию доступен доказанный профиль Qwen2.5-Coder 7B: 14 GPU layers, ctx 2048, KV→RAM, batch 128/64, parallel 1. Чат запускается на отдельном порту `12345`, не обязан останавливать обычный LM Studio server `:1234`, сохраняет историю и не выгружает модель после каждого сообщения.

Это RAW inference surface: ответы не считаются benchmark evidence автоматически. Для качества и reliability остаются REAL AI Benchmark / Capacity Lab.

> **v1.2.21 RAM telemetry-only correction:** cached/verified model loads are no longer stopped by arbitrary 512 MB / 95% project RAM thresholds.

## v1.2.21 — no RAM headroom gate in Capacity Lab

The target-PC v1.2.19 STRICT 7B probe reached **LOAD PROGRESS 100% and INIT RESULT HEALTHY** with one GPU layer, then the application incorrectly reclassified the attempt as `LOAD_FAILED_RESOURCE_PRESSURE` solely because RAM was `95.6%` and only `347 MB` remained. That was a project guard failure, not a model-load failure.

v1.2.21 removes that artificial stop condition. RAM and pagefile remain fully measured in telemetry/receipts, but `ram_min_available_mb=0` and pagefile minimums are `0`; high RAM pressure is a warning only. A model that becomes HEALTHY proceeds to the frozen benchmark and is allowed to succeed or fail based on the real runtime/OS behavior.

Disk percentage remains non-blocking for cached model loads. Exact free-byte checks remain only for downloading a genuinely missing model. Thermal critical telemetry remains independent.

## v1.2.19 — STRICT layer-offload profiles

The target-PC v1.2.18 evidence proved that `--gpu 0.02` was translated to one GPU layer, but LM Studio simultaneously launched the model with `KV GPU`, `batch 2048`, `ubatch 512`, `parallel 4` and `mlock`, driving RAM to 98.2%. Therefore `2%` was never a 2% GPU-utilization cap and was not a genuinely low-memory profile.

v1.2.19 fixes the experiment itself. The explicit 7B ladder uses the **same LM Studio bundled Vulkan llama.cpp runtime and the same verified GGUF**, but starts it directly with deterministic settings: exact `--n-gpu-layers`, `--no-kv-offload`, `--parallel 1`, `--batch-size 128`, `--ubatch-size 64`, no `--mlock`, and explicit context. Mappings are `1/2/3/7/14/21` GPU layers for the approximate 2/5/10/25/50/75% layer-offload probes.

**Important:** layer-offload percentage is not a GPU utilization limiter. A single offloaded layer may still make the GPU engine report 100% while that layer computes. The lab shows layer count, GPU engine peak and GPU memory separately and never labels the layer ratio as utilization.

AUTO and MAX remain LM Studio-managed comparison probes. The 3B GPU MAX control remains unchanged.

## v1.2.18 — disk is not a workload blocker

Capacity Lab does not use free-disk percentage as a cached-model load gate. Missing-model downloads use an absolute-byte `expected size + reserve` check.

## v1.2.17 — low-to-high 7B ladder

Execution order remains low-to-high before AUTO/MAX and then 3B control.

## v1.2.16 — 7B forensic attribution fix

v1.2.16 keeps the 7B-first Recovery Matrix and the proven 3B control, but fixes the measurement path exposed by the target-PC v1.2.15 run. The old `GPU mem peak` value could include unrelated or stale Windows `GPU Process Memory` PIDs; it is no longer presented as model memory. Capacity scopes now keep **process-scoped llama-server GPU memory** separately from **host GPU counter memory/delta**, and the UI explicitly reports `N/A · PID counter unmatched` rather than fabricating a per-model number when Windows cannot match the live llama-server PID.

The actual `llama-server` command line is now captured as forensic load evidence even when the model never becomes healthy. Cards can therefore show observed `--n-gpu-layers`, context, batch/ubatch, Flash Attention, KV-offload policy and llama.cpp runtime instead of relying on a LOW-confidence estimate. This also corrects the old `GPU OFF = pure CPU/RAM` assumption: the control means **GPU layers off**; KV/cache behavior is whatever the observed runtime configuration says.

`lms load` is streamed instead of buffered until exit, so the maximum real CLI load progress is retained on failures (for example a 90–92% near-load is distinguishable from an immediate failure). Native exit codes are shown in decimal and hexadecimal. LM Studio REST HTTP failures retain their response body, which is essential for diagnosing the memory-tuned profile.

Resource Supervisor fixes two additional telemetry defects: forced stage/end snapshots now contribute to scope peaks/observations, and the Windows PowerShell probe now actually returns the per-process performance/TCP data it was already collecting.

## v1.2.15 — 7B-first Adaptive Recovery Matrix

Hardware Capacity Lab now starts with **Qwen2.5-Coder 7B Q4_K_M**, not 3B. The same verified GGUF/model key is resolved once and then reused across eleven independent 7B load profiles; every profile receives its own `ESTIMATE → LOAD → BENCHMARK → CLEANUP` receipt. A failed profile does not stop the remaining recovery modes.

7B profile order:

1. `AUTO BALANCED · ctx 2048` — automatic placement by LM Studio; the project deliberately omits the `--gpu` flag.
2. `GPU MAX · ctx 2048` (pressure probe)
3. `GPU 75% · ctx 2048`
4. `GPU 50% · ctx 2048`
5. `GPU 25% · ctx 2048`
6. `GPU 10% · ctx 2048`
7. `GPU 5% · ctx 2048`
8. `GPU 2% · ctx 2048`
9. `GPU layers OFF · ctx 2048` (layer-offload control; KV policy observed separately)
10. `GPU 50% · ctx 1024` (reduced-context recovery)
11. `MEMORY TUNED · AUTO · ctx 1024 · eval batch 128 · Flash Attention ON · KV cache in RAM`

Only after the full 7B zone completes does **Qwen2.5-Coder 3B Q4_K_M / GPU MAX** run as the control baseline. SmolLM2, Ollama 1.5B and LM Studio 1.5B remain later reference baselines.

The UI groups these as separate visual stages and records requested load settings separately from the actual load configuration returned by LM Studio/`lms ps`. New classifications distinguish full/partial/auto GPU support, native engine load crashes and resource-pressure failures.

v1.2.15 also hardens two defects reproduced on the target PC: a Windows file-lock while rotating `capacity.json` is now treated as a deferred telemetry persistence warning rather than a model/runtime failure, and LOW-confidence LM Studio estimates that remain numerically identical across different partial-GPU ratios are explicitly marked as non-ratio-sensitive instead of being presented as precise per-profile GPU predictions. Failed loads retain process-start/init/elapsed/engine-exit diagnostics, so a two-minute initialization attempt is distinguishable from an immediate command failure.

Target-PC evidence that motivated this release: 7B Q4_K_M was already SHA-256 verified; `GPU MAX / ctx 2048` estimated about **4.36 GiB GPU memory** and `llama-server` exited before healthy. That single MAX failure is therefore treated as one profile result, not as proof that all 7B configurations are unsupported.

## Core rule of v1.2.9

A level is not complete because a badge says so.

```text
CLOSED
= declared VALIDATED
+ at least one proof file inside project/evidence/
+ file exists
+ SHA-256 matches evidence/index.json
```

If evidence is missing or modified, Acceptance Center will not treat that level as closed.

All accepted evidence is **append-only across future builds**: the next ZIP must carry previous evidence forward and add new receipts instead of silently deleting old proof.


## v1.2.13 verified GGUF import recovery

Target-PC evidence now proves the 3B cache file is complete and SHA-256 verified at **1,929,903,072 bytes**. The remaining failure was LM Studio registration: older builds could leave native download jobs queued while `lms import` sat for minutes and the model never appeared in **Your Models**. v1.2.13 therefore treats acquisition and registration as separate states: `VERIFIED_CACHE → IMPORT FAST → DISCOVERY → ESTIMATE → GPU MAX`.

For heavy 3B/7B candidates the verified LocalAppData cache is authoritative. Registration now creates an NTFS hard link directly in LM Studio's documented `publisher/repo/file.gguf` layout under an isolated `ai-effectiveness-lab/<repo>` namespace, avoiding collisions with historical native LM Studio download jobs. A short 15-second `lms import --hard-link` attempt exists only as a bounded fallback. Capacity status refreshes every 500 ms and import/catalog heartbeat events are written to both `runtime/events.jsonl` and `runtime/lmstudio-imports/<job>.jsonl`.

Import no longer waits silently. The project first creates a direct NTFS hard link in LM Studio's documented `publisher/repo/file.gguf` model-directory layout and verifies discovery through LM Studio REST/CLI. This is normally instant on the same C: volume and does not duplicate the multi-gigabyte file. Only if direct registration is not discovered does the project try the experimental `lms import --hard-link` command, bounded to **20 seconds** with heartbeat roughly every two seconds. Import failures are `IMPORT_FAIL`, not `DOWNLOAD_FAIL` and not `HARDWARE_LIMIT`.

Heavy 3B/7B acquisition also no longer creates LM Studio native-download fallback jobs after the project owns the resumable cache. That prevents new stale duplicate jobs from appearing in LM Studio's download queue for files that already exist. Pause/Resume and infinite resumable Range retries remain available while a GGUF is genuinely incomplete.

## v1.2.11 resilient large-file transport

**v1.2.11 FAST START:** Capacity Lab now dispatches the 3B/7B acquisition before expensive Windows WMI/GPU snapshots and provider isolation. The first-download dispatch latency is measured, while full Resource Supervisor safety checks still run before model estimate/load.

Target-PC v1.2.10 exposed `WinError 10054` while downloading the 3B GGUF from Hugging Face. v1.2.11 treats a multi-gigabyte model as a resumable transfer, not one fragile HTTP stream: Windows `curl.exe` is used first with file resume, HTTP/1.1 and retry-all-errors; if that path still cannot finish, the project automatically switches to independent 8 MiB HTTP Range chunks and retries only the failed chunk. Existing bytes are preserved, SHA-256 remains mandatory, and `lms import` stays unattended. The heavy-first order remains **3B → 7B → 135M → Ollama 1.5B → LM Studio 1.5B**.

## v1.2.10 heavy-first direct acquisition

Target-PC v1.2.9 proved that LM Studio 0.4.20 native download could stall at 22/1840 MB. v1.2.10 moves 3B and 7B to the front of the Capacity Lab and sends missing heavy GGUFs directly through the project's resumable Hugging Face downloader first, verifies the pinned SHA-256, then imports them unattended with `lms import`. `lms get` and a tightly bounded native LM Studio download remain fallbacks only.

Capacity order: **3B → 7B → SmolLM2 135M → Ollama Qwen Coder 1.5B → LM Studio Qwen 1.5B**.

## v1.2.9 resilient model-acquisition release

The 3×3 Matrix remains the fast release gate, now with Timing 2.0 (`Started / Finished / Total / Active Cells / Overhead` plus generation/evaluation/cleanup timings). Local Transformers transport/server failures preserve per-task traces and are classified as `HARNESS_ERROR` with a correlation id instead of being mistaken for weak model quality.

**LM Studio is now treated as HOT infrastructure.** Provider switching runs `lms unload --all` to release model memory but does not stop the Local Server. The supervisor verifies loaded-model state separately from API readiness and automatically attempts to recover port 1234 if the service drops. The runtime card shows `RECOVERING` during that bounded self-heal.

**Local Transformers protocol reliability requires Hot Server v1.0.2+.** Empty/short result batches are infrastructure failures, never model-quality results; Matrix PASS additionally requires complete trace cardinality.

A separate **Hardware Capacity Lab** now answers a different question: *what can this machine operate safely?* It runs a sequential 5-target ladder from SmolLM2 135M through Qwen2.5-Coder 7B. LM Studio 3B/7B models are discovered/downloaded automatically, memory-estimated, loaded with requested `GPU=max`, benchmarked, unloaded, and followed by resource-release verification. A smaller `HARDWARE_LIMIT` prevents pointless pressure from larger targets.

**v1.2.9 hardens heavy-model acquisition after a real target-PC v1.2.8 failure.** The app now uses a bounded chain: local catalog → LM Studio REST download → explicit Hugging Face URL via `lms get` → resumable direct GGUF download + automatic `lms import`. Native download no-progress is cut off after four minutes and the native phase is capped at fifteen minutes, so a stalled downloader cannot silently consume hours. `DOWNLOAD_FAIL` is distinct from `HARDWARE_LIMIT`: if 3B/7B never reaches memory estimate/inference, the machine limit has not been measured.

If any required ladder target is unmeasured, the Sweet Spot card is **PROVISIONAL / LADDER INCOMPLETE**. It may show the best completed candidate, but it does not declare a final champion.

Capacity and quality are separate dimensions. `SUPPORTED` / `SUPPORTED_DEGRADED` / `HARDWARE_LIMIT` describe the machine envelope; `QUALITY_OK` / `MODEL_DEGRADED` describe benchmark quality. The operational sweet-spot score is explicitly **not** a Level 6 closure or a causal human-productivity claim.

## Fast start

1. Start the separate `52-local-transformers-hot-server-sln-v1.0.2.sln` if you want Local Transformers/SmolLM2. Keep its controller on `127.0.0.1:8152`.
2. Open `51-ai-dev-productivity-effectiveness-research-lab.sln`.
3. Run `AIToolEffectivenessLab.Launcher`.
4. Browser opens `http://127.0.0.1:8151`.
5. Use `00 REAL AI Benchmark` for real inference.
6. Use `10 Acceptance Center` to see what is formally closed and open the proof files.
7. Use `11 Pyramid & Guide` for the separate 1–8 roadmap and detailed description of every stage.
8. Use `12 Logs & Diagnostics` to inspect automatic logging; no manual export is required for logs to exist.
9. Use `13 3×3 Release Matrix` for the fixed cross-runtime release gate and Timing 2.0.
10. Use `14 Hardware Capacity Lab` to run the 7B-first Recovery Matrix → 3B control → reference baselines with Pause / Resume download.
11. Use `15 Resource Supervisor` to inspect live/recorded CPU/RAM/GPU/disk/network/sensor attribution.

There is no project `.cmd` workflow in the release. Runtime actions are exposed in the UI.

## Evidence classes

The project never mixes these claim types:

- `REAL` — actual provider/model/inference/target-PC result.
- `REAL_CODE_EXECUTION` — real evaluator/sandbox execution.
- `AUTOMATED` — local persistence/contract validation.
- `SYNTHETIC_GROUND_TRUTH` — known-effect validation of statistical mechanics.
- `REAL_HUMAN_DATA_REQUIRED` — synthetic data cannot close this gate.
- `REAL_BUSINESS_DATA_REQUIRED` — what-if ROI cannot close this gate.

## Current acceptance state

| Level | Gate | Current proof |
|---|---|---|
| 1 · AI Runtime Control Plane | **CLOSED · REAL** | Ollama READY + qwen2.5:1.5b target-PC receipt/screenshot |
| 2 · Data & Observability | **CLOSED · AUTOMATED** | persistence/traceability + v1.2.5 Resource Supervisor build evidence; target-PC cleanup/sensors still revalidate in next run |
| 3 · Experiment & Statistics Engine | **CLOSED · SYNTHETIC_GROUND_TRUTH** | bootstrap/permutation/CUPED/SRM/MDE acceptance JSON |
| 4 · Evaluator Quality | **CLOSED · REAL_CODE_EXECUTION** | hardened contract/safety/non-mutation regression evidence |
| 5 · REAL AI Benchmark | **REVALIDATION_REQUIRED · REAL** | old real runs retained; fresh v1.2.9 benchmark + resource cleanup evidence required |
| 6 · Model Comparison & Selection | **BLOCKED BY LEVEL 5** | requires revalidated Level 5, then comparable real models + leaderboard + verdict |
| 7 · Human Productivity Experiment | **LOCKED** | requires real human control-vs-AI telemetry |
| 8 · Business Decision Layer | **LOCKED** | requires closed Level 7 + real cost/ownership inputs |

**Official next formal gate: Level 5 revalidation. Operational prerequisite: target-PC Hot Server + Resource Supervisor/cleanup evidence from v1.2.9.**

## 00 · REAL AI Benchmark

Supported providers:

- Local Transformers with explicit DirectML GPU or explicit CPU;
- Ollama;
- LM Studio OpenAI-compatible local server.

Runtime install/start/pull/repair operations are surfaced through provider cards in the web UI. LM Studio server stop is intentionally not part of the normal workflow because port 1234 is managed as HOT infrastructure. Provider provenance is kept honest: Ollama and LM Studio are provider-managed; the DirectML selector applies only to Local Transformers.

### Real execution path

```text
coding task
→ real LLM inference
→ generated Python
→ AST safety gate
→ isolated worker
→ hidden unit tests
→ pass@1 / test-pass / latency / taxonomy / trace
```

The default suite contains 12 deterministic easy/medium/hard tasks. The model sees the task contract but not hidden tests.

Failure taxonomy:

`PASS · TEST_FAIL · CONTRACT_VIOLATION · SAFETY_BLOCK · PARSE_FAIL · TIMEOUT · MODEL_FAIL · HARNESS_ERROR`

Safe `lambda` is allowed; risky imports/files/process/dynamic-exec constructs remain blocked.

### Real prompt A/B

The same model solves the same frozen tasks using:

- `plain` prompt;
- `engineering` prompt.

Comparison is paired by task and includes paired bootstrap CI, sign-flip permutation p-value, wins/ties/losses, pass@1, test-pass rate and latency.

This proves model/prompt behavior. It does **not** prove human productivity uplift.

## 01–08 · Research stack

- `01 Executive Dashboard` — explicit `SYNTHETIC RCT` or `REAL HUMAN IMPORT` provenance.
- `02 Experiment Studio` — effect, uncertainty, guardrails, CUPED, decision gate.
- `03 Metric Catalog` — physical meaning and anti-gaming role of metrics.
- `04 Segments & Bias` — heterogeneous effects and composition diagnostics.
- `05 Power / MDE` — minimum detectable effect and sample-size reasoning.
- `06 YQL Workbench` — YQL examples and static optimization lint.
- `07 Monitoring` — trend, PSI and guardrail alerts.
- `08 Dataset & DQ` — synthetic generator + real human CSV import.
- `09 Interview Evidence` — vacancy requirement → executable project evidence.

## 10 · Acceptance Center

This is the formal Definition of Done surface.

For every level it shows:

- purpose;
- exact statement being proven;
- acceptance criteria;
- evidence class;
- claim boundary;
- next step;
- closure timestamp;
- clickable evidence files;
- SHA-256 integrity status.

Endpoints:

- `/api/acceptance`
- `/api/evidence/index`
- `/evidence/<artifact>`

See `docs/ACCEPTANCE_CENTER.md`.

## 11 · Pyramid & Guide

The pyramid is now separate from formal acceptance.

```text
8 Business Decision Layer
7 Human Productivity Experiment
6 Model Comparison & Selection
5 REAL AI Benchmark
4 Evaluator Quality
3 Experiment & Statistics Engine
2 Data & Observability
1 AI Runtime Control Plane
```

Each level has a detailed explanation of why it exists, what it proves, how it closes, what it does not prove, and what follows next.

See `docs/PYRAMID_GUIDE.md`.


## 12 · Logs & Diagnostics — deep observability

Logging is part of the product, not decorative launcher output. The current session automatically captures:

- application/domain events;
- structured HTTP requests with status, duration and safe request summary;
- UI navigation and benchmark/runtime configuration actions;
- runtime-control jobs, progress and each external command with stdout/stderr; credential-like values in persisted process command lines are automatically redacted;
- benchmark frozen configuration, exact prompts, raw model responses, generated Python, hidden-test outcomes, taxonomy, tokens, latency and paired A/B statistics;
- capacity-lab receipts: machine profile, download/estimate/load/benchmark/cleanup timings, per-target status and operational sweet-spot report;
- full statistical experiment results;
- current dataset and provenance summary;
- environment/health/runtime/dashboard/bias/monitoring/acceptance/maturity snapshots;
- full error tracebacks.

Logs are always written silently during work. To hand a run to another engineer/reviewer, archive the relevant session/version log directory; the evidence does not depend on any UI export button. Screenshots are only needed for visual/layout defects.

See `docs/DEEP_OBSERVABILITY.md`.

## 13 · 3×3 Release Matrix

The release gate stays intentionally small and fixed: 3 runtimes × CORE / CONTRACT / HARD. v1.2.9 retains Timing 2.0 at matrix and cell level, final cleanup as part of the release verdict, and correlation ids that preserve infrastructure attribution when a Local Transformers request fails.

## 14 · Hardware Capacity Lab

The capacity lab is deliberately separate from the release matrix. Its default ladder is:

```text
SmolLM2 135M · Local Transformers
→ Qwen2.5-Coder 1.5B · Ollama
→ Qwen2.5 1.5B · LM Studio
→ Qwen2.5-Coder 3B Q4_K_M · LM Studio
→ Qwen2.5-Coder 7B Q4_K_M · LM Studio
```

LM Studio targets are managed from the application: discovery/download, memory estimate, `GPU=max` load, frozen CORE benchmark, unload and cleanup verification. The lab produces `SUPPORTED`, `SUPPORTED_DEGRADED`, `HARDWARE_LIMIT`, `DOWNLOAD_FAIL`, `RUNTIME_FAIL`, `RESOURCE_GUARD_ABORT`, `RESOURCE_LEAK_SUSPECTED` or a safe larger-target skip. Quality remains separately labeled.

Artifacts are written automatically under `capacity-labs/<run>/` with `capacity.json`, `events.jsonl`, target receipts and `REPORT.md`. No manual export is required. See `docs/HARDWARE_CAPACITY_LAB.md`.

## 15 · Resource Supervisor

Always-on resource forensics and lifecycle control around AI workloads:

- CPU and physical RAM/pagefile;
- GPU engine plus per-PID dedicated/shared GPU memory where Windows exposes counters;
- disk free space and I/O;
- network adapter traffic plus PID-owned TCP connections;
- AI-related process CPU/RAM/disk/GPU attribution;
- temperature/power/fan sensors when a real LibreHardwareMonitor/OpenHardwareMonitor/ACPI source exists; unavailable sensors stay explicitly `UNAVAILABLE`;
- resource preflight before benchmark/matrix;
- one-provider-at-a-time isolation;
- verified post-workload cleanup and final cleanup in `finally`;
- Local Transformers worker heartbeat and bounded generation timeout.

All resource data is logged automatically under the session `resources/` tree. High GPU/CPU utilization by itself is not treated as an emergency; critical memory/disk/sensor conditions can request a bounded safety abort.

See `docs/RESOURCE_SUPERVISOR.md`.

## Embedded evidence directory

```text
evidence/
  index.json
  README.md
  level_01_runtime_control/
  level_02_data_observability/
  level_03_statistics/
  level_04_evaluator/
  level_05_real_ai_benchmark/
  level_06_model_selection/
  level_07_human_productivity/
  level_08_business_decision/
```

Current real target-PC evidence includes the Ollama/qwen2.5:1.5b runtime receipt and the real Qwen coding benchmark screenshot/receipt. Levels 2–4 include machine-readable automated acceptance reports generated from the actual project code.

## REAL HUMAN IMPORT

`08 Dataset & DQ` accepts a CSV with required columns:

```text
task_id,cohort,cycle_minutes
```

`cohort` must be `control` or `ai`.

Optional fields include developer/team/task/complexity, pre-cycle metric, review/rework, defects, test failures, PR size, AI activity/cost and satisfaction. A template is in `data/human_experiment_template.csv`.

Synthetic RCT validates methodology. It cannot close Level 7.

## YQL boundary

The repository contains public-syntax YQL examples and a local static query-pattern analyzer. It does not pretend to have access to Yandex internal clusters.

## Release verification

The release includes Python/unit/UI contract tests, evidence-integrity tests, compile checks and HTTP smoke tests. See `TEST_RESULTS.txt` and `RELEASE_1.2.8.md`.

The WinForms launcher remains the Visual Studio entry point. Where a .NET SDK is unavailable in the build environment, the launcher project can only be statically/XML validated there and should be compiled on the target Windows machine.


### v1.2.21: engine-log hardening

- STRICT probes explicitly disable llama.cpp auto-fit when GPU layers are fixed.
- Vulkan pinned-memory OOM is classified separately from generic Windows 0xC0000409 engine fast-fail.
- Memory Tuned is now a reproducible STRICT profile (14 layers, ctx 1024, KV in RAM, batch 64/32, parallel 1) instead of opaque LM Studio managed AUTO defaults.
- Best-quality ties prefer the lower-latency model rather than the first ladder entry.


## ИСТОРИЯ
### 1 ai-operations-ui-demo.zip — простой Blazor UI
### 2 topic-knowledge-base-demo.zip — справочник тем 101–115
### 3 docx-generator-demo.zip — отдельная генерация DOCX
### 4 workflow-pipeline-demo.zip — конвейер в консольном варианте
### 5 generated-files-api-demo.zip — API для выдачи файлов
### 6 ai-document-workflow-demo.zip — главный полный MVP с UI + конвейером
### 7 ai-document-workflow-devops-lab.zip — расширенная версия MVP с DevOps-обвязкой: health-check endpoints, Docker, Jenkinsfile, GitHub Actions CI и примеры AI infrastructure lab
### 8 ai-infra-kafka-s3-vault-dropapp-lab.zip — отдельный инфраструктурный lab: ASP.NET Core API + Redpanda/Kafka-compatible broker + MinIO/S3-compatible storage + HashiCorp Vault + dropapp-style manifest
### 9 ai-document-workflow-kafka-s3-vault-lab.zip — связка логики AI Document Workflow из проекта 6 с инфраструктурой Kafka/S3/Vault
### 10 ai-document-workflow-devops-ops-lab.zip — DevOps/Ops версия под Jenkins, Ansible, Groovy, Kafka, S3, Vault, Istio, dropapp-style, ИФТ/ПСИ и production-сопровождение
### 11 ai-document-workflow-observability-support-lab.zip — observability/support версия под сопровождение ПО: Prometheus, Grafana, Alertmanager, /metrics, healthz/readyz, readiness-проверки Kafka/S3/Vault, dashboard panels, alert rules, incident snapshot и runbook для диагностики инцидентов
### 12 ai-document-workflow-postgresql-support-lab.zip — PostgreSQL/support версия под сопровождение БД: PostgreSQL 16, Adminer, SQL schema/seed scripts, диагностические SQL-запросы, JOIN/GROUP BY/CTE, индексы, VIEW, PL/pgSQL functions, document health, incident diagnostics, release health и API endpoints для проверки состояния данных
### 13 ai-document-workflow-mvp-postgresql-support-lab.zip — гибрид проекта 6 и 12: главный MVP с UI + document workflow pipeline, объединённый с PostgreSQL/support-слоем для сопровождения БД: Docker Compose, PostgreSQL 16, Adminer, SQL schema/seed scripts, индексы, VIEW, PL/pgSQL functions, diagnostic SQL queries, document health, incident diagnostics, release health, /healthz, /readyz, /metrics, Prometheus, Grafana и Alertmanager
### 14 ai-document-workflow-business-data-analytics-lab.zip — Аналитический Blazor UI lab под роль аналитика: Visual Studio solution, запуск сценария анализа городских обращений, KPI по SLA/категориям/районам, BPMN/UML, business requirements, ТЗ, API/OpenAPI, SQL, Python ETL, dashboard spec и ML data preparation.
### 15-mortgage-vba-excel-sql-dashboard-lab.v2-blazor-ui-sln.zip — Excel/VBA/SQL lab под автоматизацию ипотечной отчётности: Visual Studio solution, Blazor UI для запуска сценария, ипотечный калькулятор, импорт CSV/SQL-выгрузок, VBA-модули, расчёт платежей/PTI/LTV, dashboard, data quality checks и регулярные отчёты.
### 16-ai-document-workflow-itil-change-management-lab.v1-html-ui-sln — ITIL/ITSM Change Management lab под инженера внедрения: Visual Studio solution, HTML UI с кнопкой формирования календаря изменений, ЗНИ/RFC, оценка рисков, поиск конфликтов, CAB checklist, планы внедрения и отката, связь с incident/problem management, KPI и SQL-отчётность.
### 17-ai-document-workflow-itsm-incident-analytics-lab.v2-blazor-ui-sln — ITSM Incident Analytics lab под роль аналитика в ITSM-системе: Blazor UI для анализа технологических инцидентов, KPI по SLA/MTTR/impact/root cause, контроль качества данных ITSM, аудит мероприятий, SQL-отчётность, RCA, dashboard spec и management report.
### 18-ml-model-validation-classic-ml-llm-lab.v5-russian-ui-comments.zip — Classic ML / LLM validation DS lab: Python pandas/sklearn, baseline logistic regression, challenger gradient boosting, ROC-AUC/Gini/KS/F1, backtest по историческим периодам, PSI/drift monitoring, LLM evaluation, generated CSV reports и Blazor UI-витрина.
### 19-Inventor-external-tool-MVP — Внешнее WinForms-приложение на .NET Framework для Autodesk Inventor. Поддерживает выбор тел в IPT рамкой, поиск внутренних и скрытых тел через RangeBox, редактируемые списки тел и элементов, копирование списков в буфер обмена, а также группировку компонентов в IAM-сборках.
### 20-Inventor-ipt-organizer — Внешний WinForms-инструмент для Autodesk Inventor: выбор тел IPT рамкой, поиск внутренних/скрытых тел через RangeBox, редактируемые списки объектов и создание папок в дереве Inventor.
### 21-Inventor-ipt-tree-editor — Внешний WinForms-инструмент для Autodesk Inventor. Работает с IPT через COM: выбор тел рамкой, поиск внутренних/скрытых тел через RangeBox, создание папок в дереве Inventor, редактирование имени/XYZ, JSON-экспорт дерева модели и логирование производительности.
### 22-Inventor-ipt-spatial-cube-selector — Внешний WinForms-инструмент для Autodesk Inventor IPT: spatial-cube индекс тел, быстрое выделение рамкой через RealCamera aspect-corrected projection, фильтрация body-box, временная подсветка кубов/следа и hide/show текущего visible-list.
### 23-Inventor-ipt-rangebox-tracebox-selector — Внешний WinForms-инструмент для Autodesk Inventor IPT: быстрый выбор тел через spatial-cube индекс и RealCamera aspect-corrected projection, режимы Cube hit all/filtered, строгая фильтрация SurfaceBody.RangeBox внутри Selection Trace Box, цветная ClientGraphics-подсветка RangeBox и hide/show visible-list.
### 24-Canvas-step-viewer — WinForms-инструмент для локального просмотра STEP в .ipt canvas: StepLite-парсер, software Z-buffer, непрозрачный True Front renderer, POLY_LOOP-сетка, исторические режимы рендера и FPS, backbuffer и интерактивное вращение. В GitHub-режиме показывается только canvas.
### 25-Canvas-step-viewer-PRO-global-automation-api-virtualbox-ndepend — Локальный C#/.NET Framework orchestration API: JSON-профили проектов, VirtualBox Main API, headless Windows VM-agent, atomic JOB/RESULT/heartbeat, NDepend-анализ, checkpoints/resume, ResultVault, точный timeline, dashboard и тренды Debt/Rule ID. StepOrganizer и sample-проект подключаются без переписывания ядра.
### 30-agentic-rag-nlp-evaluation-lab — Agentic RAG/NLP lab без LangChain: обработка русского текста через Pymorphy3, BM25, опциональный dense retrieval на PyTorch/Transformers, hybrid search, reranking, агентные инструменты, grounded-ответы со ссылками, benchmark и метрики Recall@k, MRR, nDCG, FastAPI, pytest и Docker.
### 31-retail-credit-portfolio-risk-modeling-lab — Classic ML lab по портфельному риску розничного кредитования: синтетические данные, SQL-витрина, data quality, temporal holdout, Logistic Regression и Gradient Boosting, ROC-AUC/Gini/KS/F1/Brier, backtesting, PSI, Expected Loss/Profit, сегментация риск–доходность, model card, FastAPI, pytest и Docker.
### 32-evolutionary-pytorch-algorithm-lab — Учебная платформа эволюционного поиска архитектур на PyTorch: мультиагентный цикл генерации, обучения, проверки и отбора, динамические nn.Module, DataLoader и backpropagation, crossover и мутации, ROC-AUC/F1 fitness со штрафом за сложность, Pareto-front, champion checkpoint, Model Card, FastAPI, pytest и Docker.
### 33-UI-evolutionary-pytorch-algorithm-lab — Учебная платформа эволюционного поиска архитектур на PyTorch: генерация, обучение, отбор и мутации; динамические nn.Module и backpropagation; ROC-AUC/F1 fitness, Pareto-front и champion checkpoint; FastAPI и UI для запуска экспериментов, настройки параметров, просмотра логов и результатов; pytest, Docker.
### 33-UI-evolutionary-pytorch-algorithm-lab — Учебная платформа эволюционного поиска архитектур на PyTorch: генерация, обучение, отбор и мутации; динамические nn.Module и backpropagation; ROC-AUC/F1 fitness, Pareto-front и champion checkpoint; FastAPI и UI для запуска экспериментов, настройки параметров, просмотра логов и результатов; pytest, Docker.
### 34-genai-security-red-team-lab
### 35-agentic-ai-research-chat-lab — Локальный исследовательский стенд для разработки и сравнения автономных AI-агентов. Проект объединяет полноценный web-чат, кастомный agent runtime, планирование, инструменты, гибридную память, A/B-бенчмарк, анализ провалов, сбор данных предпочтений и создание локальных моделей маршрутизации.
### 36-agentic-ai-research-chat-lab-v2 — Локальная платформа для исследований Agentic AI: web-чат и runtime ReAct, Tree-of-Thoughts, Reflexion и Self-Discover; Planner/Tools/Memory/Verifier, vector/graph memory, internet retrieval, A/B benchmark и traces; PyTorch-роутеры, Dataset Studio, GPU-only LoRA для SmolLM2 через DirectML, логи, тесты, Docker и CI.
### 37-behavioral-nlp-mlops-lab-sln — Behavioral NLP & MLOps Lab: классификация поведенческих сегментов, sentiment и NER, baseline/challenger-обучение, BM25/vector/hybrid retrieval, knowledge graph, model registry, мониторинг latency/confidence/drift и воспроизводимый запуск через Visual Studio Solution.
### 38-geospatial-hd-map-data-platform-lab-sln — Local-first платформа обработки геоданных и логов автономного транспорта: Raw/Bronze/Silver/Gold pipeline, Data Quality, map matching, spatial grid/H3-ready, SQL с JOIN/CTE/оконными функциями, каталог и lineage, Prometheus-метрики, адаптеры Spark/Ray/Airflow/Dagster/PostGIS и UI.
### 39-mts-pay-distributed-payment-platform-lab — Распределённый fintech-стенд на C#/.NET 8: ASP.NET Core API, DDD-агрегат Payment, PostgreSQL/Npgsql, Redis-idempotency, Kafka Outbox/Inbox, Worker, refunds, OpenTelemetry, Prometheus, Grafana/Jaeger. Visual Studio solution с WinForms Control Center, быстрым F5-запуском, Docker Compose, NUnit, CI/CD, DLQ и сценариями troubleshooting. Метрики и логи.
### 40-credit-decisioning-system-lab-sln — Credit Decisioning System Lab: платформа автоматизации кредитных решений с rule-based и ML-скорингом, расчётом PD и affordability, проверкой лимитов и политик, explainability, audit trail, мониторингом, PostgreSQL, REST API, тестами, Docker и запуском через Visual Studio Solution.
### 41-alfa-money-data-engineering-platform-lab — Fintech Data Engineering Lab: PostgreSQL и ClickHouse → Raw/Staging → Data Vault 2.0 → витрины; ETL/ELT, incremental load, Airflow DAG, dbt, Soda Core и Greenplum-ready SQL. Data Quality, lineage, fault injection, RCA, recovery, Customer 360, Docker, CI и Visual Studio Solution.
### 42-prompt-engineering-agentic-ai-contract-control-lab-sln — AI-стенд для контроля платежей по контрактам: multi-agent workflow, Prompt Registry, Few-shot/ReAct/Self-Reflection, tool calling, RAG и case memory, eval harness, model experiments, prompt injection/jailbreak red team, audit traces и локальный deterministic runtime с Visual Studio Solution.
### 43-fashion-retail-ai-process-automation-lab-sln-v1.0.0 — поиск точек внедрения AI в PLM, закупках, маркетинге и логистике; multi-agent workflow, Prompt Registry, RAG и product similarity, адаптеры Bitrix24/1С, ROI-калькулятор, prompt-injection guardrails, human approval, audit trace и observability.
### 44-macro-distributed-forecasting-platform-lab-sln-v1.0.1 — Распределённая платформа макроэкономического прогнозирования на .NET 8: ASP.NET Core, PostgreSQL, Redis, Kafka/Redpanda, Outbox/Inbox, Worker, REST, gRPC и GraphQL. Включает OpenTelemetry, Prometheus, Grafana, Jaeger, Docker Compose и WinForms Control Center для запуска, контроля сервисов, подбора портов и централизованного сбора логов. DDD, CI/CD.
### 45-sber-lowcode-ai-agent-bpmn-lab-sln — LowCode/BPMN 2.0 lab для AI-поддержки: собственный parser/runtime, AI-agent workflow, Prompt Registry, ReAct/Self-Reflection, REST/JSON Schema, RAG и case memory, prompt-injection guardrails, functional/integration tests, Jenkins, Kafka-ready outbox и release gate.
### 46-sber-b2c-data-mart-quality-agent-lab-sln-v1.0.3 — B2C Data Mart & Data Quality Lab: локальный Raw → Staging → DWH → Mart pipeline, incremental load, SCD Type 2, Customer 360, автоматические DQ-проверки, lineage, Safe SQL, PostgreSQL/Greenplum-ready SQL и AI-агент поддержки пользователей данных. Visual Studio solution, Docker, тесты и воспроизводимый запуск.
### 47-enterprise-sales-ai-agent-platform-lab-sln-v1.0.0 — Production-style платформа корпоративных AI-агентов для продаж: async fan-out/fan-in orchestration, durable runs, idempotency, retries/circuit breaker, Prompt & Policy Registry, hybrid RAG, human-in-the-loop, REST/WS/gRPC, Kafka/RabbitMQ-адаптеры, observability, A/B eval, load tests, Docker, Kubernetes/OpenShift.
### 48-enterprise-system-analysis-integration-lab-sln-v1.0.2 — Enterprise System Analysis Lab на .NET 8: каталог и Quality Check требований, backlog, REST/SOAP/Kafka-интеграции, OpenAPI/WSDL/XSD, BPMN/UML, модели данных и SQL, матрица трассируемости, impact analysis, UAT, API Sandbox и исполняемые specification tests.
### 49-credit-machine-auto-qa-java-lab-sln-v1.0.1 — Java 17 Auto QA lab для кредитной машины: backend- и интеграционные тесты, JUnit 5, Cucumber, Spring Test, RestAssured, Maven, Allure и Jenkins. Проверка бизнес-правил PTI/LTV/BKI, timeout внешних систем, идемпотентности и age-policy; SQL-диагностика, smoke suite 8/8, RCA и AI-assisted failure triage.
### 50-🔥enterprise-sales-ai-agent-platform-lab-sln-v1.7.1 — лабораторная AI-платформа для локального и внешнего inference через vLLM, Ollama и LM Studio. Включает Direct Chat, Grounded Answer, AI Agents, evidence/grounding/policy проверки, трассировку, матрицу 3×3 для сравнения runtime и моделей, WSL self-heal, контроль fallback, подробные логи и Windows-автоматизацию.
### 51-autonomous-transport-hil-sensor-cleaning-autoqa-lab-sln-v1.0.0 — HIL/AutoQA-стенд системы очистки сенсоров автономного транспорта: Python, PyTest, Virtual HIL, fault injection, state machine, CAN/ROS2-ready, telemetry, acceptance criteria и traceability matrix. 16 сценариев штатных, граничных и аварийных режимов, CI/CD, JUnit/HTML-отчёты и MATLAB/Simulink integration-ready.
### 52-mts-smart-rollout-data-analyst-lab-sln-v1.0.0 — Smart Rollout Data Analyst Lab: Python-стенд анализа сети радиодоступа с Data Quality, историческими витринами БС×месяц, проверкой статистических гипотез, explainable ranking приоритетов модернизации, what-if сценариями, Safe SQL, визуализацией KPI и traceability требований.
### 53-ai-dev-productivity-effectiveness-research-lab-sln-v1.2.6 — Production-style research lab for evaluating AI coding-tool effectiveness: real local LLM benchmarks across Local Transformers, Ollama and LM Studio, hardened code evaluator, 3×3 release matrix, resource telemetry, statistical experiments, reproducible evidence and acceptance gates for model selection and productivity research.
### 54-ai-dev-productivity-effectiveness-research-lab-sln-v1.2.25 — Исследовательская платформа для оценки эффективности AI-инструментов: реальные benchmark, метрики качества/скорости/ресурсов, Hardware Capacity Lab и Local Model Chat. Проверена Qwen2.5-Coder 7B Q4_K_M: стабильная работа до 14 GPU layers на Intel Iris Xe; 21 layer — Vulkan OOM. Добавлен экспериментальный контур 14B Q2/Q3/Q4.



## License

Copyright (c) 2026 Андрей / LA00001

All rights reserved.

This repository is provided for portfolio and demonstration purposes only.
Copying, redistribution, modification, sublicensing, commercial use, or publication
of the source code is not permitted without prior written permission from the author.

---

Авторское право (c) 2026 Андрей / LA00001

Все права защищены.

Данный репозиторий предоставлен только для демонстрации в портфолио.
Копирование, распространение, изменение, сублицензирование, коммерческое использование
или публикация исходного кода не допускаются без предварительного письменного разрешения автора.







