# Release 1.0.0 · Local Transformers Hot Server

Persistent local control plane for `HuggingFaceTB/SmolLM2-135M-Instruct` on DirectML.

The key contract is that these states are independent:

- `SERVER READY`
- `RUNTIME VERIFIED / NOT_READY`
- `WORKER RUNNING / STOPPED`
- `MODEL LOADED / UNLOADED`

Project 51 connects only over HTTP.
