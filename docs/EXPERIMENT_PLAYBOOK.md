# Experiment Playbook

1. **Question** — which part of the development cycle should the AI tool improve?
2. **Primary metric** — choose one metric with a physical interpretation before reading results.
3. **Guardrails** — select quality/review/rework metrics that must not regress.
4. **Unit of randomization** — define whether assignment is developer, task, repository or team level.
5. **SRM and data quality** — validate assignment counts and missing telemetry first.
6. **Baseline balance** — inspect pre-period covariates.
7. **Estimate effect** — raw units + uncertainty + practical threshold.
8. **Variance reduction** — CUPED only with an appropriate pre-period covariate.
9. **Heterogeneity** — inspect predefined segments; avoid post-hoc story mining.
10. **Decision** — primary + guardrails, not p-value alone.
11. **Monitoring** — watch drift and effect decay after rollout.
