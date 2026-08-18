AI DEV PRODUCTIVITY EFFECTIVENESS RESEARCH LAB v1.2.25

14B THREE-QUANT MATRIX: Q2_K / Q3_K_M / Q4_K_M are pinned, downloaded/verified separately, then each runs a detailed STRICT 0/1/2/5/12/24/36-layer ladder + ctx512 recovery. Proven 7B remains available in FULL mode.

1) Open 51-ai-dev-productivity-effectiveness-research-lab.sln.
2) Run AIToolEffectivenessLab.Launcher.
3) Use the web UI. No project .cmd workflow is required.
4) Logs are ALWAYS ON and are written automatically under LocalAppData.
5) Level 4 evaluator remains revalidated; Level 5 requires a fresh REAL run under evaluator/resource lifecycle v1.2.25 before it can close again.
6) Tab 13 = sequential 3×3 runtime matrix: Local Transformers / Ollama / LM Studio × CORE / CONTRACT / HARD.
7) Tab 14 = Hardware Capacity Lab: main run is 14B Q2_K → Q3_K_M → Q4_K_M, each with STRICT 0/1/2/5/12/24/36 layers + ctx512 recovery, then 3B control. FULL mode prepends the proven 7B ladder and appends references. Every quant has its own detailed UI zone and pinned artifact evidence.
8) Tab 15 = Local Model Chat: live STRICT llama.cpp chat with manual load/generation settings and persistent conversation history.
9) Tab 16 = Resource Supervisor: CPU/RAM/pagefile/GPU/disk/network/process/sensors + preflight/isolation/verified cleanup.
10) Acceptance Center holds clickable evidence files with SHA-256 verification.
11) Pyramid stays compact; Evidence → jumps to the matching Acceptance Center level.

Resource claim boundary:
- High CPU/GPU utilization alone is normal during inference and is not treated as an emergency.
- Temperature/power/fan data is recorded only when a real sensor provider exposes it; missing values remain UNAVAILABLE.
- v1.2.25 build tests validate implementation logic, but target-PC cleanup and sensor behavior still require a fresh real-machine run/evidence receipt.

Important AI claim boundary:
- REAL AI benchmark = real model behavior on coding tasks.
- SYNTHETIC RCT = validation of analysis mechanics, not proof that humans became faster.
- REAL human productivity requires actual control-vs-AI telemetry.

NEW: start the separate 52-local-transformers-hot-server project first. Project 51 talks to Local Transformers only through http://127.0.0.1:8152.

12) If 3B/7B are unmeasured, Sweet Spot is explicitly PROVISIONAL / LADDER INCOMPLETE. No manual model download is required.
13) Companion Local Transformers Hot Server must be v1.0.2 or newer.


DISK FIX v1.2.18: free-disk percentage is NOT a Capacity/benchmark workload gate. Already-cached/verified models are never blocked by `Disk C: ... (5.0%)`. Disk remains telemetry only during load. Only a genuinely missing model download uses an absolute-byte guard: expected file bytes + reserve must physically fit.
STRICT FIX v1.2.19: 2/5/10/25/50/75% mean approximate MODEL LAYER OFFLOAD, NOT a GPU utilization cap. Explicit profiles now bypass LM Studio hidden load defaults and launch its bundled Vulkan llama.cpp with exact GPU-layer counts 1/2/3/7/14/21, KV cache in RAM, parallel=1, batch=128, ubatch=64 and NO mlock. GPU engine may still reach 100% during compute; the UI reports that separately from GPU memory and layer count.


RAM GATE FIX v1.2.21 (retained in v1.2.25): Capacity Lab never blocks an already-cached/verified model because RAM crosses 95% or drops below 512 MB. `ram_min_available_mb=0`; pagefile minimums are also 0. RAM/pagefile remain telemetry only. A model that reaches HEALTHY proceeds to benchmark.

FORENSIC FIX v1.2.16:
- MODEL GPU PEAK is llama-server PID-scoped only; HOST GPU Δ is separate and never mislabeled as model memory.
- OBSERVED ACTUAL comes from the live llama-server command line when HEALTHY was never reached.
- Real `lms load` percentage is streamed and retained on failure.
- HTTP 500 body from LM Studio native REST load is preserved.
- GPU layers OFF is not described as pure CPU/RAM unless observed KV policy also confirms that.