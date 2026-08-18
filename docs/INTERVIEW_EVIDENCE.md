# Interview Evidence

## "How would you evaluate whether an AI coding tool actually helps?"

Use a controlled rollout with a clearly defined unit of randomization. Pre-register one speed outcome such as cycle time, pair it with quality/review guardrails, validate SRM and baseline balance, estimate effect in raw units, add uncertainty with randomization/bootstrap methods, use CUPED when a predictive pre-period covariate exists, inspect predefined heterogeneous effects, then monitor the metric after rollout for drift or decay.

## "Why not just compare average task time before and after?"

Before/after comparisons mix the AI effect with seasonality, task composition, developer mix and learning effects. Randomized concurrent control reduces those confounders. The project still surfaces composition differences because broken assignment or telemetry can reintroduce bias.

## "What does a significant result mean physically?"

The project keeps the raw effect in minutes visible next to standardized effect size and p-value. Statistical significance says little about whether the saved time is materially useful, so the decision gate also requires a practical uplift threshold.

## "Where does YQL fit?"

YQL is the extraction/aggregation layer over large telemetry. The examples demonstrate projection, partition/date filtering, grouped cohort metrics, segment aggregation and rolling monitoring windows. Statistical resampling is then performed in Python in this local lab.
