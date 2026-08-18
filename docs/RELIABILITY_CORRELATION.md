# Reliability Correlation · v1.2.7

v1.2.7 fixes an attribution problem exposed by the target-PC 3×3 run: a Local Transformers Hot Server HTTP 500 must not look like weak-model quality.

For Local Transformers, one correlation id now flows through benchmark configuration, provider request, `X-Correlation-ID`, per-task generation result, benchmark trace and Matrix cell. A transport/server failure returns one failed generation result per requested prompt with `error_kind=HARNESS_ERROR`; task trace cardinality is therefore preserved even when inference infrastructure fails before code exists.

The provider error receipt preserves HTTP status and a bounded response-body preview when available. The benchmark records generation/evaluation/total phase timing and the Matrix aggregates these into Timing 2.0.

Persisted Windows process command lines are sanitized for common credential-like CLI/environment values before resource telemetry is written. Resource ownership classification is performed first, so observability remains useful without knowingly persisting obvious tokens/passwords.


## v1.2.8 · cardinality is an infrastructure contract

For Local Transformers, one prompt must produce one result record. A short/empty result batch is converted into per-task `HARNESS_ERROR` records with the same correlation id. Release Matrix separately checks `trace_count == expected_trace_count`; incomplete traces force `infra_fail` and prevent a PASS verdict. Companion Hot Server v1.0.2 keeps generation-scoped worker queues and request IDs while correctly treating the Windows launcher PID and the real DirectML runtime PID as distinct diagnostic identities; their mismatch is not itself a failure.
