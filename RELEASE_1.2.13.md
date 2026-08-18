# Release 1.2.13 — Verified GGUF Registration Recovery & Import Observability

## Why this release exists

A target-PC v1.2.12 run proved the 3B GGUF was complete and SHA-256 verified, yet the UI sat for minutes at `GGUF VERIFIED · импортирую ...` and LM Studio still did not show 3B/7B in **Your Models**. Older acquisition fallbacks also left native LM Studio download jobs visible even though the authoritative files already existed under LocalAppData.

This is an **import/catalog-registration failure**, not a download failure and not a hardware limit.

## Registration state machine

`VERIFIED_CACHE → IMPORT FAST (catalog hard-link) → DISCOVERY VERIFY → bounded LMS_IMPORT fallback → ESTIMATE → GPU MAX LOAD`

The authoritative cache file is never moved. Heavy 3B/7B models are registered first by creating an NTFS hard link in LM Studio's documented `publisher/repo/file.gguf` layout. v1.2.13 deliberately uses an isolated `ai-effectiveness-lab/<repo>` namespace so historical LM Studio native download jobs under `lmstudio-community/...` cannot lock or conflict with the verified model. `lms import --hard-link` is only a 15-second bounded fallback.

## Observability

Import emits structured events for verified source bytes/SHA-256, resolved model roots, legacy native-target detection, hard-link attempt/result, catalog row counts, discovery retries, model key, CLI fallback PID/heartbeat/timeout, and final registration method. The same lifecycle is available in the general runtime stream and a dedicated `runtime/lmstudio-imports/<job>.jsonl` forensic stream. Capacity UI polls every **500 ms** and shows `IMPORT` instead of pretending a verified local model is still downloading.

## Duplicate native jobs

For 3B/7B, LM Studio native download fallback is suppressed once the application owns the resumable acquisition path. This prevents **new** orphan/stale native jobs from being created for a GGUF already present in `%LOCALAPPDATA%\AIToolEffectivenessResearchLab\downloads`. Existing queue rows from older builds are treated as historical external LM Studio state and are ignored by the v1.2.13 verified-cache path.

## Claim boundary

Build validation proves the registration state machine and regression coverage. Target-PC execution must still prove that LM Studio 0.4.20 discovers the linked 3B/7B models and proceeds to estimate/load.
