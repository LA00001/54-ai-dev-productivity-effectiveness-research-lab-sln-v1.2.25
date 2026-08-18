# Release 1.2.19 — Strict 7B Layer-Offload Recovery

Target-PC v1.2.18 evidence proved the old `GPU 2%` label was misleading. LM Studio did honor the layer ratio (`--n-gpu-layers 1`), but its managed defaults simultaneously enabled `--kv-offload`, `--batch-size 2048`, `--ubatch-size 512`, `--parallel 4` and `--mlock`. RAM reached 98.2% and the engine crashed before healthy.

v1.2.19 changes the experiment, not just the label:

- explicit 7B low/partial profiles use the LM Studio-bundled Vulkan `llama-server.exe` directly;
- exact layer mappings: 1 / 2 / 3 / 7 / 14 / 21 for approximate 2 / 5 / 10 / 25 / 50 / 75% layer offload;
- KV cache forced to RAM (`--no-kv-offload`);
- `parallel=1`;
- batch / ubatch = 128 / 64;
- no `--mlock`;
- exact context and dedicated `capacity-*` alias;
- strict process is stopped before the normal LM Studio control-plane server is restored;
- CLI estimator is skipped for strict profiles because it does not represent this explicit configuration;
- UI says `GPU LAYERS`, shows exact layer count, and explicitly states that layer ratio is not a GPU-utilization cap;
- process-scoped GPU engine peak is recorded separately from GPU memory.

AUTO and MAX remain LM Studio-managed comparison modes. The proven 3B GPU MAX control remains unchanged.
