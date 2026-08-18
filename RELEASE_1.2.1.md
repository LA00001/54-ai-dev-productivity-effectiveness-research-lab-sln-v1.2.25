# Release 1.2.1 — Acceptance Center & Embedded Evidence

Build time: **2026-08-14 23:26 MSK**.

## Core rule

A pyramid level is no longer considered complete because a UI badge says so. The application computes closure from embedded evidence:

`VALIDATED + evidence exists inside project + SHA-256 verified = CLOSED`.

## New UI

- `10 Acceptance Center` — criteria, claim boundary, exact closure timestamp and clickable proof links.
- `11 Pyramid & Guide` — separate 1–8 pyramid plus detailed explanation of every stage.
- Moscow-time build/research history and future plan remain visible.

## Embedded evidence bundle

The release contains `evidence/` with an append-only index and proof files. Current accepted evidence includes:

- target-PC Ollama READY screenshot/receipt;
- automated data/observability persistence acceptance;
- synthetic known-ground-truth statistics acceptance;
- real-code evaluator regression acceptance;
- target-PC Qwen2.5:1.5b 12-task REAL AI benchmark screenshot/receipt.

Levels 1–5 are therefore CLOSED under the current gate definitions. Level 6 is the next official gate. Levels 7–8 remain locked until the required real evidence exists.

## Evidence integrity

`/api/acceptance` and `/api/evidence/index` recompute file existence and SHA-256. A missing or modified proof invalidates the gate.

## Retention policy

Future project ZIPs must carry the existing `evidence/` directory forward and append new receipts instead of silently deleting prior proof.
