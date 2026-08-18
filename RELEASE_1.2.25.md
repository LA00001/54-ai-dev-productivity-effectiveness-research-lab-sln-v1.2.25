# Release 1.2.25 — 14B Three-Quant Capacity Matrix

## Goal

Extend the already-proven 7B hardware-envelope methodology to **three separate Qwen2.5-Coder 14B quantizations** without weakening the existing 7B/3B evidence.

## Artifacts

- Q2_K — 5,770,497,408 bytes — SHA-256 `4542a8bb0c0ae6fb3dafeb305c61a8d6b2f894e96bb667d60cda105a1f313176`
- Q3_K_M — 7,339,203,968 bytes — SHA-256 `93b69ebf2883dcd4d8fa0ebd4b4589ae0f3eedc721ac391a46d36d90762f4640`
- Q4_K_M — 8,988,110,272 bytes — SHA-256 `c1e659736d89ac1065fb495330fb824d94001974a4bfa78e7270e43476a8d940`

Official source: `Qwen/Qwen2.5-Coder-14B-Instruct-GGUF`.

## Per-quant STRICT matrix

`0 → 1 → 2 → 5 → 12 → 24 → 36 GPU layers @ ctx1024`

plus `12 layers @ ctx512` memory-recovery probe.

Each quant is acquired once and reused across its profiles. STRICT uses dynamic loopback ports, KV→RAM, parallel=1, no mlock, fit off and explicit batch/uBatch.

## Run plans

- `14b_three_quant`: Q2_K → Q3_K_M → Q4_K_M → 3B CONTROL.
- `full_capacity`: proven 7B → all three 14B quants → 3B CONTROL → reference models.

## Detailed UI evidence

Every profile card retains download/verify/register/load/health/benchmark/cleanup timing, requested and observed runtime settings, model/host GPU evidence, RAM peak, quality/pass@1, latency and compact failure classification. Each quant also receives a hardware-envelope summary with stable count, max verified GPU layers and best stable profile.

## Claim boundary

This is operational hardware/model evidence for the measured machine. It is not a claim of human developer productivity and does not by itself close higher statistical acceptance levels.
