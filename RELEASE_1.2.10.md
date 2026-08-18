# Release 1.2.10 · Direct Heavy-Model Acquisition

Urgent Capacity Lab patch from target-PC v1.2.9 evidence.

- Reorders Capacity Lab to 3B → 7B → 135M → Ollama 1.5B → LM Studio 1.5B.
- 3B/7B bypass the repeatedly-stalling LM Studio 0.4.20 native downloader and use resumable direct Hugging Face GGUF download first.
- Automatic `lms import` remains part of the workflow; no manual model download/import is required.
- `lms get` is fallback #2; LM Studio native REST download is a short final fallback with 60 s no-progress detection and 180 s phase cap.
- 3B and 7B each receive an independent safe hardware estimate instead of automatically skipping 7B after a smaller-model limit.
- Existing evidence is retained append-only.

This build validates control-flow and regression tests here; actual multi-gigabyte download and Iris Xe load must be confirmed on the target Windows PC.
