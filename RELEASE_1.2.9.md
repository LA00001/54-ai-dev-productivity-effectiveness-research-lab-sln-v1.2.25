# Release 1.2.9 · Resilient Heavy-Model Acquisition

v1.2.9 is a target-PC Capacity Lab reliability release built from the real v1.2.8 evidence chain.

## Why this release exists

The first completed Hardware Capacity Lab proved the 135M/1.5B stages but did **not** measure 3B or 7B hardware capability. Both heavy LM Studio targets failed during model acquisition before memory estimate, GPU load or inference:

- the native LM Studio downloader could remain at a nearly fixed byte count for a very long time;
- the old CLI fallback used a bare repository identifier and failed artifact resolution;
- the UI classified this as `RUNTIME_FAIL`, which could be misread as a machine/model limit;
- the Sweet Spot card still looked final even though two required ladder targets were unmeasured.

Those are acquisition/infrastructure findings, not evidence that the target PC cannot run 3B or 7B.

## What changed

### Automatic acquisition chain

Missing LM Studio models now use a bounded, UI-driven chain:

1. discover the local LM Studio catalog;
2. try LM Studio native REST download using the exact Hugging Face repository URL + `Q4_K_M`;
3. abandon a no-progress native transfer after 240 seconds and cap that native phase at 900 seconds;
4. retry with `lms get` using the explicit Hugging Face URL + quantization;
5. if that path fails, resume-download the exact GGUF into the application download cache;
6. verify the heavy 3B/7B GGUF SHA-256 when direct fallback is used;
7. automatically `lms import` it back into LM Studio;
8. rediscover the imported model before memory estimate/load begins.

No manual model download is part of the normal Capacity Lab workflow.

### Truthful Capacity Lab semantics

- Model acquisition failure is now `DOWNLOAD_FAIL`, not `RUNTIME_FAIL` or `HARDWARE_LIMIT`.
- `HARDWARE_LIMIT` can only be produced after the hardware/load path actually reaches a resource/memory limit.
- Download duration is persisted even when acquisition fails.
- If any required ladder target remains unmeasured, Operational Sweet Spot is explicitly `PROVISIONAL · LADDER INCOMPLETE` and no final champion is claimed.

### Exact heavy-model artifacts

The ladder pins exact Q4_K_M filenames for the LM Studio targets. Direct fallback for 3B/7B also pins expected SHA-256 so a partial/corrupt download cannot silently enter the benchmark.

### Runtime compatibility

Project 53 v1.2.9 requires Local Transformers Hot Server **v1.0.2 or newer**. v1.0.2 is the already validated companion that correctly distinguishes launcher PID from the actual DirectML runtime PID.

## Evidence carried forward

The append-only evidence chain now contains:

- the target-PC v1.2.8 + Hot Server v1.0.2 clean 3×3 release PASS;
- verified LM Studio HOT cleanup evidence;
- the target-PC heavy-model acquisition regression from the first Capacity Lab;
- v1.2.9 resilient-acquisition build acceptance.

Historical evidence remains unchanged; new receipts are appended with SHA-256 integrity metadata.

## Claim boundary

Build/regression validation proves that the acquisition fallback, classification, persistence and provisional-selection rules are implemented. It does **not** claim that the target Windows/Iris Xe machine can load or run Qwen2.5-Coder 3B/7B. That conclusion requires a fresh v1.2.9 Capacity Lab in which those models reach memory estimate/load/inference.
