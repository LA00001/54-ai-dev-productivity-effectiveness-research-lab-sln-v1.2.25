# Pyramid & Guide — v1.2.5

The pyramid is a dependency map, not a percent-complete graphic. Formal closure is calculated only by Acceptance Center.

## 1 · AI Runtime Control Plane

**Purpose:** make real local AI providers observable and controllable.

**Proves:** a concrete provider/model can be discovered and can perform real inference; provider provenance is not falsified by unrelated backend selectors.

**Evidence:** target-PC runtime receipt/screenshot and runtime health/model discovery.

**Does not prove:** model quality or developer productivity.

## 2 · Data & Observability

**Purpose:** make every result auditable and recoverable.

**Proves:** sessions, runtime events, benchmark config, raw responses, code, tests, statistics, errors and matrix cells are persisted automatically.

**Evidence:** observability acceptance plus actual session directory structure.

**Does not prove:** correctness of the evaluator or statistical conclusion.

## 3 · Experiment & Statistics Engine

**Purpose:** separate observed differences from uncertainty.

**Proves:** bootstrap/permutation/CUPED/SRM/MDE/paired A/B mechanics recover known synthetic ground truth and satisfy regression checks.

**Evidence:** synthetic-ground-truth acceptance report.

**Does not prove:** real human uplift.

## 4 · Evaluator Quality

**Purpose:** ensure the measurement instrument does not create fake model failures or fake passes.

**v1.2.3 hardening:** real v1.2.2 logs found import-contract misclassification, execution of model-generated top-level asserts and missing non-mutation coverage. v1.2.3 adds `CONTRACT_VIOLATION`, isolates only the requested function and checks argument mutation where required.

**Evidence:** real target-PC finding receipt + automated real-code hardening acceptance.

**Does not prove:** any specific model is good.

## 5 · REAL AI Benchmark

**Purpose:** measure actual LLM coding behavior under a frozen task harness.

**Proves:** real inference → generated Python → evaluator → hidden tests → latency/tokens/taxonomy/trace.

**Current status:** `REVALIDATION_REQUIRED`. Real inference was previously proven, but benchmark quality must be rerun under evaluator/resource lifecycle v1.2.5 so the same evidence bundle also contains resource preflight, telemetry and cleanup receipts.

**Does not prove:** human developers become faster.

## 6 · Model Comparison & Selection

**Purpose:** compare candidate AI configurations on the same frozen evidence basis and choose champion/challenger.

**Fast tool:** `13 3×3 Release Matrix` runs three models sequentially across CORE, CONTRACT and HARD/EDGE suites.

**Formal closure:** requires valid Level 5, comparable frozen full benchmarks, leaderboard and explicit selection rule.

## 7 · Human Productivity Experiment

**Purpose:** measure causal effect of AI on real developer work.

**Requires for REAL closure:** real control-vs-AI human telemetry, cycle time plus quality guardrails, SRM/balance and causal/statistical analysis.

Synthetic RCT can validate the pipeline but cannot close the REAL claim.

## 8 · Business Decision Layer

**Purpose:** convert technical and human evidence into `SHIP / HOLD / ROLLBACK` with cost/ROI/ownership reasoning.

**Requires:** closed lower levels and real business inputs for a REAL decision claim.

## Navigation

Each pyramid step has `Evidence →`, which opens/scrolls to the matching Acceptance Center entry where the actual evidence files and hashes live.


## v1.2.5 operational layer

`Resource Supervisor` is a cross-cutting operational layer under Levels 1–5: it continuously records CPU/RAM/pagefile/GPU/disk/network/process/sensor telemetry, blocks unsafe/not-ready starts, isolates providers, verifies cleanup, and preserves resource evidence in the session logs. It strengthens Levels 1–2 and is required evidence for the next Level 5 revalidation, but it is not a new maturity level by itself.
