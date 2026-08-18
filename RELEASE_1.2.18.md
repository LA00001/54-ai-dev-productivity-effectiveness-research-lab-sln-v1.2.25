# Release 1.2.18 — Capacity Disk Preflight Fix

This build fixes a false Capacity Lab hardware block discovered on the target Windows machine: an already-downloaded/verified 7B model was rejected because drive C: had about 23.4 GiB free but only ~5% free on a large volume.

## Fixed

- **Disk free percentage no longer participates in workload safety at all.** Capacity/benchmark model loads are never rejected because a volume is below an arbitrary free-space percentage.
- Resource Supervisor disk state is **telemetry-only** for workload preflight. It cannot produce `resource_preflight:Disk ...` or `LOAD_FAILED_RESOURCE_PRESSURE` for a cached model load.
- The Resource Supervisor UI no longer advertises a `5% free` disk requirement.
- Download protection remains, but it is now clearly separate: when a model file is actually missing, Capacity Lab compares **expected download bytes + configured reserve** with real free bytes on the download volume.
- A verified/cached 7B GGUF therefore proceeds directly to the requested 2% → 5% → 10% → ... load ladder regardless of disk percentage.
- All v1.2.16/v1.2.17 7B diagnostics, low-to-high ordering, PID-scoped GPU attribution, streamed load progress, observed llama-server config, HTTP error-body retention, cleanup and 3B control remain intact.

## Regression coverage

A target-shaped regression case asserts that ~23.4 GiB free on a large C: volume does **not** enter the Resource Supervisor critical list. Separate tests verify that a real new download is still rejected if `model bytes + reserve` physically cannot fit.
