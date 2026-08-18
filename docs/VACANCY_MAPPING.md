# Vacancy Mapping — AI Tool Effectiveness Research

This document maps each target capability to concrete repository evidence instead of relying on README claims.

| Target capability | Repository evidence | Demo path |
|---|---|---|
| Fast, reliable Python | no runtime dependencies; typed task model; deterministic generator; threaded HTTP server; local persistence; graceful broken-pipe handling | `src/ai_productivity_effectiveness_lab/` |
| YQL and large-volume thinking | early filter/projection examples, grouped metrics, windows, session windows, static lint for expensive patterns | `yql/`, UI `05 YQL Workbench` |
| Math and statistics | bootstrap CI, permutation test, Hedges g, CUPED, SRM, SMD, MDE, PSI | `statistics.py`, `experiment.py` |
| Hypothesis testing on data | primary metric + guardrails + reproducible experiment envelope + explicit decision gate | UI `01 Experiment Studio` |
| AI-development-tool interest | task telemetry includes AI cohort, adoption, cost, productivity and quality outcomes | `data.py`, `metrics.py` |
| Big data / high load | query design explicitly reduces scanned columns/rows before aggregation; local generator supports 50k rows for demo without hidden services | `yql/`, `application.py` |
| Metric design + dashboards | metric contract, executive dashboard, metric history, drift monitor | UI tabs `00`, `02`, `06` |
| ML/DS evaluation and bias | covariate balance, heterogeneous effects, composition standardization, Simpson-risk check, developer-level heterogeneity | `bias.py`, `experiment.py` |

## Strong interview demo sequence

1. Open **Executive Dashboard** and explain why cycle time is primary but not sufficient.
2. Show SRM and pre-period SMD before reading the effect.
3. Run **Experiment Studio** and discuss bootstrap CI + permutation p-value.
4. Show **CUPED** and explain that variance reduction changes precision, not the treatment definition.
5. Open **Segments & Bias** and compare low/medium/high complexity.
6. Open **Power / MDE** and explain why a non-significant result may be underpowered.
7. Open **YQL Workbench**, show early date filtering and windowed monitoring.
8. Finish with **Monitoring**: the effect must survive rollout, not only a one-shot experiment.

## Claims deliberately not made

- no access to Yandex internal data, YT clusters, experiment platform or proprietary AI tools;
- no claim that local static YQL lint replaces real query profiling;
- no claim that synthetic effect sizes represent real developer productivity.

## v1.1.0 evidence upgrade

The repository now includes the AI object under evaluation, not just the statistical shell:

- real local LLM inference through three provider types;
- objective coding-task quality via hidden tests;
- benchmark telemetry and A/B AI-configuration comparison;
- explicit claim/provenance boundaries;
- import path for real developer control-vs-AI telemetry.

This creates an end-to-end story: **AI tool → measurement → hypothesis → statistical evidence → guardrails → decision → monitoring**.

## v1.1.1 research-quality upgrade

The first live model run was used as feedback on the **measurement instrument itself**. A false-positive safety rule (`Lambda`) was discovered, classified as evaluator bias, fixed and locked down with regression tests. The new task trace separates model quality from parse/safety/test/timeout/harness failures and exposes generated code for audit.

That gives an interview-ready example of the vacancy's core loop: **formulate metric → run experiment → inspect anomalies → identify measurement bias → correct methodology → rerun**.
