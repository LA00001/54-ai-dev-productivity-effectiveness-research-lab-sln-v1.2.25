# Release 1.2.17 — 7B Low-to-High Capacity Ladder

This build changes the actual Capacity Lab execution order requested after the v1.2.16 forensic fixes. The verified 7B Q4_K_M artifact is still resolved once and reused. The first real load probe is now GPU 2%, followed by 5%, 10%, 25%, 50%, 75%, AUTO, MAX, GPU layers OFF, ctx1024 recovery, and memory-tuned recovery. Only after all eleven 7B profiles does the proven 3B GPU MAX control run.

The UI zones, flow strip, backend DEFAULT_TARGETS, run receipts, and regression tests all use the same order. All v1.2.16 diagnostic fixes are preserved.
