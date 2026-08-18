# Release 1.2.6 · Local Transformers Hot Server integration

- Separate project 52 owns PyTorch + Transformers + DirectML + SmolLM2.
- Project 51 connects only to `127.0.0.1:8152`.
- Server readiness is independent from model residency.
- Fixed v1.2.5 `NameError: provider_status is not defined` in matrix preflight.
- Local Transformers cleanup is an API unload, not a broad Python process kill.
