# Release 1.2.12 — Verified Cache Recovery & Pauseable Heavy Downloads

## Why this release exists
A real target-PC v1.2.11 Capacity run downloaded the complete 3B Q4_K_M GGUF, but the application rejected it because the build carried an older upstream SHA-256 pin. The downloaded digest matched the current LM Studio Community artifact. The file was valid; the acquisition contract was stale.

## Fixes
- 3B SHA-256 updated to `16fddf54a0b8212b0d36d6797fdfeb12da5ee6b2864383df4a74d861ab6ec915`.
- 3B revision pinned to `1f377998982c267a9364c3ff286d69e40af953fe`.
- 7B remains SHA-256 `7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7`, pinned to revision `2f71e410e3ef52f56324ef193ec45271f7727db1`.
- Existing complete GGUF is verified before network transfer and reused immediately.
- Successful verification gets a local size/mtime-bound receipt so unchanged files skip later full hashing.
- Verified cache + failed `lms import` no longer triggers another multi-GB download.
- Download Pause / Resume added to Hardware Capacity Lab; progress is preserved and resumed from the saved byte offset.
- Transient network/reset/read errors retry indefinitely with bounded backoff instead of becoming `DOWNLOAD_FAIL`; only explicit user stop or deterministic fatal artifact/protocol errors terminate acquisition.
- Capacity Stop cooperatively cancels the active transfer while preserving the partial GGUF for the next run.
- Range-first transport remains resilient to target-PC connection resets.

## Expected target-PC behavior
With the v1.2.11 3B file still present under LocalAppData, v1.2.12 should hash/recognize that same file and go directly to `lms import`, then memory estimate → GPU MAX load → benchmark. It must not download 3B again.

## Claim boundary
Build tests verify cache/pin/pause/import-control logic. Actual 3B/7B GPU capability still requires a fresh Capacity Lab run on the target Windows machine.
