# Real human experiment import

For a causal claim such as “AI reduced developer cycle time”, use real control-vs-AI telemetry with a defensible assignment mechanism and provenance.

Minimum columns: `task_id`, `cohort`, `cycle_minutes`; `cohort` is `control` or `ai`.

For CUPED and balance diagnostics, include `pre_cycle_minutes`. For guardrails include review/rework/defects/tests. For heterogeneous effects include team/task_type/complexity. For adoption/economics include AI activity, suggestions, acceptance and cost.

After browser import the active data source becomes `REAL_HUMAN_IMPORT`. The same Experiment Studio then computes effect, uncertainty, guardrails, balance, segments, MDE and monitoring on those rows.
