# Release 1.2.15 — 7B Recovery Matrix Hardening

## Why this release exists

A real v1.2.14 target-PC run showed that several 7B modes stayed alive during native LM Studio initialization long enough to allocate substantial RAM/GPU memory, but the run also exposed orchestration defects that made the result harder to interpret. In particular, the target `lms` CLI rejected the literal `--gpu auto`, Windows intermittently denied the atomic `capacity.json.tmp -> capacity.json` replace, and LOW-confidence LM Studio estimates remained numerically identical across different requested partial-GPU ratios.

v1.2.15 fixes those reproduced defects before drawing any new hardware-limit conclusion.

## 7B-first order

Stage 1 now runs eleven independent 7B profiles, in this order:

1. AUTO / ctx 2048 — automatic placement, **no `--gpu` flag**
2. GPU MAX / ctx 2048
3. GPU 75% / ctx 2048
4. GPU 50% / ctx 2048
5. GPU 25% / ctx 2048
6. GPU 10% / ctx 2048
7. GPU 5% / ctx 2048
8. GPU 2% / ctx 2048
9. GPU OFF / ctx 2048 — CPU/RAM control
10. GPU 50% / ctx 1024 — reduced-context recovery
11. MEMORY TUNED / AUTO / ctx 1024 / batch 128 / Flash Attention ON / KV cache in RAM

Only after all eleven 7B profiles does Stage 2 run the 3B GPU MAX control. Stage 3 retains SmolLM2, Ollama 1.5B and LM Studio 1.5B reference baselines.

The verified 7B Q4_K_M artifact/model key is acquired once per Capacity run and reused across all eleven profiles. Cleanup remains mandatory between profiles.

## AUTO fix

The target LM Studio CLI does not accept the literal value `--gpu auto`. v1.2.15 represents AUTO by omitting the `--gpu` option from both estimate and standard load commands. Explicit numeric ratios, `max`, and `off` continue to use the flag.

## Windows persistence fix

Capacity state now has an authoritative in-memory copy while a run is active. A transient `PermissionError` / `WinError 5` while replacing `capacity.json`:

- does not change a model profile into `RUNTIME_FAIL`;
- does not stop the 7B ladder;
- is surfaced separately as a telemetry persistence warning;
- uses stronger repository retry/fallback behavior, including serialized in-place rewrite when rename sharing is denied.

Pause/resume/stop controls also tolerate transient event/state-file locks.

## Better failed-load evidence

Every LM Studio load attempt now retains:

- whether the load command started;
- STARTING / INITIALIZING / HEALTHY / ENGINE_EXIT_BEFORE_HEALTHY / FAILED state;
- elapsed load/initialization time even when the load fails;
- parsed native `llama-server` instance and exit code when present;
- measured RAM/GPU peaks from the resource scope;
- requested settings separately from actual load configuration when the runtime becomes healthy enough to expose it.

This distinguishes an immediate command/configuration failure from a model that spends one or two minutes allocating/initializing before native engine exit.

## Estimate honesty

LM Studio estimate output is preserved with its confidence and reported offload. When LOW-confidence estimates remain identical across different requested GPU ratios at the same context/model, the project marks them `LOW_NOT_RATIO_SENSITIVE` and warns that they must not be treated as precise per-ratio GPU predictions. Measured peaks and actual load configuration remain the stronger comparison evidence.

## UI

Stage 1 is visually divided into:

- ZONE A — AUTO / MAX
- ZONE B — PARTIAL GPU: 75 / 50 / 25%
- ZONE C — LOW GPU: 10 / 5 / 2%
- ZONE D — GPU OFF / CPU-RAM control
- ZONE E — reduced-context / memory-tuned recovery

Cards now show estimate confidence, measured GPU-memory peak, load-command/init result, alive time and native engine exit diagnostics.

## Validation boundary

Build validation proves orchestration, parameter plumbing, persistence hardening and UI/API contracts. It does **not** claim that any 7B profile is stable on the target Intel Iris Xe machine. A fresh v1.2.15 Capacity Lab run is required for that hardware result.
