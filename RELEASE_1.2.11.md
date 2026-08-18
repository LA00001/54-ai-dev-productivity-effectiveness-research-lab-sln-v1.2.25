# Release 1.2.11 · Resilient Large-File Transport

## Why this patch exists

A real target-PC Capacity Lab run reached the heavy-first 3B download and reproduced a transport reset:

`URLError: <urlopen error [WinError 10054] ... connection ... forcibly closed ...>`

This is a network-transfer failure. It is not a model-quality result and not a hardware-capacity result.

## Fix

- Keep the heavy-first queue: **3B → 7B → 135M → Ollama 1.5B → LM Studio 1.5B**.
- **FAST START:** the 3B/7B download is dispatched before expensive Windows WMI/GPU/thermal snapshots and before provider isolation. Downloading a GGUF is network/disk work and does not require unloading every runtime first.
- Capacity provider isolation now reuses one authoritative precheck snapshot and skips duplicate per-provider WMI snapshots. Full lifecycle snapshots remain around model load/workload/final cleanup.
- The UI therefore moves to `DOWNLOAD · FAST START` immediately; the record stores `first_download_dispatch_ms` so startup delay is measurable instead of invisible.
- Reuse any bytes already present in `%LOCALAPPDATA%\\AIToolEffectivenessResearchLab\\downloads`.
- First transport: Windows `curl.exe` with:
  - redirect following;
  - output-file resume (`-C -` / `--continue-at -`);
  - HTTP/1.1;
  - retry-all-errors including connection resets/refused connections;
  - low-speed detection and a **60-second outer no-progress fuse** instead of waiting minutes on a dead socket.
- Second transport: independent **8 MiB HTTP Range chunks**. Each chunk is downloaded to a temporary file and appended only after the whole requested range is received. A WinError 10054 therefore retries one chunk rather than the whole GGUF.
- SHA-256 verification remains mandatory for pinned 3B/7B artifacts.
- A complete but hash-invalid file is removed before chunk rebuild so a corrupt EOF cannot poison resume forever.
- After verified acquisition, the existing unattended `lms import` path remains unchanged.

## Claim boundary

Build tests validate retry/resume/control-flow behavior without pretending to download several gigabytes in CI. Actual 3B/7B acquisition and GPU capacity still require the fresh target-PC Capacity Lab run.
