# Architecture

## Design goals

1. **Reproducible by default.** Synthetic data generation is controlled by row count and seed.
2. **Transparent statistics.** Core formulas are implemented in readable Python instead of hidden behind an opaque analytics service.
3. **Metric lifecycle, not notebook output.** The same metric moves from definition to experiment to segments to monitoring.
4. **No fake infrastructure.** Local YQL is lint/examples only; managed cluster execution is explicitly out of scope.
5. **Portfolio-friendly operation.** No runtime package install is needed; the `.sln` launcher is only a convenience layer around the Python server.

## Components

### `data.py`
Generates task-level developer telemetry. Treatment effect varies by complexity and includes a mild high-complexity quality risk.

### `metrics.py`
Defines metric name, unit, direction, family, guardrail role and extractor. This prevents the UI and experiment engine from silently using inconsistent formulas.

### `statistics.py`
Dependency-free statistical primitives: bootstrap, permutation, effect size, CUPED, SRM, SMD, MDE and PSI.

### `experiment.py`
Turns statistical primitives into an experiment contract. The decision gate evaluates a primary metric and guardrails separately.

### `bias.py`
Computes segment-level effects, composition-standardized comparison and developer heterogeneity.

### `monitoring.py`
Builds daily windows and detects composition drift with PSI.

### `yql.py`
Lists public-syntax examples and performs a deliberately conservative static lint. It never reports a fake execution time or scan size.

### `repository.py`
Writes generated CSV, experiment history and application logs to a managed local directory.

### `server.py`
Small threaded stdlib HTTP server with JSON APIs and static UI delivery.

## API surface

- `GET /api/health`
- `GET /api/dashboard`
- `GET /api/metrics/catalog`
- `POST /api/experiments/run`
- `GET /api/experiments/history`
- `GET /api/segment?metric=...&by=...`
- `POST /api/power`
- `GET /api/bias`
- `GET /api/monitoring`
- `GET /api/yql/catalog`
- `GET /api/yql/read?name=...`
- `POST /api/yql/analyze`
- `POST /api/dataset/regenerate`
- `GET /api/dataset/preview`
- `GET /api/export/report`
- `POST /api/system/shutdown`

## v1.1.0 real-AI layer

```text
Provider registry
├─ Transformers subprocess → DirectML GPU / explicit CPU
├─ Ollama loopback HTTP
└─ LM Studio OpenAI-compatible loopback HTTP
        │
        ▼
12-task coding suite × prompt profiles
        │
        ▼
code extraction → AST safety gate → isolated test worker
        │
        ▼
pass@1 · test pass ratio · latency · tokens · trace persistence
```

This layer is deliberately separated from the synthetic RCT. Human productivity causal analysis enters through `REAL_HUMAN_IMPORT`.

## v1.1.1 evaluator-integrity layer

```text
model response
   │
   ├─ generation/provider error ───────────────► MODEL_FAIL
   │
   ▼
code extraction / parse
   ├─ invalid Python ──────────────────────────► PARSE_FAIL
   ▼
AST policy
   ├─ unsafe construct ────────────────────────► SAFETY_BLOCK
   ▼
short-lived worker + timeout
   ├─ timeout ─────────────────────────────────► TIMEOUT
   ├─ harness fault ───────────────────────────► HARNESS_ERROR
   ▼
hidden tests
   ├─ some fail ───────────────────────────────► TEST_FAIL
   └─ all pass ────────────────────────────────► PASS
```

`ast.Lambda` is allowed because it is valid ordinary Python and was proven to create measurement bias when blanket-blocked. The deny policy remains around imports, dynamic execution, private/dunder traversal and other sensitive capabilities.

Prompt-profile A/B is paired on `task`, so uncertainty is computed from task-level deltas rather than pretending the two profile samples are independent.


## v1.2.6 · external Local Transformers service

Project 52 owns Local Transformers on `127.0.0.1:8152`. Project 51 performs health, generation and model-unload operations only through HTTP.

## v1.2.7 · reliability timing and capacity plane

```text
3×3 Release Matrix                 Hardware Capacity Lab
(build health)                     (machine envelope)
      │                                  │
      ├─ Timing 2.0                      ├─ 135M → 1.5B → 3B → 7B
      ├─ correlation id                  ├─ auto download / estimate
      ├─ HARNESS attribution             ├─ LM Studio GPU=max load
      └─ verified final cleanup          ├─ frozen CORE benchmark
                                         ├─ verified cleanup
                                         └─ operational sweet spot
```

These planes deliberately do not collapse into one score. Matrix release health, model quality, machine capacity and later human productivity are separate claims with separate gates.

New API surface:

- `GET /api/capacity/latest`
- `GET /api/capacity/<run-id>`
- `POST /api/capacity`
- `POST /api/capacity/<run-id>/stop`

Local Transformers generation carries a correlation id through provider request and benchmark trace. Provider/server transport failures are emitted as `HARNESS_ERROR` traces rather than weak-model outcomes.


## v1.2.8 · hot services vs disposable model residency

The runtime plane now distinguishes **service readiness** from **model residency** for both external local providers. Project 52 stays SERVER READY while its DirectML worker can be STOPPED/UNLOADED. LM Studio port 1234 likewise stays READY while `lms unload --all` releases loaded models. Provider switching therefore frees model memory without destroying the control-plane endpoints.
