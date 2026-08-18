# Security

This is a local portfolio/research laboratory.

## Generated code

Real AI benchmark output is never executed inside the HTTP server process. A separate short-lived Python worker:

- parses the Python AST;
- blocks imports, global/nonlocal state, classes/with/async/yield and sensitive names;
- blocks dunder/private-attribute traversal;
- exposes a deliberately small builtin set;
- runs hidden tests under an outer process timeout.

`lambda` is allowed in v1.1.1 because it is a normal language feature (for example a sorting key) and is not inherently a security boundary violation. The surrounding AST/name/builtin policy still applies inside the lambda.

This reduces accidental risk but is **not a hardened sandbox/security boundary**. Do not evaluate hostile code on a sensitive host.

## Local AI providers

Ollama and LM Studio default to loopback endpoints. Their hardware placement is provider-managed and is not inferred from the Transformers backend selector. Local Transformers uses an explicit DirectML/CPU worker and Hugging Face cache; model download happens only when explicitly allowed.

## Imported telemetry

Real-human CSV stays local in the managed data directory. Do not commit proprietary, personal or employer-confidential telemetry to this public repository.

## Secrets

No API keys are required for bundled functionality. Do not add credentials to source, logs, benchmark prompts or reports.

## Resource / thermal guardrails

v1.2.5 adds a Resource Supervisor that records host/process resource telemetry and can request workload abort/cleanup for repeated critical resource conditions. High CPU/GPU utilization by itself is not treated as dangerous; inference is expected to use available compute.

Temperature/power/fan readings are trusted only when a supported real sensor source exposes them. Missing readings remain `UNAVAILABLE`. The configured thresholds are conservative project guardrails, not vendor specifications, and this software is not a substitute for hardware/firmware thermal protection or professional hardware diagnostics.

Automatic cleanup is deliberately scoped: Local Transformers cleanup targets this project's worker command line, Ollama unloads models through its API, and LM Studio escalation is restricted to an explicit inference/service allowlist while preserving the GUI.
