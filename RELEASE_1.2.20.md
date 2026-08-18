# Release 1.2.20 — RAM Telemetry-Only Capacity Run

The Capacity Lab no longer rejects an already-loaded/cached model because Windows RAM crosses an arbitrary project threshold.

## Key correction

- `ram_min_available_mb = 0`
- `pagefile_min_free_mb = 0`
- RAM/pagefile pressure remains visible in receipts but is non-blocking.
- A 7B profile that reaches `HEALTHY` proceeds to the frozen benchmark instead of being reclassified as `LOAD_FAILED_RESOURCE_PRESSURE` because only 347 MB remained.
- Thermal critical telemetry remains available as an independent safety signal.
- New model downloads still use exact expected-file-bytes + reserve disk checks.

The STRICT low-to-high 7B layer ladder from v1.2.19 is unchanged.
