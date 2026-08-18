# Architecture

The controller uses only Python standard library modules. Heavy ML dependencies live in a child process launched by the registered DirectML runtime.

This creates four independent states:

1. `SERVER READY` — localhost API is alive.
2. `RUNTIME VERIFIED` — registered Python has torch/transformers/torch-directml.
3. `WORKER RUNNING/STOPPED` — heavy child process lifecycle.
4. `MODEL LOADED/UNLOADED` — model residency.

`/api/model/unload` terminates the worker process. This is deliberately stronger than `del model`: DirectML allocations leave with the process, while the controller stays online.


## v1.0.1 IPC isolation

Worker stdout is generation-scoped. A reader thread can only enqueue frames into the queue owned by the exact process it was created for. Controller commands add request ids, the handshake PID must match the child PID, and stale/unrelated protocol frames are ignored. A recoverable worker transport/process failure gets one bounded clean restart; repeated failure is returned as infrastructure error with correlation id.


## v1.0.2 Windows worker identity

Worker identity is protocol-scoped, not based on launcher/runtime PID equality. Each worker generation owns a private stdout queue and all commands use request ids. On Windows, `launcher_pid` may differ from `runtime_pid` when a virtual-environment Python redirector starts the real interpreter. Both PIDs are exposed in health/resource telemetry; the runtime PID is treated as the model-owning process when reported.
