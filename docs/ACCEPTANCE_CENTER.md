# Acceptance Center — v1.2.5

## Closure rule

A level is `CLOSED` only when the application can verify its acceptance basis:

```text
CLOSED
= declared VALIDATED
+ in-project evidence exists
+ SHA-256 matches evidence/index.json
+ prerequisites are closed
+ no superseding finding requires revalidation
```

Evidence is append-only. A green status from an older build is not permanent: a later real run may discover measurement bias or another defect. In that case the project retains the old proof as history, adds a new finding receipt and changes the affected level to `REVALIDATION_REQUIRED`.

Higher dependent levels become blocked until the lower gate is validated again.

## Current state — v1.2.5

1. **AI Runtime Control Plane — CLOSED · REAL**
2. **Data & Observability — CLOSED · AUTOMATED**
3. **Experiment & Statistics Engine — CLOSED · SYNTHETIC_GROUND_TRUTH**
4. **Evaluator Quality — CLOSED · REAL_CODE_EXECUTION** after v1.2.3 hardening
5. **REAL AI Benchmark — REVALIDATION_REQUIRED**
6. **Model Comparison & Selection — BLOCKED BY LEVEL 5**
7. **Human Productivity Experiment — BLOCKED**
8. **Business Decision Layer — BLOCKED**

The v1.2.2 LM Studio run remains valid evidence that real inference happened, but its benchmark-quality acceptance is superseded because the run exposed evaluator contract/extraction/test-coverage gaps. A fresh real target-PC benchmark using the v1.2.5 evaluator/resource lifecycle is required to close Level 5 again. The same session must show resource preflight/telemetry/cleanup; target-PC sensor availability may legitimately be `UNAVAILABLE` but must be explicit.

## v1.2.3 evaluator evidence

The project carries both the finding and the repair:

- `evidence/level_04_evaluator/target_pc_evaluator_findings_v1.2.2_2026-08-15.json`
- `evidence/level_04_evaluator/evaluator_hardening_acceptance_v1.2.3_2026-08-15.json`
- `evidence/level_05_real_ai_benchmark/revalidation_required_v1.2.3_2026-08-15.json`

The hardening report executes regression cases for safe lambda, import contract violation, top-level model assertion isolation, non-mutation, safety block, parse failure and ordinary test failure.


## v1.2.5 resource evidence

The project also carries the target-PC resource-lifecycle finding and the automated Resource Supervisor build acceptance:

- `evidence/level_02_data_observability/target_pc_resource_findings_v1.2.3_2026-08-15.json`
- `evidence/level_02_data_observability/target_pc_gpu_memory_retention_2026-08-15.png`
- `evidence/level_02_data_observability/target_pc_llama_server_retention_2026-08-15.png`
- `evidence/level_02_data_observability/resource_supervisor_build_acceptance_v1.2.5_2026-08-15.json`

The build receipt is not a substitute for a target-PC cleanup/thermal receipt.

## UI contract

Every Acceptance Center level displays:

- exact statement being proved;
- acceptance criteria;
- evidence mode;
- claim boundary;
- next step;
- current computed status;
- evidence links;
- timestamps;
- SHA-256 integrity.

`Pyramid & Guide` intentionally stays compact. Its `Evidence →` action jumps to the matching Acceptance Center level.

## APIs

- `GET /api/acceptance`
- `GET /api/evidence/index`
- `GET /evidence/<artifact>`

