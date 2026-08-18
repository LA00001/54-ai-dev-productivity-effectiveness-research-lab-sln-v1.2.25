# Data Contract

## Grain

One row = one completed development task eligible for productivity/quality evaluation.

## Identity and dimensions

- `task_id` — unique synthetic task key.
- `event_date` — completion date used for time filtering/monitoring.
- `developer_id` — pseudonymous developer key.
- `team` — organizational segment.
- `task_type` — feature / bugfix / refactor / tests / analytics.
- `complexity` — low / medium / high.
- `cohort` — `control` or `ai`.
- `ai_tool` — `none` or synthetic assistant identifier.

## Outcomes

- `cycle_minutes` — primary speed outcome.
- `review_minutes` — review-latency guardrail.
- `rework_minutes` — quality/efficiency guardrail.
- `defects_7d` — short-horizon defect count.
- `tests_failed` — failed-test diagnostic.
- `satisfaction` — developer-experience guardrail.

## Covariates / diagnostics

- `pre_cycle_minutes` — pre-period covariate used for CUPED and balance.
- `pr_size_lines` — task-size proxy used for balance.
- `ai_active_minutes`, `ai_suggestions`, `ai_suggestions_accepted`, `ai_cost_usd` — treatment-only adoption/economic diagnostics.

## Required checks before causal interpretation

1. unique `task_id`;
2. valid cohort values;
3. non-negative duration/cost fields;
4. no impossible `accepted > suggestions`;
5. SRM test;
6. baseline covariate balance;
7. stable event-date coverage across cohorts;
8. no post-treatment variable used as a baseline covariate.
