# Statistical Methods

## Estimand

For a metric `Y`, the basic effect is:

`ATE_hat = mean(Y_ai) - mean(Y_control)`

The UI additionally reports **directional uplift** so that positive means "better" for both lower-is-better and higher-is-better metrics.

## Bootstrap confidence interval

The lab resamples each cohort with replacement and records the difference in means. Percentiles of that empirical distribution form the interval.

Why included: it avoids pretending that all developer metrics are perfectly Gaussian.

## Permutation test

Under the sharp null that cohort labels are exchangeable, the lab repeatedly shuffles labels and compares the absolute shuffled difference with the observed difference.

Why included: it is easy to explain and aligns with randomized-experiment intuition.

## CUPED

For cycle time only, the pre-period cycle-time covariate `X` is used:

`Y_adj = Y - theta * (X - mean(X))`

with `theta = cov(Y, X) / var(X)`.

The UI reports variance reduction. CUPED is not applied to unrelated metrics because the chosen pre-period covariate would not have the same interpretation.

## Sample Ratio Mismatch

For an expected 50/50 split, the lab computes a chi-square statistic and exact df=1 survival probability via the complementary error function. `p < 0.01` is treated as an assignment/data-pipeline alert.

## Balance

Numeric baseline covariates use standardized mean difference. `|SMD| < 0.1` is displayed as a practical balance heuristic, not as a theorem.

## Effect size

Cohen-style standardized difference and Hedges' small-sample correction are reported alongside raw units. Raw units remain primary because "minutes saved" has clearer physical meaning than an abstract standardized score.

## MDE

The power tab uses a two-group normal approximation at α=.05 and power=.80. It is intentionally labeled an approximation.

## Guardrail decision rule

A rollout is not "successful" merely because the primary p-value is small. The demo decision requires:

- cycle-time directional uplift > 3%;
- permutation p-value < .05;
- no significant material regression in review time, defects or quality score.

Thresholds are demo configuration, not universal business rules.
