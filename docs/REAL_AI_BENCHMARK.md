# REAL AI Benchmark — v1.2.5

The benchmark answers a narrow, auditable question: **how does this concrete local AI model perform on a controlled coding suite under this evaluator?**

It measures real inference, generated Python, output-contract compliance, safety-policy decisions, hidden unit tests, latency, tokens and failure taxonomy. It does **not** invent a developer-productivity percentage.

## Providers and runtime provenance

- **Local Transformers** — explicit DirectML or CPU; the selected backend is enforced and recorded from the worker.
- **Ollama** — hardware placement is provider-managed and never mislabeled from the Transformers selector.
- **LM Studio** — hardware placement is provider-managed and recorded as LM Studio-managed.

## Evaluation path

```text
real model
  -> raw response
  -> parse full model output
  -> isolate requested function only
  -> output-contract diagnostics
  -> Python AST safety policy
  -> short-lived isolated worker
  -> hidden tests incl. optional non-mutation checks
  -> failure taxonomy + telemetry + persisted trace
```

## Measurement-bias history

### v1.1.1

The first live benchmark showed that safe `lambda` expressions were incorrectly blocked. The evaluator was corrected and regression-tested.

### v1.2.3

Deep logs from a real v1.2.2 LM Studio run exposed three additional measurement gaps:

1. `from collections import Counter` was silently removed, while `Counter(...)` remained and later failed as `NameError`, incorrectly looking like an ordinary model test failure.
2. Model-generated top-level demo/hidden-test assertions could execute before the project's own hidden tests.
3. `merge_intervals` could mutate its input despite a non-mutation contract and still PASS because mutation was not tested.

v1.2.3 therefore:

- classifies forbidden output-contract imports/extra executable output as `CONTRACT_VIOLATION`;
- isolates and executes only the requested function;
- records raw output separately from isolated code;
- supports hidden-test `INPUT_MUTATION` checks;
- retains the original finding and hardening acceptance receipts in `evidence/`.

This is an intentional research property: a later real run can reopen an earlier evaluator acceptance.

## Failure taxonomy

- `PASS` — contract/safety checks allow execution and all hidden tests pass.
- `TEST_FAIL` — target function runs but one or more hidden functional assertions fail.
- `CONTRACT_VIOLATION` — model output violates the benchmark output contract (for example forbidden import/extra top-level executable content).
- `SAFETY_BLOCK` — dangerous construct inside the isolated target function is blocked by policy.
- `PARSE_FAIL` — model output cannot be parsed/isolate a valid requested function.
- `TIMEOUT` — worker exceeds its time limit.
- `MODEL_FAIL` — provider/model generation failure or missing callable not attributable to a harness defect.
- `HARNESS_ERROR` — benchmark infrastructure failure; never attribute this to model quality.

The UI exposes isolated code, contract diagnostics and hidden-case failure numbers without revealing hidden expected answers.

## Paired prompt A/B

`plain` and `engineering` prompts run on the same frozen tasks. The statistical unit is the task pair. The benchmark reports paired test-pass delta, paired bootstrap CI, paired sign-flip permutation p-value, wins/ties/losses, pass@1, contract-pass rate and latency.

## v1.2.5 resource lifecycle

Before generation the benchmark now runs resource/provider preflight and isolates non-target runtimes. During the workload Resource Supervisor samples host/process telemetry and Local Transformers emits worker heartbeats. In a `finally` path the active provider is released and cleanup is verified/snapshotted. A high GPU utilization percentage alone is not considered a fault; critical memory/disk/sensor conditions and worker stalls are handled separately.

## Current acceptance boundary

Level 4 evaluator quality is revalidated by v1.2.3 regression evidence and retained in v1.2.5. Level 5 remains `REVALIDATION_REQUIRED` until a fresh real target-PC model run is completed under evaluator/resource lifecycle v1.2.5. The same automatic session evidence must include benchmark traces plus resource preflight/telemetry/cleanup receipts.

## Security boundary

The worker is a best-effort local isolation mechanism, not a hardened sandbox for hostile code. See `SECURITY.md`.
