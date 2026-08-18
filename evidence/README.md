# Embedded evidence

This directory is part of the release artifact. Acceptance Center links directly to files here.

Rules:

1. Evidence is append-only across future builds.
2. `evidence/index.json` stores SHA-256 for indexed artifacts.
3. A level cannot be `CLOSED` without in-project evidence whose hash verifies.
4. Later real findings are also evidence. They can supersede an older acceptance basis and force `REVALIDATION_REQUIRED`; older receipts remain as history.
5. Screenshots are target-PC receipts only when the raw/machine-readable evidence was not available; claim boundaries must remain explicit.
6. REAL, REAL_CODE_EXECUTION, SYNTHETIC_GROUND_TRUTH and WHAT_IF claims must never be mixed.

Current next formal gate: **Level 5 — fresh REAL AI Benchmark revalidation under evaluator/resource lifecycle v1.2.4**. Before treating the next target-PC run as acceptance evidence, Resource Supervisor cleanup/sensor behavior must also be visible in the same automatic session logs.

## v1.2.5 matrix-start finding and fix

Target-PC v1.2.4 logs proved that the 3×3 button did emit start requests, but synchronous preflight took ~35–37 seconds and then returned HTTP 400 because an unrelated recovery/OEM `D:` volume was incorrectly treated as workload-critical and the selected Ollama coder model was not installed. v1.2.5 retains the raw HTTP receipts/screenshot/finding and adds automated acceptance for asynchronous PREPARING state, relevant-volume disk policy, persistent blockers and managed Ollama auto-prepare.
