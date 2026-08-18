# Production Readiness Notes

This repository is intentionally local, but its boundaries are designed so the research core can be moved behind production data services.

## Already separated

- metric definitions are centralized;
- statistics are independent of HTTP/UI;
- data generation is isolated from experiment analysis;
- YQL is a separate extraction layer;
- experiment history is append-only JSONL;
- UI consumes JSON APIs rather than importing Python internals;
- the Visual Studio launcher waits on a lightweight health contract and kills only project-owned processes.

## Before real organizational use

- replace synthetic generator with governed telemetry ingestion;
- define randomization unit and exposure logging centrally;
- add cluster-aware standard errors when randomization is team/developer level;
- add multiplicity policy for secondary/segment metrics;
- validate CUPED covariates against leakage;
- use the organization's approved statistical library for final decisions;
- execute YQL with real table schemas, sort keys, partitions and query profiles;
- add authentication/authorization if the UI leaves localhost;
- register metric owners, freshness SLA and alert routing;
- persist experiment metadata in a durable database rather than local JSONL.
