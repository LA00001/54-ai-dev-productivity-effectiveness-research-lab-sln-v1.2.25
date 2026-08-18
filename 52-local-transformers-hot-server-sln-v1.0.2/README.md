# 52 · Local Transformers Hot Server v1.0.2

Persistent localhost control plane for **HuggingFaceTB/SmolLM2-135M-Instruct** on **PyTorch + DirectML**.

The controller is intentionally separate from the model process:

`controller :8152 -> persistent model worker -> DirectML -> SmolLM2`

Killing/unloading the worker releases model/GPU memory while the controller remains `READY`. The main AI Effectiveness Lab connects only through HTTP and never imports `torch` or `transformers` for Local Transformers.


## v1.0.2 Windows redirector PID fix

A target-PC v1.2.8 matrix proved that the DirectML runtime can legitimately expose two PIDs on Windows: the `python.exe` process returned by `Popen` may be a venv/redirector launcher, while `os.getpid()` inside `model_worker.py` belongs to the real interpreter that owns Torch/DirectML/model memory. v1.0.1 incorrectly treated this as stale IPC and killed a healthy worker. v1.0.2 keeps the generation-scoped queue and request-id protocol, records both `launcher_pid` and `runtime_pid`, accepts the redirected relationship, and monitors both processes.

## v1.0.1 reliability hardening

A target-PC matrix run exposed a worker IPC race: an EOF/handshake frame from a previous worker generation could be consumed after a restart, producing `worker_died rc=None` or an empty result batch even though the controller stayed READY. v1.0.1 gives every worker generation a private queue, verifies handshake PID, tags commands with request ids, validates result cardinality and performs one bounded worker recovery. Correlation ids are preserved across controller/worker/error logs.

## API

- `GET /api/health` — server/runtime/worker/model state
- `GET /api/models` — cached/default models
- `GET /api/resources` — controller + worker process resources
- `GET /api/events` — recent lifecycle events
- `GET /api/jobs` — background runtime/model jobs
- `POST /api/runtime/verify` — verify/adopt a DirectML runtime
- `POST /api/runtime/install` — install/repair canonical runtime
- `POST /api/model/load` — hot-load model into persistent worker
- `POST /api/model/unload` — terminate model worker and release memory
- `POST /api/generate` — real inference, auto-loads model when needed

Default endpoint: `http://127.0.0.1:8152`

## Runtime policy

The service keeps one **registered** runtime path. On first start it may adopt a previously validated DirectML runtime from older labs. Once registered it stops scanning multiple directories on every request. If the registered runtime breaks, the UI can install/repair a canonical runtime under `%LOCALAPPDATA%\LocalTransformersHotServer\runtime\directml-py311`.

The model process is disposable by design. `MODEL UNLOADED` is healthy and does **not** change server readiness.

## Idle resource safety

The controller stays hot, but the heavy model worker is automatically terminated after 300 seconds of inactivity by default (`LOCAL_TRANSFORMERS_IDLE_UNLOAD_SECONDS`). This releases DirectML/model memory without changing `SERVER READY`.
