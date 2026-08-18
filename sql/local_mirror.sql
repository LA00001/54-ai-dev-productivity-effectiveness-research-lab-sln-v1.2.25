-- Local SQL mirror of the primary aggregate.
-- Useful when explaining the same metric logic without access to a YT/YQL cluster.
SELECT
    cohort,
    COUNT(*) AS tasks,
    AVG(cycle_minutes) AS avg_cycle_minutes,
    AVG(review_minutes) AS avg_review_minutes,
    AVG(defects_7d * 1.0) AS defect_rate
FROM dev_tasks
WHERE event_date >= '2026-07-01'
GROUP BY cohort
ORDER BY cohort;
