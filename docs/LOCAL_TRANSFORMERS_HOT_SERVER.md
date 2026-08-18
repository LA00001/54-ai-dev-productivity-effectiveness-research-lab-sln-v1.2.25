# Local Transformers Hot Server integration

Project 51 no longer owns the DirectML/Transformers runtime. The heavy runtime lives in the separate project:

`52-local-transformers-hot-server-sln-v1.0.2`

Default API: `http://127.0.0.1:8152`

## Lifecycle

1. Start project 52 from its `.sln`.
2. The controller becomes `SERVER READY` immediately.
3. Runtime verification/adoption happens independently.
4. SmolLM2 can be `LOADED` or `UNLOADED` without changing server readiness.
5. Project 51 calls only HTTP endpoints for health, generation, model load/unload and runtime control.

## Integration endpoints

- `GET /api/health`
- `GET /api/models`
- `GET /api/resources`
- `POST /api/generate`
- `POST /api/model/load`
- `POST /api/model/unload`
- `POST /api/runtime/verify`
- `POST /api/runtime/install`

## Resource ownership

Project 52 owns the model-worker PID. Project 51 never kills arbitrary `python.exe` processes for Local Transformers. Resource cleanup is requested through `/api/model/unload`; the controller stays online.
