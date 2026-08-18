from __future__ import annotations

import copy
import json
import os
import re
import shutil
import threading
import time
import uuid
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .ai_providers import provider_status
from .coding_benchmark import run_benchmark
from .coding_tasks import SUITES


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class HardwareLimit(RuntimeError):
    pass


class ModelDownloadError(RuntimeError):
    pass


class ModelImportError(RuntimeError):
    pass


def _build_14b_targets() -> tuple[dict[str, Any], ...]:
    """Official Qwen2.5-Coder-14B three-quant hardware-envelope matrix.

    Each GGUF is acquired once (official Qwen Hugging Face repo + pinned SHA-256)
    and then reused across an explicit STRICT llama.cpp layer ladder.  The model
    has 48 transformer layers; percentages in labels describe layer share only.
    """
    source = "Qwen/Qwen2.5-Coder-14B-Instruct-GGUF"
    quant_meta = {
        "Q2_K": {
            "filename": "qwen2.5-coder-14b-instruct-q2_k.gguf",
            "bytes": 5770497408,
            "sha256": "4542a8bb0c0ae6fb3dafeb305c61a8d6b2f894e96bb667d60cda105a1f313176",
            "revision": "fbbd41c3299ef596c08a5541a0c4aca9b2c5772f",
        },
        "Q3_K_M": {
            "filename": "qwen2.5-coder-14b-instruct-q3_k_m.gguf",
            "bytes": 7339203968,
            "sha256": "93b69ebf2883dcd4d8fa0ebd4b4589ae0f3eedc721ac391a46d36d90762f4640",
            "revision": "fbbd41c3299ef596c08a5541a0c4aca9b2c5772f",
        },
        "Q4_K_M": {
            "filename": "qwen2.5-coder-14b-instruct-q4_k_m.gguf",
            "bytes": 8988110272,
            "sha256": "c1e659736d89ac1065fb495330fb824d94001974a4bfa78e7270e43476a8d940",
            "revision": "d0a692ef765eefbf2fabb130b3cb2e8917e3d225",
        },
    }
    # Start low and climb exactly like the proven 7B methodology.  Context 1024
    # is deliberate for the first 14B envelope; a dedicated 512 recovery probe
    # is appended to each quantization.
    ladder = [
        (0, "0 GPU layers", "off"),
        (1, "~2% · 1 layer", "0.02"),
        (2, "~4% · 2 layers", "0.04"),
        (5, "~10% · 5 layers", "0.10"),
        (12, "~25% · 12 layers", "0.25"),
        (24, "~50% · 24 layers", "0.50"),
        (36, "~75% · 36 layers", "0.75"),
    ]
    rows: list[dict[str, Any]] = []
    for quant, meta in quant_meta.items():
        qslug = quant.lower().replace("_", "")
        group = "14B_" + quant
        for layers, layer_label, gpu in ladder:
            pct = "OFF" if layers == 0 else layer_label.split(" · ", 1)[0]
            rows.append({
                "target_id": f"lmstudio-qwen-coder-14b-{qslug}-l{layers:02d}",
                "label": f"Qwen2.5-Coder 14B · {quant} · {layer_label} · STRICT",
                "provider": "lmstudio", "model": "qwen2.5-coder-14b-instruct", "parameter_class": "14B",
                "capacity_group": group, "quant_group": quant, "recovery_zone": "STRICT_CLIMB",
                "mode_label": f"{quant} · STRICT LAYER OFFLOAD · {layer_label}",
                "source": source, "quantization": quant,
                "expected_download_bytes": meta["bytes"], "filename": meta["filename"],
                "expected_sha256": meta["sha256"], "revision": meta["revision"],
                "match_hints": ["qwen2.5", "coder", "14b", "instruct", qslug],
                "gpu": gpu, "context_length": 1024, "load_strategy": "llama_direct_strict",
                "direct_n_gpu_layers": layers, "eval_batch_size": 64, "ubatch_size": 32, "parallel": 1,
                "flash_attention": True, "offload_kv_cache_to_gpu": False, "auto_download": True,
                "download_reserve_gb": 0.0,
                "quant_bytes": meta["bytes"], "quant_sha256": meta["sha256"],
            })
        rows.append({
            "target_id": f"lmstudio-qwen-coder-14b-{qslug}-recovery512",
            "label": f"Qwen2.5-Coder 14B · {quant} · Recovery 12 layers / ctx512",
            "provider": "lmstudio", "model": "qwen2.5-coder-14b-instruct", "parameter_class": "14B",
            "capacity_group": group, "quant_group": quant, "recovery_zone": "MEMORY_RECOVERY",
            "mode_label": f"{quant} · MEMORY RECOVERY · 12 layers · CTX 512",
            "source": source, "quantization": quant,
            "expected_download_bytes": meta["bytes"], "filename": meta["filename"],
            "expected_sha256": meta["sha256"], "revision": meta["revision"],
            "match_hints": ["qwen2.5", "coder", "14b", "instruct", qslug],
            "gpu": "0.25", "context_length": 512, "load_strategy": "llama_direct_strict",
            "direct_n_gpu_layers": 12, "eval_batch_size": 32, "ubatch_size": 16, "parallel": 1,
            "flash_attention": True, "offload_kv_cache_to_gpu": False, "auto_download": True,
            "download_reserve_gb": 0.0,
            "quant_bytes": meta["bytes"], "quant_sha256": meta["sha256"],
        })
    return tuple(rows)


class CapacityLabManager:
    """Sequential machine-capacity ladder with automatic model lifecycle.

    Capacity is deliberately separate from the 3x3 release matrix. The release matrix
    asks whether the build/runtime/evaluator is healthy. This lab asks how large a model
    this particular machine can operate safely and what the quality/latency/resource
    trade-off looks like.
    """

    # v1.2.19: 7B remains the primary hardware-envelope experiment; disk percentage is not a workload gate, and the
    # ladder now starts from the gentlest explicit offload and climbs upward:
    # 2% -> 5% -> 10% -> 25% -> 50% -> 75% -> AUTO -> MAX.
    # GPU-layer-off and memory-recovery controls follow; one verified 7B GGUF/model key is reused across every profile.
    FOURTEEN_B_TARGETS: tuple[dict[str, Any], ...] = _build_14b_targets()

    DEFAULT_TARGETS: tuple[dict[str, Any], ...] = (
        {'target_id': 'lmstudio-qwen-coder-7b-gpu02',
         'label': 'Qwen2.5-Coder 7B · GPU layers ~2% · STRICT',
         'provider': 'lmstudio', 'model': 'qwen2.5-coder-7b-instruct', 'parameter_class': '7B',
         'capacity_group': '7B_RECOVERY', 'recovery_zone': 'LOW_GPU', 'mode_label': 'STRICT LAYER OFFLOAD · ~2% · 1 layer',
         'source': 'lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF', 'quantization': 'Q4_K_M',
         'expected_download_bytes': 4680000000, 'filename': 'Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf',
         'expected_sha256': '7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7',
         'revision': '2f71e410e3ef52f56324ef193ec45271f7727db1',
         'match_hints': ['qwen2.5', 'coder', '7b', 'instruct'], 'gpu': '0.02', 'context_length': 2048, 'load_strategy': 'llama_direct_strict', 'direct_n_gpu_layers': 1, 'eval_batch_size': 128, 'ubatch_size': 64, 'parallel': 1, 'flash_attention': True, 'offload_kv_cache_to_gpu': False, 'auto_download': True},
        {'target_id': 'lmstudio-qwen-coder-7b-gpu05',
         'label': 'Qwen2.5-Coder 7B · GPU layers ~5% · STRICT',
         'provider': 'lmstudio', 'model': 'qwen2.5-coder-7b-instruct', 'parameter_class': '7B',
         'capacity_group': '7B_RECOVERY', 'recovery_zone': 'LOW_GPU', 'mode_label': 'STRICT LAYER OFFLOAD · ~5% · 2 layers',
         'source': 'lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF', 'quantization': 'Q4_K_M',
         'expected_download_bytes': 4680000000, 'filename': 'Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf',
         'expected_sha256': '7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7',
         'revision': '2f71e410e3ef52f56324ef193ec45271f7727db1',
         'match_hints': ['qwen2.5', 'coder', '7b', 'instruct'], 'gpu': '0.05', 'context_length': 2048, 'load_strategy': 'llama_direct_strict', 'direct_n_gpu_layers': 2, 'eval_batch_size': 128, 'ubatch_size': 64, 'parallel': 1, 'flash_attention': True, 'offload_kv_cache_to_gpu': False, 'auto_download': True},
        {'target_id': 'lmstudio-qwen-coder-7b-gpu10',
         'label': 'Qwen2.5-Coder 7B · GPU layers ~10% · STRICT',
         'provider': 'lmstudio', 'model': 'qwen2.5-coder-7b-instruct', 'parameter_class': '7B',
         'capacity_group': '7B_RECOVERY', 'recovery_zone': 'LOW_GPU', 'mode_label': 'STRICT LAYER OFFLOAD · ~10% · 3 layers',
         'source': 'lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF', 'quantization': 'Q4_K_M',
         'expected_download_bytes': 4680000000, 'filename': 'Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf',
         'expected_sha256': '7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7',
         'revision': '2f71e410e3ef52f56324ef193ec45271f7727db1',
         'match_hints': ['qwen2.5', 'coder', '7b', 'instruct'], 'gpu': '0.10', 'context_length': 2048, 'load_strategy': 'llama_direct_strict', 'direct_n_gpu_layers': 3, 'eval_batch_size': 128, 'ubatch_size': 64, 'parallel': 1, 'flash_attention': True, 'offload_kv_cache_to_gpu': False, 'auto_download': True},
        {'target_id': 'lmstudio-qwen-coder-7b-gpu25',
         'label': 'Qwen2.5-Coder 7B · GPU layers ~25% · STRICT',
         'provider': 'lmstudio', 'model': 'qwen2.5-coder-7b-instruct', 'parameter_class': '7B',
         'capacity_group': '7B_RECOVERY', 'recovery_zone': 'PARTIAL_GPU', 'mode_label': 'STRICT LAYER OFFLOAD · ~25% · 7 layers',
         'source': 'lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF', 'quantization': 'Q4_K_M',
         'expected_download_bytes': 4680000000, 'filename': 'Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf',
         'expected_sha256': '7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7',
         'revision': '2f71e410e3ef52f56324ef193ec45271f7727db1',
         'match_hints': ['qwen2.5', 'coder', '7b', 'instruct'], 'gpu': '0.25', 'context_length': 2048, 'load_strategy': 'llama_direct_strict', 'direct_n_gpu_layers': 7, 'eval_batch_size': 128, 'ubatch_size': 64, 'parallel': 1, 'flash_attention': True, 'offload_kv_cache_to_gpu': False, 'auto_download': True},
        {'target_id': 'lmstudio-qwen-coder-7b-gpu50',
         'label': 'Qwen2.5-Coder 7B · GPU layers ~50% · STRICT',
         'provider': 'lmstudio', 'model': 'qwen2.5-coder-7b-instruct', 'parameter_class': '7B',
         'capacity_group': '7B_RECOVERY', 'recovery_zone': 'PARTIAL_GPU', 'mode_label': 'STRICT LAYER OFFLOAD · ~50% · 14 layers',
         'source': 'lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF', 'quantization': 'Q4_K_M',
         'expected_download_bytes': 4680000000, 'filename': 'Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf',
         'expected_sha256': '7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7',
         'revision': '2f71e410e3ef52f56324ef193ec45271f7727db1',
         'match_hints': ['qwen2.5', 'coder', '7b', 'instruct'], 'gpu': '0.50', 'context_length': 2048, 'load_strategy': 'llama_direct_strict', 'direct_n_gpu_layers': 14, 'eval_batch_size': 128, 'ubatch_size': 64, 'parallel': 1, 'flash_attention': True, 'offload_kv_cache_to_gpu': False, 'auto_download': True},
        {'target_id': 'lmstudio-qwen-coder-7b-gpu75',
         'label': 'Qwen2.5-Coder 7B · GPU layers ~75% · STRICT',
         'provider': 'lmstudio', 'model': 'qwen2.5-coder-7b-instruct', 'parameter_class': '7B',
         'capacity_group': '7B_RECOVERY', 'recovery_zone': 'PARTIAL_GPU', 'mode_label': 'STRICT LAYER OFFLOAD · ~75% · 21 layers',
         'source': 'lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF', 'quantization': 'Q4_K_M',
         'expected_download_bytes': 4680000000, 'filename': 'Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf',
         'expected_sha256': '7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7',
         'revision': '2f71e410e3ef52f56324ef193ec45271f7727db1',
         'match_hints': ['qwen2.5', 'coder', '7b', 'instruct'], 'gpu': '0.75', 'context_length': 2048, 'load_strategy': 'llama_direct_strict', 'direct_n_gpu_layers': 21, 'eval_batch_size': 128, 'ubatch_size': 64, 'parallel': 1, 'flash_attention': True, 'offload_kv_cache_to_gpu': False, 'auto_download': True},
        {'target_id': 'lmstudio-qwen-coder-7b-auto',
         'label': 'Qwen2.5-Coder 7B · AUTO balanced',
         'provider': 'lmstudio', 'model': 'qwen2.5-coder-7b-instruct', 'parameter_class': '7B',
         'capacity_group': '7B_RECOVERY', 'recovery_zone': 'AUTO_MAX', 'mode_label': 'AUTO BALANCED · NO --gpu FLAG',
         'source': 'lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF', 'quantization': 'Q4_K_M',
         'expected_download_bytes': 4680000000, 'filename': 'Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf',
         'expected_sha256': '7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7',
         'revision': '2f71e410e3ef52f56324ef193ec45271f7727db1',
         'match_hints': ['qwen2.5', 'coder', '7b', 'instruct'], 'gpu': 'auto', 'context_length': 2048, 'auto_download': True},
        {'target_id': 'lmstudio-qwen-coder-7b-max',
         'label': 'Qwen2.5-Coder 7B · GPU MAX',
         'provider': 'lmstudio', 'model': 'qwen2.5-coder-7b-instruct', 'parameter_class': '7B',
         'capacity_group': '7B_RECOVERY', 'recovery_zone': 'AUTO_MAX', 'mode_label': 'GPU MAX · PRESSURE PROBE',
         'source': 'lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF', 'quantization': 'Q4_K_M',
         'expected_download_bytes': 4680000000, 'filename': 'Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf',
         'expected_sha256': '7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7',
         'revision': '2f71e410e3ef52f56324ef193ec45271f7727db1',
         'match_hints': ['qwen2.5', 'coder', '7b', 'instruct'], 'gpu': 'max', 'context_length': 2048, 'auto_download': True},
        {'target_id': 'lmstudio-qwen-coder-7b-off',
         'label': 'Qwen2.5-Coder 7B · 0 GPU layers · STRICT Vulkan control',
         'provider': 'lmstudio', 'model': 'qwen2.5-coder-7b-instruct', 'parameter_class': '7B',
         'capacity_group': '7B_RECOVERY', 'recovery_zone': 'CPU_CONTROL', 'mode_label': 'STRICT 0 GPU LAYERS · Vulkan runtime · KV→RAM · parallel 1',
         'source': 'lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF', 'quantization': 'Q4_K_M',
         'expected_download_bytes': 4680000000, 'filename': 'Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf',
         'expected_sha256': '7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7',
         'revision': '2f71e410e3ef52f56324ef193ec45271f7727db1',
         'match_hints': ['qwen2.5', 'coder', '7b', 'instruct'], 'gpu': 'off', 'context_length': 2048, 'load_strategy': 'llama_direct_strict', 'direct_n_gpu_layers': 0, 'eval_batch_size': 128, 'ubatch_size': 64, 'parallel': 1, 'flash_attention': True, 'offload_kv_cache_to_gpu': False, 'auto_download': True},
        {'target_id': 'lmstudio-qwen-coder-7b-recovery-1024',
         'label': 'Qwen2.5-Coder 7B · Recovery 50% / ctx 1024',
         'provider': 'lmstudio', 'model': 'qwen2.5-coder-7b-instruct', 'parameter_class': '7B',
         'capacity_group': '7B_RECOVERY', 'recovery_zone': 'MEMORY_RECOVERY', 'mode_label': 'STRICT RECOVERY · 14 layers · CTX 1024 · KV→RAM',
         'source': 'lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF', 'quantization': 'Q4_K_M',
         'expected_download_bytes': 4680000000, 'filename': 'Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf',
         'expected_sha256': '7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7',
         'revision': '2f71e410e3ef52f56324ef193ec45271f7727db1',
         'match_hints': ['qwen2.5', 'coder', '7b', 'instruct'], 'gpu': '0.50', 'context_length': 1024, 'load_strategy': 'llama_direct_strict', 'direct_n_gpu_layers': 14, 'eval_batch_size': 128, 'ubatch_size': 64, 'parallel': 1, 'flash_attention': True, 'offload_kv_cache_to_gpu': False, 'auto_download': True},
        {'target_id': 'lmstudio-qwen-coder-7b-memory-tuned',
         'label': 'Qwen2.5-Coder 7B · Memory tuned STRICT',
         'provider': 'lmstudio', 'model': 'qwen2.5-coder-7b-instruct', 'parameter_class': '7B',
         'capacity_group': '7B_RECOVERY', 'recovery_zone': 'MEMORY_RECOVERY', 'mode_label': 'MEMORY TUNED STRICT · 14 layers · CTX 1024 · batch 64/32 · KV→RAM',
         'source': 'lmstudio-community/Qwen2.5-Coder-7B-Instruct-GGUF', 'quantization': 'Q4_K_M',
         'expected_download_bytes': 4680000000, 'filename': 'Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf',
         'expected_sha256': '7ec3d5cfd560c5eac34e6c377c0bbc2bda389b282dca2b28bc31e621d26929a7',
         'revision': '2f71e410e3ef52f56324ef193ec45271f7727db1',
         'match_hints': ['qwen2.5', 'coder', '7b', 'instruct'], 'gpu': '0.50', 'context_length': 1024,
         'load_strategy': 'llama_direct_strict', 'direct_n_gpu_layers': 14, 'eval_batch_size': 64, 'ubatch_size': 32,
         'parallel': 1, 'flash_attention': True, 'offload_kv_cache_to_gpu': False, 'auto_download': True},
        {'target_id': 'lmstudio-qwen-coder-3b',
         'label': 'Qwen2.5-Coder 3B Instruct · control baseline',
         'provider': 'lmstudio', 'model': 'qwen2.5-coder-3b-instruct', 'parameter_class': '3B',
         'capacity_group': '3B_CONTROL', 'mode_label': 'CONTROL · GPU MAX',
         'source': 'lmstudio-community/Qwen2.5-Coder-3B-Instruct-GGUF', 'quantization': 'Q4_K_M',
         'expected_download_bytes': 1930000000, 'filename': 'Qwen2.5-Coder-3B-Instruct-Q4_K_M.gguf',
         'expected_sha256': '16fddf54a0b8212b0d36d6797fdfeb12da5ee6b2864383df4a74d861ab6ec915',
         'revision': '1f377998982c267a9364c3ff286d69e40af953fe',
         'match_hints': ['qwen2.5', 'coder', '3b', 'instruct'], 'gpu': 'max', 'auto_download': True},
        {'target_id': 'local-transformers-135m', 'label': 'SmolLM2 135M · Local Transformers',
         'provider': 'transformers', 'model': 'HuggingFaceTB/SmolLM2-135M-Instruct', 'backend': 'directml',
         'parameter_class': '135M', 'capacity_group': 'BASELINES', 'auto_download': True},
        {'target_id': 'ollama-qwen-coder-1.5b', 'label': 'Qwen2.5-Coder 1.5B · Ollama',
         'provider': 'ollama', 'model': 'qwen2.5-coder:1.5b', 'parameter_class': '1.5B',
         'capacity_group': 'BASELINES', 'auto_download': True},
        {'target_id': 'lmstudio-qwen-1.5b', 'label': 'Qwen2.5 1.5B Instruct · LM Studio',
         'provider': 'lmstudio', 'model': 'qwen2.5-1.5b-instruct', 'parameter_class': '1.5B',
         'capacity_group': 'BASELINES', 'source': 'lmstudio-community/Qwen2.5-1.5B-Instruct-GGUF',
         'quantization': 'Q4_K_M', 'expected_download_bytes': 986000000,
         'filename': 'Qwen2.5-1.5B-Instruct-Q4_K_M.gguf', 'match_hints': ['qwen2.5', '1.5b', 'instruct'],
         'gpu': 'max', 'auto_download': True},
    )

    TERMINAL_TARGET = {
        "SUPPORTED", "SUPPORTED_DEGRADED", "SUPPORTED_FULL_GPU", "SUPPORTED_PARTIAL_GPU", "SUPPORTED_AUTO_GPU", "SUPPORTED_CPU_HEAVY",
        "MODEL_DEGRADED", "HARDWARE_LIMIT", "LOAD_FAILED_RESOURCE_PRESSURE", "ENGINE_LOAD_CRASH",
        "RUNTIME_FAIL", "DOWNLOAD_FAIL", "IMPORT_FAIL", "RESOURCE_GUARD_ABORT", "RESOURCE_LEAK_SUSPECTED",
        "SKIPPED_BY_LOWER_LIMIT", "STOPPED",
    }

    def __init__(self, root: Path, repo: Any, resources: Any, runtime_control: Any):
        self.root = root
        self.repo = repo
        self.resources = resources
        self.runtime_control = runtime_control
        self._lock = threading.RLock()
        self._active_id = ""
        self._cancel: set[str] = set()
        self._paused_downloads: set[str] = set()
        # Live in-memory snapshots are authoritative while the process is running.
        # Disk persistence is evidence/handoff, not a reason to abort a model probe if
        # Windows Defender/indexing temporarily prevents an atomic replace.
        self._records: dict[str, dict[str, Any]] = {}
        self.policy = self._load_policy()

    def _load_policy(self) -> dict[str, Any]:
        defaults = {
            "schema": "capacity-policy-v1",
            "context_length": 2048,
            "max_new_tokens": 220,
            "lmstudio_gpu": "max",
            "lmstudio_ttl_seconds": 300,
            "quality_pass_at_1_threshold": 0.50,
            "degraded_mean_latency_ms": 120000,
            "download_reserve_gb": 5.0,
            "weights": {"quality": 0.55, "speed": 0.25, "resource": 0.20},
        }
        path = self.root / "data" / "capacity_policy.json"
        try:
            if path.exists():
                payload = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(payload, dict):
                    defaults.update(payload)
        except Exception as exc:
            self.repo.write_error("capacity_policy_load_failed", exc, path=str(path))
        return defaults

    def is_active(self) -> bool:
        with self._lock:
            return bool(self._active_id)

    def _load(self, run_id: str) -> dict[str, Any] | None:
        path = self.repo.capacity_dir(run_id) / "capacity.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def get(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            live = self._records.get(run_id)
            if live is not None:
                row = copy.deepcopy(live)
            else:
                row = None
        if row is None:
            row = self._load(run_id)
        if not row:
            raise KeyError(run_id)
        row["download_paused"] = run_id in self._paused_downloads
        return row

    def latest(self) -> dict[str, Any] | None:
        with self._lock:
            if self._active_id and self._active_id in self._records:
                row = copy.deepcopy(self._records[self._active_id])
                row["download_paused"] = self._active_id in self._paused_downloads
                return row
            live_rows = list(self._records.values())
        if live_rows:
            row = copy.deepcopy(max(live_rows, key=lambda r: str(r.get("started_at") or "")))
            row["download_paused"] = row.get("capacity_run_id") in self._paused_downloads
            return row
        paths = sorted(self.repo.capacity_labs_dir.glob("capacity-*/capacity.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not paths:
            return None
        try:
            row = json.loads(paths[0].read_text(encoding="utf-8"))
            if row.get("capacity_run_id") in self._paused_downloads:
                row["download_paused"] = True
            return row
        except Exception:
            return None

    def start(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = dict(payload or {})
        with self._lock:
            if self._active_id:
                active = self._records.get(self._active_id) or self._load(self._active_id)
                if active and active.get("status") in {"preparing", "running", "finalizing", "stopping"}:
                    raise ValueError("capacity_lab_already_running:" + self._active_id)
                self._active_id = ""
            run_id = "capacity-" + uuid.uuid4().hex[:12]
            self._active_id = run_id

        max_tokens = max(64, min(int(payload.get("max_new_tokens") or self.policy.get("max_new_tokens", 220)), 768))
        context = max(512, min(int(payload.get("context_length") or self.policy.get("context_length", 2048)), 32768))
        plan = str(payload.get("plan") or "7b_control").strip().lower()
        legacy = list(self.DEFAULT_TARGETS)
        seven = [t for t in legacy if t.get("capacity_group") == "7B_RECOVERY"]
        three = [t for t in legacy if t.get("capacity_group") == "3B_CONTROL"]
        baselines = [t for t in legacy if t.get("capacity_group") == "BASELINES"]
        fourteen = list(self.FOURTEEN_B_TARGETS)
        if plan in {"14b", "14b_three_quant", "14b-three-quant"}:
            source_targets = fourteen + three
            plan = "14b_three_quant"
        elif plan in {"full", "full_capacity", "7b_14b_full"}:
            source_targets = seven + fourteen + three + baselines
            plan = "full_capacity"
        else:
            source_targets = legacy
            plan = "7b_control"

        targets = []
        for ordinal, source in enumerate(source_targets, start=1):
            target = dict(source)
            target.update({
                "ordinal": ordinal,
                "status": "PENDING",
                "phase": "WAITING",
                "started_at": None,
                "completed_at": None,
                "duration_ms": 0,
                "api_model": None,
                "model_key": None,
                "download": None,
                "estimate": None,
                "load": None,
                "preflight": None,
                "benchmark": None,
                "quality": None,
                "resources": None,
                "cleanup": None,
                "timing": {"download_ms": 0, "estimate_ms": 0, "load_ms": 0, "benchmark_ms": 0, "cleanup_ms": 0},
                "error": None,
                "requested_load_config": {
                    "gpu": target.get("gpu"),
                    "context_length": target.get("context_length") or context,
                    "mode_label": target.get("mode_label"),
                    "load_strategy": target.get("load_strategy") or "cli",
                    "eval_batch_size": target.get("eval_batch_size"),
                    "flash_attention": target.get("flash_attention"),
                    "offload_kv_cache_to_gpu": target.get("offload_kv_cache_to_gpu"),
                },
                "actual_load_config": None,
            })
            targets.append(target)

        record = {
            "capacity_run_id": run_id,
            "version": "1.2.25",
            "plan": plan,
            "status": "preparing",
            "started_at": utc_now(),
            "completed_at": None,
            "progress": 0.0,
            "completed_targets": 0,
            "total_targets": len(targets),
            "current_target": "",
            "context_length": context,
            "max_new_tokens": max_tokens,
            "gpu_policy": ("14B THREE-QUANT: Q2_K → Q3_K_M → Q4_K_M; each quant runs STRICT 0/1/2/5/12/24/36 GPU layers + ctx512 recovery; each GGUF is downloaded/verified once and reused." if plan == "14b_three_quant" else "FULL: proven 7B ladder → 14B Q2/Q3/Q4 three-quant matrix → 3B control → references." if plan == "full_capacity" else "7B Recovery Matrix climbs low→high offload, then 3B control and references."),
            "auto_download": True,
            "download_paused": False,
            "suite": "CORE QUALITY (4 frozen tasks)",
            "task_keys": list(SUITES["core"]),
            "targets": targets,
            "machine": None,
            "summary": {},
            "timing": {"first_download_dispatch_ms": None, "machine_profile_ms": 0},
            "claim_boundary": "Operational machine-capacity/model-efficiency evidence. This does not prove causal developer productivity and does not by itself close Level 6.",
        }
        self._persist(record, event="capacity.preparing", target_count=len(targets), context_length=context, max_new_tokens=max_tokens)
        threading.Thread(target=self._run, args=(run_id,), daemon=True, name=run_id).start()
        return self.get(run_id)

    def pause_download(self, run_id: str) -> dict[str, Any]:
        row = self.get(run_id)
        target = next((t for t in row.get("targets", []) if t.get("target_id") == row.get("current_target")), None)
        if not target or target.get("phase") != "DOWNLOAD":
            raise ValueError("capacity_download_not_active")
        job_id = str(((target.get("runtime_job") or {}).get("job_id") or ""))
        if not job_id:
            raise ValueError("capacity_download_job_not_ready")
        self.runtime_control.pause_job(job_id)
        with self._lock:
            self._paused_downloads.add(run_id)
        try:
            self.repo.append_capacity_event(run_id, "capacity.download_paused", target_id=target.get("target_id"), runtime_job_id=job_id)
        except (PermissionError, OSError):
            # A transient telemetry lock must not break the pause control itself.
            pass
        return self.get(run_id)

    def resume_download(self, run_id: str) -> dict[str, Any]:
        row = self.get(run_id)
        target = next((t for t in row.get("targets", []) if t.get("target_id") == row.get("current_target")), None)
        job_id = str(((target or {}).get("runtime_job") or {}).get("job_id") or "")
        if job_id:
            self.runtime_control.resume_job(job_id)
        with self._lock:
            self._paused_downloads.discard(run_id)
        try:
            self.repo.append_capacity_event(run_id, "capacity.download_resumed", target_id=(target or {}).get("target_id"), runtime_job_id=job_id)
        except (PermissionError, OSError):
            pass
        return self.get(run_id)

    def stop(self, run_id: str) -> dict[str, Any]:
        row0 = self.get(run_id)
        target0 = next((t for t in row0.get("targets", []) if t.get("target_id") == row0.get("current_target")), None)
        job_id0 = str(((target0 or {}).get("runtime_job") or {}).get("job_id") or "")
        if job_id0 and run_id in self._paused_downloads:
            try: self.runtime_control.resume_job(job_id0)
            except Exception: pass
        if job_id0 and (target0 or {}).get("phase") == "DOWNLOAD":
            try: self.runtime_control.cancel_job(job_id0)
            except Exception: pass
        with self._lock:
            self._paused_downloads.discard(run_id)
            self._cancel.add(run_id)
        row = self.get(run_id)
        if row.get("status") in {"preparing", "running"}:
            row["status"] = "stopping"
            self._persist(row, event="capacity.stop_requested")
        return self.get(run_id)

    def _persist(self, record: dict[str, Any], target: dict[str, Any] | None = None, event: str | None = None, **payload: Any) -> None:
        run_id = str(record["capacity_run_id"])
        with self._lock:
            self._records[run_id] = copy.deepcopy(record)
        persistence_errors: list[str] = []
        try:
            self.repo.write_capacity(run_id, record)
        except (PermissionError, OSError) as exc:
            persistence_errors.append(f"capacity.json:{type(exc).__name__}:{exc}")
        if target is not None:
            try:
                self.repo.write_capacity_target(run_id, int(target["ordinal"]), target)
            except (PermissionError, OSError) as exc:
                persistence_errors.append(f"target.json:{type(exc).__name__}:{exc}")
        if event:
            try:
                self.repo.append_capacity_event(run_id, event, **payload)
            except (PermissionError, OSError) as exc:
                persistence_errors.append(f"events.jsonl:{type(exc).__name__}:{exc}")
        if persistence_errors:
            # A telemetry-file lock must never change the scientific outcome of a model
            # probe. Keep the UI alive from the in-memory snapshot and surface the
            # persistence warning separately for forensics.
            warning = {"at": utc_now(), "errors": persistence_errors}
            record.setdefault("persistence_warnings", []).append(warning)
            record["persistence_warnings"] = record["persistence_warnings"][-20:]
            with self._lock:
                self._records[run_id] = copy.deepcopy(record)
            try:
                self.repo.write_log("capacity_persistence_deferred", capacity_run_id=run_id, errors=persistence_errors)
            except Exception:
                pass

    def _phase(self, record: dict[str, Any], target: dict[str, Any], phase: str, message: str) -> None:
        target["phase"] = phase
        target["message"] = message
        record["current_target"] = target["target_id"]
        self._persist(record, target, "capacity.phase", target_id=target["target_id"], phase=phase, message=message)
        if self.resources:
            try:
                self.resources.stage(target["resource_scope_id"], phase.lower(), provider=target["provider"], model=target["model"], message=message)
            except Exception:
                pass

    def _wait_job(self, record: dict[str, Any], target: dict[str, Any], job: dict[str, Any], label: str, timeout_s: float | None = 7200) -> dict[str, Any]:
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        job_id = str(job["job_id"])
        while deadline is None or time.monotonic() < deadline:
            row = self.runtime_control.get_job(job_id)
            target["runtime_job"] = {"job_id": job_id, "action": row.get("action"), "status": row.get("status"), "progress": row.get("progress"), "message": row.get("message"), "diagnostics": row.get("diagnostics") or {}}
            if row.get("diagnostics"):
                target.setdefault("runtime_diagnostics", {}).update(row.get("diagnostics") or {})
            runtime_message = str(row.get("message") or row.get("status") or "")
            # Surface import/registration as its own visible phase instead of leaving a
            # verified local GGUF looking like it is still downloading.
            upper_message = runtime_message.upper()
            if target.get("provider") == "lmstudio" and ("IMPORT" in upper_message or "CATALOG LINK" in upper_message or "ИНДЕКС" in upper_message):
                target["phase"] = "IMPORT"
            target["message"] = f"{label}: {runtime_message}"
            self._persist(record, target)
            if row.get("status") == "completed":
                return row
            if row.get("status") in {"failed", "interrupted", "cancelled"}:
                if record["capacity_run_id"] in self._cancel or row.get("status") == "cancelled":
                    raise RuntimeError("capacity_stop_requested")
                raise RuntimeError(f"{label}:{row.get('error') or row.get('message')}")
            if record["capacity_run_id"] in self._cancel:
                try:
                    self.runtime_control.cancel_job(job_id)
                except Exception:
                    pass
                raise RuntimeError("capacity_stop_requested")
            time.sleep(0.7)
        raise TimeoutError(label + ":timeout")

    @staticmethod
    def _memory_failure(text: str) -> bool:
        low = (text or "").lower()
        return bool(re.search(r"out of memory|not enough memory|insufficient memory|failed to allocate|allocation failed|cannot allocate|vram.*(fail|insufficient)|memory.*guard|vulkan_device_oom|vulkan_host_oom|erroroutofdevicememory", low))

    @staticmethod
    def _engine_failure_details(text: str) -> dict[str, Any]:
        text = str(text or "")
        exit_match = re.search(r"exitCode=([-+]?\d+)", text, flags=re.IGNORECASE)
        if not exit_match:
            exit_match = re.search(r"direct_llama_exited_before_healthy\s+rc=([-+]?\d+)", text, flags=re.IGNORECASE)
        runtime_match = re.search(r"llama-server\s+for\s+([^\s]+)", text, flags=re.IGNORECASE)
        progress_match = re.search(r"load_progress_max=(\d{1,3})%", text, flags=re.IGNORECASE)
        pid_match = re.search(r"command_pid=(\d+)", text, flags=re.IGNORECASE)
        if not pid_match:
            pid_match = re.search(r"direct_llama_exited_before_healthy[^\n]*?pid=(\d+)", text, flags=re.IGNORECASE)
        class_match = re.search(r"direct_llama_exited_before_healthy\s+class=([A-Z0-9_]+)", text, flags=re.IGNORECASE)
        before_healthy = (("llama-server" in text.lower() and "healthy" in text.lower()) or "direct_llama_exited_before_healthy" in text.lower())
        exit_code = int(exit_match.group(1)) if exit_match else None
        exit_hex = None
        if exit_code is not None:
            exit_hex = f"0x{(exit_code & 0xFFFFFFFF):08X}"
        return {
            "engine_exit_code": exit_code,
            "engine_exit_hex": exit_hex,
            "engine_instance": runtime_match.group(1) if runtime_match else None,
            "failure_class": (class_match.group(1).upper() if class_match else (
                "ENGINE_FAST_FAIL_0xC0000409" if exit_hex == "0xC0000409" else ("ENGINE_EXIT_1" if exit_code == 1 else None)
            )),
            "engine_exit_before_healthy": before_healthy,
            "load_progress_percent": int(progress_match.group(1)) if progress_match else None,
            "lms_command_pid": int(pid_match.group(1)) if pid_match else None,
        }

    @staticmethod
    def _direct_http_json(url: str, timeout: float = 2.0) -> dict[str, Any]:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                raw = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                body = ""
            raise RuntimeError(f"direct_http_{int(exc.code)}:{url}:{body[:600]}") from exc
        if not raw.strip():
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"direct_non_json_response:{url}:{raw[:600]}") from exc

    def _direct_provider_preflight(self, target: dict[str, Any], requested_model: str) -> dict[str, Any]:
        """Validate the exact dynamic llama.cpp endpoint used by a STRICT probe.

        v1.2.24 correctly moved STRICT Capacity probes away from LM Studio's managed
        :1234 server, but still ran the old LM Studio catalog preflight afterward.
        A healthy direct server was therefore mislabeled lmstudio_model_not_visible.
        This receipt follows the actual endpoint and resolves the model id returned by
        that server for the subsequent OpenAI-compatible benchmark.
        """
        base_url = str(target.get("benchmark_base_url") or "").rstrip("/")
        health_url = str((target.get("load") or {}).get("health_url") or "")
        if not health_url and base_url.endswith("/v1"):
            health_url = base_url[:-3] + "/health"
        reasons: list[str] = []
        health: dict[str, Any] = {}
        models: dict[str, Any] = {}
        if not base_url:
            reasons.append("direct_base_url_missing")
        if not health_url:
            reasons.append("direct_health_url_missing")
        if not reasons:
            try:
                health = self._direct_http_json(health_url, timeout=2.0)
                if str(health.get("status") or "").lower() != "ok":
                    reasons.append("direct_health_not_ok")
            except Exception as exc:
                reasons.append("direct_health_unreachable:" + f"{type(exc).__name__}:{exc}")
            try:
                models = self._direct_http_json(base_url + "/models", timeout=2.0)
            except Exception as exc:
                reasons.append("direct_models_unreachable:" + f"{type(exc).__name__}:{exc}")
        visible = [str(row.get("id") or "") for row in (models.get("data") or []) if isinstance(row, dict) and row.get("id")]
        benchmark_model = requested_model
        if visible:
            benchmark_model = requested_model if requested_model in visible else visible[0]
        elif not reasons:
            reasons.append("direct_model_list_empty")
        receipt = {
            "checked_at": utc_now(), "provider": "lmstudio-direct-strict",
            "requested_model": requested_model, "benchmark_model": benchmark_model,
            "base_url": base_url, "health_url": health_url, "visible_models": visible,
            "health": health, "ok": not reasons, "reasons": reasons,
        }
        self.repo.write_resource_event(event="direct_provider_preflight", **receipt)
        return receipt

    @staticmethod
    def _compact_failure_message(text: str, target: dict[str, Any] | None = None) -> str:
        low = str(text or "").lower()
        attempt = (target or {}).get("load_attempt") or {}
        failure_class = str(attempt.get("failure_class") or "")
        if not failure_class:
            m = re.search(r"class=([A-Z0-9_]+)", str(text or ""), flags=re.IGNORECASE)
            failure_class = m.group(1).upper() if m else ""
        if failure_class == "VULKAN_DEVICE_OOM" or "erroroutofdevicememory" in low or "unable to allocate vulkan" in low:
            layers = ((target or {}).get("requested_load_config") or {}).get("n_gpu_layers")
            suffix = f" Requested GPU layers: {layers}." if layers is not None else ""
            return "VULKAN_DEVICE_OOM: Vulkan could not allocate another model buffer; this profile exceeds the available device/shared-memory envelope." + suffix
        if failure_class == "VULKAN_HOST_OOM":
            return "VULKAN_HOST_OOM: Vulkan could not allocate required host/pinned memory for this profile."
        if "direct_provider_preflight" in low:
            return "DIRECT_ENDPOINT_PREFLIGHT_FAILED: the STRICT llama.cpp endpoint was not reachable/usable after load; see diagnostics receipt."
        if "lmstudio_model_not_visible" in low:
            return "LMSTUDIO_MODEL_NOT_VISIBLE: managed LM Studio did not expose the requested model. This check must not be used for a direct STRICT endpoint."
        if failure_class:
            return f"{failure_class}: llama.cpp exited before the profile became usable."
        if len(str(text or "")) > 500:
            return str(text or "")[:500] + "…"
        return str(text or "")

    def _annotate_estimate_comparability(self, record: dict[str, Any], target: dict[str, Any]) -> None:
        """Do not present a LOW-confidence invariant estimate as ratio-sensitive truth.

        On the target Iris Xe runtime, LM Studio reported the requested offload ratio
        correctly (75/50/25%) while returning the same 4.36 GiB GPU estimate with
        Confidence: LOW.  Preserve the raw estimator evidence, but mark such rows as
        non-comparative instead of pretending the number changed with the ratio.
        """
        estimate = target.get("estimate") or {}
        current_bytes = estimate.get("estimated_gpu_bytes")
        if not current_bytes:
            return
        gpu = str((target.get("requested_load_config") or {}).get("gpu") or target.get("gpu") or "")
        context = int((target.get("requested_load_config") or {}).get("context_length") or target.get("context_length") or 0)
        confidence = str(estimate.get("confidence") or "UNKNOWN").upper()
        estimate.setdefault("comparability", "UNKNOWN")
        if confidence != "LOW":
            estimate["comparability"] = "ESTIMATOR_REPORTED"
            return
        for other in record.get("targets") or []:
            if other is target or other.get("model") != target.get("model"):
                continue
            other_est = other.get("estimate") or {}
            other_req = other.get("requested_load_config") or {}
            other_gpu = str(other_req.get("gpu") or other.get("gpu") or "")
            other_ctx = int(other_req.get("context_length") or other.get("context_length") or 0)
            if not other_est.get("estimated_gpu_bytes") or other_gpu == gpu or other_ctx != context:
                continue
            if int(other_est.get("estimated_gpu_bytes") or 0) == int(current_bytes) and str(other_est.get("confidence") or "").upper() == "LOW":
                warning = "LOW-confidence LM Studio estimate is invariant across different requested GPU ratios on this runtime; use measured GPU/RAM peaks and actual load config for comparison."
                estimate["comparability"] = "LOW_NOT_RATIO_SENSITIVE"
                estimate["comparison_warning"] = warning
                other_est["comparability"] = "LOW_NOT_RATIO_SENSITIVE"
                other_est["comparison_warning"] = warning

    def _disk_guard(self, target: dict[str, Any], snapshot: dict[str, Any]) -> None:
        expected = int(target.get("expected_download_bytes") or 0)
        if expected <= 0:
            return
        reserve = float(target.get("download_reserve_gb", self.policy.get("download_reserve_gb", 5.0))) * 1024**3
        home_drive = (Path(os.environ.get("USERPROFILE") or str(Path.home())).drive or "").upper()
        volumes = (((snapshot.get("system") or {}).get("disk") or {}).get("volumes") or [])
        if home_drive:
            row = next((v for v in volumes if str(v.get("drive") or "").upper() == home_drive), None)
            if row and float(row.get("free_bytes") or 0) < expected + reserve:
                raise HardwareLimit(f"download_disk_guard:{home_drive}:need={expected + reserve:.0f}:free={float(row.get('free_bytes') or 0):.0f}")

    def _disk_guard_fast(self, target: dict[str, Any]) -> None:
        """Cheap pre-download guard: no WMI/GPU/thermal probing.

        Large-file acquisition does not need provider isolation. We only need to know
        that the download volume has enough free space before the first byte starts.
        Full Resource Supervisor telemetry is intentionally deferred until GPU load.
        """
        expected = int(target.get("expected_download_bytes") or 0)
        if expected <= 0:
            return
        reserve = float(target.get("download_reserve_gb", self.policy.get("download_reserve_gb", 5.0))) * 1024**3
        home = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("USERPROFILE") or str(Path.home()))
        try:
            free = float(shutil.disk_usage(home).free)
        except Exception:
            return
        if free < expected + reserve:
            raise HardwareLimit(f"download_disk_guard_fast:need={expected + reserve:.0f}:free={free:.0f}")

    def _prepare_transformers(self, record: dict[str, Any], target: dict[str, Any]) -> str:
        self._phase(record, target, "DISCOVER", "Проверяю Local Transformers Hot Server и cache модели…")
        state = provider_status(target["model"]).get("transformers") or {}
        if not state.get("server_ready"):
            raise RuntimeError("transformers_hot_server_not_ready")
        if not state.get("runtime_ready"):
            job = self.runtime_control.start("transformers_verify", {})
            self._wait_job(record, target, job, "Local Transformers verify", 300)
        if not state.get("default_model_cached"):
            self._phase(record, target, "DOWNLOAD", "SmolLM2 отсутствует в cache — Hot Server скачивает автоматически…")
            t = time.perf_counter()
            job = self.runtime_control.start("transformers_download_model", {"model": target["model"]})
            target["download"] = self._wait_job(record, target, job, "SmolLM2 download", 7200).get("result")
            target["timing"]["download_ms"] = round((time.perf_counter() - t) * 1000, 2)
        return target["model"]

    def _prepare_ollama(self, record: dict[str, Any], target: dict[str, Any]) -> str:
        self._phase(record, target, "DISCOVER", "Проверяю Ollama и выбранную coder-модель…")
        state = provider_status().get("ollama") or {}
        if not state.get("available"):
            job = self.runtime_control.start("ollama_start", {})
            self._wait_job(record, target, job, "Ollama start", 180)
            state = provider_status().get("ollama") or {}
        if target["model"] not in (state.get("models") or []):
            self._phase(record, target, "DOWNLOAD", f"{target['model']} отсутствует — Ollama pull автоматически…")
            t = time.perf_counter()
            job = self.runtime_control.start("ollama_pull", {"model": target["model"]})
            target["download"] = self._wait_job(record, target, job, "Ollama pull", 7200).get("result")
            target["timing"]["download_ms"] = round((time.perf_counter() - t) * 1000, 2)
        return target["model"]

    def _acquire_lmstudio_model(self, record: dict[str, Any], target: dict[str, Any]) -> str:
        # FAST START: acquisition is network/disk work. Do it before expensive Windows
        # WMI/GPU snapshots and provider isolation so RUN -> first download byte is
        # measured in seconds rather than minutes.  If the authoritative local GGUF is
        # already complete, do not demand another full-model disk reserve for every 7B mode.
        filename = str(target.get("filename") or "")
        expected = int(target.get("expected_download_bytes") or 0)
        cache = Path(os.environ.get("LOCALAPPDATA") or str(Path.home())) / "AIToolEffectivenessResearchLab" / "downloads" / filename if filename else None
        cached_complete = bool(cache and cache.is_file() and (not expected or cache.stat().st_size >= int(expected * 0.90)))
        if not cached_complete:
            self._disk_guard_fast(target)
        self._phase(record, target, "DOWNLOAD", f"FAST START · {target['parameter_class']} {target.get('quantization','Q4_K_M')} · начинаю скачивание/проверку локального catalog…")
        t = time.perf_counter()
        try:
            job = self.runtime_control.start("lmstudio_download_model", {
                "source": target["source"],
                "quantization": target.get("quantization", "Q4_K_M"),
                "filename": target.get("filename"),
                "expected_download_bytes": target.get("expected_download_bytes", 0),
                "expected_sha256": target.get("expected_sha256", ""),
                "revision": target.get("revision", "main"),
                "match_hints": target.get("match_hints", []),
                "timeout_s": 7200,
                "stall_timeout_s": 45,
                "native_phase_timeout_s": 90,
                "cli_timeout_s": 240,
                "prefer_direct": target.get("parameter_class") in {"3B", "7B", "14B"},
            })
            if record.get("timing", {}).get("first_download_dispatch_ms") is None:
                record.setdefault("timing", {})["first_download_dispatch_ms"] = round((time.perf_counter() - float(record.get("_perf_started") or time.perf_counter())) * 1000, 2)
            download_job = self._wait_job(record, target, job, f"LM Studio {target['parameter_class']} download", None)
            target["download"] = download_job.get("result")
        except Exception as exc:
            text = f"{type(exc).__name__}: {exc}"
            if any(marker in text.lower() for marker in ("import", "registration", "catalog_link", "not_discovered")):
                raise ModelImportError(f"LM Studio {target['parameter_class']} verified model import/registration failed: {exc}") from exc
            raise ModelDownloadError(f"LM Studio {target['parameter_class']} model acquisition failed: {exc}") from exc
        finally:
            target["timing"]["download_ms"] = round((time.perf_counter() - t) * 1000, 2)
        model_key = str((target["download"] or {}).get("model_key") or "")
        if not model_key:
            raise RuntimeError("lmstudio_model_key_unresolved")
        target["model_key"] = model_key
        return model_key

    def _activate_lmstudio_model(self, record: dict[str, Any], target: dict[str, Any], model_key: str) -> str:
        strategy = str(target.get("load_strategy") or "cli")
        strict = strategy == "llama_direct_strict"
        if not strict:
            self._phase(record, target, "SERVER", "LM Studio Local Server: READY check/start…")
            state = provider_status().get("lmstudio") or {}
            if not state.get("available"):
                job = self.runtime_control.start("lmstudio_start", {"port": 1234})
                self._wait_job(record, target, job, "LM Studio start", 240)
        else:
            self._phase(record, target, "SERVER", "STRICT llama.cpp: LM Studio model catalog + bundled Vulkan runtime; managed server will be paused for this probe…")

        gpu = str(target.get("gpu") or self.policy.get("lmstudio_gpu") or "max").strip().lower()
        context = max(512, min(int(target.get("context_length") or record["context_length"]), 32768))
        requested = {
            "gpu": gpu, "context_length": context, "mode_label": target.get("mode_label"),
            "load_strategy": strategy,
            "n_gpu_layers": target.get("direct_n_gpu_layers"),
            "eval_batch_size": target.get("eval_batch_size"),
            "ubatch_size": target.get("ubatch_size"),
            "parallel": target.get("parallel"),
            "flash_attention": target.get("flash_attention"),
            "offload_kv_cache_to_gpu": target.get("offload_kv_cache_to_gpu"),
            "mlock": False if strict else None,
            "gpu_semantics": "LAYER_OFFLOAD_NOT_GPU_UTILIZATION_CAP" if strict else "LM_STUDIO_MANAGED",
        }
        target["requested_load_config"] = requested
        auto_label = "AUTO (no --gpu)" if gpu == "auto" else gpu

        if strict:
            self._phase(record, target, "ESTIMATE", "STRICT profile · CLI estimate skipped: fixed layer/KV/batch/parallel config is authoritative…")
            target["estimate_attempt"] = {"status": "SKIPPED", "reason": "strict_direct_config_authoritative", "started_at": utc_now(), "completed_at": utc_now()}
            target["estimate"] = {
                "status": "SKIPPED", "confidence": "N/A", "comparability": "STRICT_DIRECT_CONFIG",
                "reason": "LM Studio CLI estimate does not encode the strict KV→RAM / batch / parallel / no-mlock profile.",
                "requested_n_gpu_layers": target.get("direct_n_gpu_layers"),
            }
            target["timing"]["estimate_ms"] = 0.0
        else:
            self._phase(record, target, "ESTIMATE", f"Memory estimate · GPU={auto_label} · context={context}…")
            t = time.perf_counter()
            target["estimate_attempt"] = {"status": "STARTING", "started_at": utc_now(), "gpu_requested": gpu, "context_length": context}
            try:
                job = self.runtime_control.start("lmstudio_estimate_model", {"model_key": model_key, "gpu": gpu, "context_length": context})
                target["estimate_attempt"]["runtime_job_id"] = str(job.get("job_id") or "")
                estimate_job = self._wait_job(record, target, job, "LM Studio memory estimate", 300)
                target["estimate"] = estimate_job.get("result")
                target["estimate_attempt"].update({"status": "COMPLETED", "completed_at": utc_now()})
            except Exception as exc:
                target["estimate_attempt"].update({"status": "FAILED", "completed_at": utc_now(), "error": f"{type(exc).__name__}: {exc}"})
                raise
            finally:
                target["timing"]["estimate_ms"] = round((time.perf_counter() - t) * 1000, 2)
            if (target["estimate"] or {}).get("loadable_hint") is False:
                target["estimate"]["guardrail_note"] = "estimator_rejected_but_recovery_probe_allowed"
            self._annotate_estimate_comparability(record, target)
            if strategy == "rest_advanced":
                target["estimate"]["advanced_config_note"] = "CLI estimate does not explicitly encode eval_batch/KV-RAM overrides; actual REST load_config is authoritative for this mode."

        identifier = "capacity-" + target["target_id"]
        mode = target.get("mode_label") or f"GPU {gpu}"
        if strict:
            self._phase(record, target, "LOAD", f"{mode} · STRICT: layers={target.get('direct_n_gpu_layers')} · KV→RAM · batch={target.get('eval_batch_size')}/{target.get('ubatch_size')} · parallel=1 · NO mlock…")
        else:
            self._phase(record, target, "LOAD", f"{mode} · GPU={auto_label} · ctx={context} · TTL {self.policy.get('lmstudio_ttl_seconds',300)}s…")
        t = time.perf_counter()
        load_job = None
        target["load_attempt"] = {
            "status": "STARTING", "started_at": utc_now(), "gpu_requested": gpu,
            "context_length": context, "load_strategy": strategy,
            "healthy": False, "load_command_started": False,
        }
        try:
            if strict:
                job = self.runtime_control.start("lmstudio_direct_load_model", {
                    "model_key": model_key, "gpu": gpu, "context_length": context,
                    "identifier": identifier, "timeout_s": 900, "port": 0,
                    "isolate_lmstudio": False, "stale_alias_prefix": "capacity-",
                    "n_gpu_layers": int(target.get("direct_n_gpu_layers") or 0),
                    "eval_batch_size": int(target.get("eval_batch_size") or 128),
                    "ubatch_size": int(target.get("ubatch_size") or 64),
                    "parallel": int(target.get("parallel") or 1),
                    "flash_attention": bool(target.get("flash_attention", True)),
                    "offload_kv_cache_to_gpu": bool(target.get("offload_kv_cache_to_gpu", False)),
                })
            else:
                job = self.runtime_control.start("lmstudio_load_model", {
                    "model_key": model_key, "gpu": gpu, "context_length": context,
                    "ttl": int(self.policy.get("lmstudio_ttl_seconds", 300)),
                    "identifier": identifier, "timeout_s": 1200,
                    "load_strategy": strategy,
                    "eval_batch_size": target.get("eval_batch_size"),
                    "flash_attention": target.get("flash_attention"),
                    "offload_kv_cache_to_gpu": target.get("offload_kv_cache_to_gpu"),
                })
            target["load_attempt"].update({"load_command_started": True, "runtime_job_id": str(job.get("job_id") or ""), "status": "INITIALIZING"})
            load_job = self._wait_job(record, target, job, f"LM Studio {mode} load", 1000 if strict else 1300)
            target["load_attempt"].update({"status": "HEALTHY", "healthy": True, "completed_at": utc_now()})
        except Exception as exc:
            details = self._engine_failure_details(str(exc))
            runtime_diag = target.get("runtime_diagnostics") or {}
            if details.get("load_progress_percent") is None and runtime_diag.get("load_progress_percent") is not None:
                details["load_progress_percent"] = runtime_diag.get("load_progress_percent")
            if details.get("lms_command_pid") is None and runtime_diag.get("command_pid") is not None:
                details["lms_command_pid"] = runtime_diag.get("command_pid")
            raw_error = f"{type(exc).__name__}: {exc}"
            target["load_attempt"].update({
                "status": "ENGINE_EXIT_BEFORE_HEALTHY" if details["engine_exit_before_healthy"] else "FAILED",
                "healthy": False, "completed_at": utc_now(), "error": self._compact_failure_message(raw_error, target),
                "raw_error": raw_error, **details,
            })
            if self._memory_failure(str(exc)):
                prefix = "direct_llama_memory_limit:" if strict else "lmstudio_load_memory_limit:"
                raise HardwareLimit(prefix + self._compact_failure_message(raw_error, target)) from exc
            raise
        finally:
            elapsed = round((time.perf_counter() - t) * 1000, 2)
            target["timing"]["load_ms"] = elapsed
            target.setdefault("load_attempt", {})["elapsed_ms"] = elapsed
        target["load"] = (load_job or {}).get("result")
        target["api_model"] = str((target["load"] or {}).get("identifier") or identifier)
        target["benchmark_base_url"] = (target["load"] or {}).get("base_url") if strict else None
        target["direct_process_pid"] = (target["load"] or {}).get("process_pid") if strict else None
        target["direct_port"] = (target["load"] or {}).get("port") if strict else None
        target["actual_load_config"] = (target["load"] or {}).get("actual_load_config") or {
            "gpu_requested": (target["load"] or {}).get("gpu_requested"),
            "context_length": (target["load"] or {}).get("context_length"),
            "loaded_models": (target["load"] or {}).get("loaded_models"),
        }
        return target["api_model"]

    def _prepare_lmstudio(self, record: dict[str, Any], target: dict[str, Any], snapshot: dict[str, Any]) -> str:
        self._disk_guard(target, snapshot)
        model_key = target.get("model_key") or self._acquire_lmstudio_model(record, target)
        return self._activate_lmstudio_model(record, target, str(model_key))

    @staticmethod
    def _benchmark_summary(result: dict[str, Any]) -> dict[str, Any]:
        group = (result.get("groups") or {}).get("engineering") or next(iter((result.get("groups") or {}).values()), {})
        failures = group.get("failure_counts") or {}
        return {
            "pass_at_1": float(group.get("success_rate") or 0),
            "unit_test_pass_rate": float(group.get("test_pass_rate") or 0),
            "contract_pass_rate": float(group.get("contract_pass_rate") or 0),
            "mean_latency_ms": float(group.get("mean_latency_ms") or 0),
            "harness_errors": int(failures.get("HARNESS_ERROR") or 0),
            "failure_counts": failures,
            "benchmark_id": result.get("benchmark_id"),
            "correlation_id": result.get("correlation_id"),
            "timing": result.get("timing") or {},
        }

    def _classify_supported(self, target: dict[str, Any], resource_summary: dict[str, Any]) -> tuple[str, str]:
        quality = target.get("quality") or {}
        if int(quality.get("harness_errors") or 0):
            return "RUNTIME_FAIL", "INFRA_ERROR"
        quality_status = "QUALITY_OK" if float(quality.get("pass_at_1") or 0) >= float(self.policy.get("quality_pass_at_1_threshold", 0.5)) else "MODEL_DEGRADED"
        peaks = resource_summary.get("peaks") or {}
        ram_peak = float(peaks.get("ram_used_percent") or 0)
        warning = float(self.resources.policy.get("ram_warning_percent", 88.0))
        slow = float(quality.get("mean_latency_ms") or 0) >= float(self.policy.get("degraded_mean_latency_ms", 120000))
        if target.get("provider") == "lmstudio":
            gpu = str(target.get("gpu") or "max").lower()
            if gpu == "max": capacity = "SUPPORTED_FULL_GPU"
            elif gpu == "auto": capacity = "SUPPORTED_AUTO_GPU"
            elif gpu in {"off", "0", "0.0", "0.00"}: capacity = "SUPPORTED_CPU_HEAVY"
            else: capacity = "SUPPORTED_PARTIAL_GPU"
            if ram_peak >= warning or slow:
                capacity = "SUPPORTED_DEGRADED"
        else:
            capacity = "SUPPORTED_DEGRADED" if (ram_peak >= warning or slow) else "SUPPORTED"
        return capacity, quality_status

    def _machine_profile(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        sysrow = snapshot.get("system") or {}
        memory = sysrow.get("memory") or {}
        gpu = sysrow.get("gpu") or {}
        return {
            "captured_at": snapshot.get("captured_at"),
            "platform": snapshot.get("platform"),
            "ram_total_mb": memory.get("total_mb"),
            "ram_available_mb": memory.get("available_mb"),
            "gpu_controllers": gpu.get("controllers") or [],
            "gpu_available": gpu.get("available"),
            "resource_snapshot_id": snapshot.get("sample_id"),
        }

    def _selection_summary(self, targets: list[dict[str, Any]]) -> dict[str, Any]:
        supported_states = {"SUPPORTED", "SUPPORTED_DEGRADED", "SUPPORTED_FULL_GPU", "SUPPORTED_PARTIAL_GPU", "SUPPORTED_AUTO_GPU", "SUPPORTED_CPU_HEAVY"}
        candidates = [t for t in targets if t.get("status") in supported_states and (t.get("quality") or {}).get("mean_latency_ms") is not None]
        # A measured hardware/runtime failure is still a measured profile. Only
        # interrupted/infra-invalid/non-run rows make the ladder incomplete.
        unmeasured_states = {"PENDING", "RUNNING", "STOPPED", "DOWNLOAD_FAIL", "IMPORT_FAIL", "INVALID_RUN", "RUNTIME_FAIL", "RESOURCE_GUARD_ABORT", "RESOURCE_LEAK_SUSPECTED"}
        unmeasured = [t for t in targets if t.get("status") in unmeasured_states]
        complete = not unmeasured
        if not candidates:
            return {"recommended": None, "selection_status": "INCOMPLETE" if unmeasured else "NO_SUPPORTED_CANDIDATE", "reason": "No supported candidate completed cleanly.", "unmeasured": [t.get("target_id") for t in unmeasured]}

        def qscore(t: dict[str, Any]) -> float:
            q=t.get('quality') or {}
            return 0.7*float(q.get('unit_test_pass_rate') or 0)+0.3*float(q.get('pass_at_1') or 0)
        def latency(t: dict[str, Any]) -> float:
            return max(1.0,float((t.get('quality') or {}).get('mean_latency_ms') or 1e18))
        def ram(t: dict[str, Any]) -> float:
            return float(((t.get('resources') or {}).get('peaks') or {}).get('ram_used_percent') or 0)
        def reliability(t: dict[str, Any]) -> float:
            cleanup=t.get('cleanup') or {}
            base=1.0 if t.get('status') in supported_states else 0.0
            if cleanup and cleanup.get('cleanup_verified') is False: base-=0.25
            if int((t.get('quality') or {}).get('harness_errors') or 0): base-=0.5
            return max(0.0,min(1.0,base))

        best_quality=max(candidates,key=lambda t:(qscore(t),-latency(t)))
        best_speed=min(candidates,key=latency)
        best_reliability=max(candidates,key=lambda t:(reliability(t),qscore(t),-latency(t)))
        latencies=[latency(t) for t in candidates]; rams=[ram(t) for t in candidates]
        min_latency,max_latency=min(latencies),max(latencies); min_ram,max_ram=min(rams),max(rams)
        scored=[]
        for t in candidates:
            speed=1.0 if max_latency==min_latency else 1.0-(latency(t)-min_latency)/(max_latency-min_latency)
            resource=1.0 if max_ram==min_ram else 1.0-(ram(t)-min_ram)/(max_ram-min_ram)
            efficiency=0.6*speed+0.4*resource
            rel=reliability(t)
            scored.append({"target_id":t['target_id'],"label":t['label'],"quality_score":round(qscore(t),4),"reliability_score":round(rel,4),"speed_score":round(speed,4),"resource_score":round(resource,4),"efficiency_score":round(efficiency,4)})
        best_efficiency=max(scored,key=lambda r:r['efficiency_score'])
        best_q=qscore(best_quality)
        eligible=[t for t in candidates if qscore(t) >= max(0.0,best_q-0.02)]
        rank_by_id={r['target_id']:r for r in scored}
        def daily_score(t: dict[str, Any]) -> float:
            r=rank_by_id[t['target_id']]
            return 0.60*r['quality_score']+0.25*r['reliability_score']+0.15*r['efficiency_score']
        recommended=max(eligible,key=lambda t:(daily_score(t),-latency(t)))
        eligible_ids={t['target_id'] for t in eligible}
        for r in scored:
            t=next(x for x in candidates if x['target_id']==r['target_id'])
            r['daily_score']=round(daily_score(t),4) if t['target_id'] in eligible_ids else None
            r['quality_gate']=t['target_id'] in eligible_ids
        scored.sort(key=lambda r:(r['daily_score'] is not None,r['daily_score'] or -1,r['quality_score']),reverse=True)
        seven=[t for t in targets if t.get('capacity_group')=='7B_RECOVERY']
        seven_supported=[t for t in seven if t.get('status') in supported_states]
        best_7b=max(seven_supported,key=lambda t:(qscore(t),-latency(t))) if seven_supported else None
        fourteen_envelopes = {}
        fourteen_all = [t for t in targets if str(t.get('capacity_group') or '').startswith('14B_')]
        for quant in ('Q2_K','Q3_K_M','Q4_K_M'):
            rows=[t for t in fourteen_all if t.get('quant_group')==quant]
            good=[t for t in rows if t.get('status') in supported_states]
            strict_good=[t for t in good if (t.get('requested_load_config') or {}).get('n_gpu_layers') is not None]
            best=max(good,key=lambda t:(qscore(t),-latency(t))) if good else None
            max_layers=max([int((t.get('requested_load_config') or {}).get('n_gpu_layers') or 0) for t in strict_good], default=None)
            fourteen_envelopes[quant]={
                'profiles_tested':len(rows),'profiles_supported':len(good),
                'max_verified_gpu_layers':max_layers,
                'best_stable_target':(best or {}).get('target_id'),'best_stable_label':(best or {}).get('label'),
                'download_bytes': next((int(t.get('expected_download_bytes') or 0) for t in rows),0),
                'sha256': next((str(t.get('expected_sha256') or '') for t in rows),'')
            }
        best_14b_candidates=[t for t in fourteen_all if t.get('status') in supported_states]
        best_14b=max(best_14b_candidates,key=lambda t:(qscore(t),-latency(t))) if best_14b_candidates else None
        return {
            "recommended":recommended['target_id'],"recommended_label":recommended['label'],"recommended_daily_score":round(daily_score(recommended),4),
            "selection_status":"COMPLETE" if complete else "INCOMPLETE","provisional":not complete,"unmeasured":[t.get('target_id') for t in unmeasured],
            "best_quality":best_quality['target_id'],"best_quality_label":best_quality['label'],"best_speed":best_speed['target_id'],"best_speed_label":best_speed['label'],
            "best_reliability":best_reliability['target_id'],"best_reliability_label":best_reliability['label'],"best_efficiency":best_efficiency['target_id'],"best_efficiency_label":best_efficiency['label'],
            "quality_gate_delta":0.02,"scores":scored,
            "seven_b_envelope":{"profiles_tested":len(seven),"profiles_supported":len(seven_supported),"best_stable_target":(best_7b or {}).get('target_id'),"best_stable_label":(best_7b or {}).get('label')},
            "fourteen_b_envelopes": fourteen_envelopes,
            "best_14b": (best_14b or {}).get('target_id'), "best_14b_label": (best_14b or {}).get('label'),
            "reliability_note":"Operational reliability = HEALTHY benchmark + harness/cleanup evidence from this run. Repeated-run variance remains a separate future measurement.",
            "claim_boundary":"Quality-gated operational recommendation only. Level 6 still requires comparable extended/repeated model evidence; human productivity remains Level 7.",
        }

    def _update_proven_profiles(self, record: dict[str, Any]) -> dict[str, Any]:
        """Persist successful STRICT 7B configs outside versioned session logs.

        This is operational memory, not Acceptance evidence: it survives ZIP upgrades so
        Local Chat / future Capacity runs can see which concrete configs were proven HEALTHY.
        """
        path = self.repo.reports_dir / "proven-capacity-profiles.json"
        try:
            existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"profiles": {}}
        except Exception:
            existing = {"profiles": {}}
        profiles = existing.setdefault("profiles", {})
        supported = {"SUPPORTED", "SUPPORTED_DEGRADED", "SUPPORTED_FULL_GPU", "SUPPORTED_PARTIAL_GPU", "SUPPORTED_AUTO_GPU", "SUPPORTED_CPU_HEAVY"}
        for t in record.get("targets") or []:
            if not (t.get("capacity_group") == "7B_RECOVERY" or str(t.get("capacity_group") or "").startswith("14B_")) or t.get("status") not in supported or not t.get("quality"):
                continue
            cfg = t.get("actual_load_config") or t.get("requested_load_config") or {}
            key = str(t.get("target_id") or "")
            profiles[key] = {
                "target_id": key, "label": t.get("label"), "model_key": t.get("model_key"),
                "status": t.get("status"), "quality_status": t.get("quality_status"),
                "config": cfg, "quality": t.get("quality"), "last_verified_at": t.get("completed_at") or utc_now(),
                "capacity_run_id": record.get("capacity_run_id"), "version": record.get("version"),
            }
        payload = {"updated_at": utc_now(), "profiles": profiles}
        try:
            self.repo.write_json(path, payload)
        except Exception as exc:
            try: self.repo.write_error("proven_capacity_profiles_persist_failed", exc)
            except Exception: pass
        return {"path": str(path), "count": len(profiles), "profiles": list(profiles.values())}

    def _report(self, record: dict[str, Any]) -> str:
        lines = [
            f"# Hardware Capacity Lab · {record.get('capacity_run_id')}", "",
            f"Version: {record.get('version')}",
            f"Started: {record.get('started_at')}",
            f"Finished: {record.get('completed_at')}",
            f"Status: {record.get('status')}", "",
            "| Model | Runtime | Capacity | Quality | Tests | pass@1 | Mean latency | Peak RAM |",
            "|---|---|---|---|---:|---:|---:|---:|",
        ]
        for t in record.get("targets", []):
            q = t.get("quality") or {}; peaks = (t.get("resources") or {}).get("peaks") or {}
            lines.append(
                f"| {t.get('label')} | {t.get('provider')} | {t.get('status')} | {t.get('quality_status') or '—'} | "
                f"{float(q.get('unit_test_pass_rate') or 0)*100:.1f}% | {float(q.get('pass_at_1') or 0)*100:.1f}% | "
                f"{float(q.get('mean_latency_ms') or 0)/1000:.1f}s | {float(peaks.get('ram_used_percent') or 0):.1f}% |"
            )
        summary = record.get("summary") or {}
        lines += ["", f"Recommended operational sweet spot: **{summary.get('recommended_label') or 'none'}**", "", record.get("claim_boundary") or ""]
        return "\n".join(lines) + "\n"

    def _run(self, run_id: str) -> None:
        run_scope = None
        final_cleanup = None
        try:
            record = self.get(run_id)
            run_perf = time.perf_counter()
            record["_perf_started"] = run_perf
            run_scope = self.resources.begin_scope("hardware_capacity_lab", scope_id=run_id, target_count=len(record["targets"]))
            # Do NOT take the expensive Windows machine snapshot here. Heavy-first
            # 3B/7B acquisition must start immediately; full machine telemetry is
            # captured after acquisition and before any GPU/model load.
            record["status"] = "running"
            self._persist(record, event="capacity.started", machine=None, fast_start=True)
            lower_hardware_limit = False

            for target in record["targets"]:
                if run_id in self._cancel:
                    target["status"] = "STOPPED"; target["phase"] = "STOPPED"
                    self._persist(record, target)
                    break
                target_started = time.perf_counter()
                target["started_at"] = utc_now(); target["status"] = "RUNNING"; target["phase"] = "PRECHECK"
                target_scope = self.resources.begin_scope("capacity_target", scope_id=f"{run_id}-{target['ordinal']}", target_id=target["target_id"], provider=target["provider"], model=target["model"], resource_guard_mode="telemetry_only", ram_gate_mb=0)
                target["resource_scope_id"] = target_scope
                cleanup = None
                resource_summary = None
                try:
                    heavy_first = target["provider"] == "lmstudio" and target.get("parameter_class") in {"3B", "7B", "14B"}
                    # Network/disk acquisition first. No GPU isolation or 6x WMI snapshots
                    # are required merely to download a GGUF.
                    if heavy_first:
                        cache_key = f"{target.get('source')}|{target.get('quantization')}|{target.get('filename')}"
                        resolved = record.setdefault("resolved_models", {})
                        cached_key = str(resolved.get(cache_key) or "")
                        if cached_key:
                            model_key = cached_key
                            target["model_key"] = model_key
                            target["download"] = {"already_present": True, "model_key": model_key, "acquisition_method": "capacity_run_reuse", "reused_for_mode": target.get("mode_label")}
                            target["message"] = f"MODEL REUSE · {model_key} · без повторного download/import"
                            self._persist(record, target, "capacity.model_reused", target_id=target["target_id"], model_key=model_key)
                        else:
                            model_key = self._acquire_lmstudio_model(record, target)
                            resolved[cache_key] = model_key
                            self._persist(record, target, "capacity.model_resolved", target_id=target["target_id"], model_key=model_key)
                    else:
                        model_key = ""

                    self._phase(record, target, "PRECHECK", "Resource guard + fast provider isolation before model load…")
                    snap_t = time.perf_counter()
                    initial = self.resources.snapshot("capacity_target_precheck", scope_id=target_scope, force=True)
                    if record.get("machine") is None:
                        record["machine"] = self._machine_profile(initial)
                        record.setdefault("timing", {})["machine_profile_ms"] = round((time.perf_counter() - snap_t) * 1000, 2)
                        self._persist(record, event="capacity.machine_profile", machine=record["machine"])
                    critical = ((initial.get("safety") or {}).get("critical") or [])
                    if critical:
                        raise HardwareLimit("resource_preflight:" + ";".join(critical))
                    self.resources.prepare_target(
                        target["provider"], target["model"], scope_id=target_scope,
                        before_snapshot=initial, fast_isolation=True,
                    )

                    if target["provider"] == "transformers":
                        api_model = self._prepare_transformers(record, target)
                    elif target["provider"] == "ollama":
                        api_model = self._prepare_ollama(record, target)
                    elif target["provider"] == "lmstudio":
                        api_model = self._activate_lmstudio_model(record, target, model_key) if heavy_first else self._prepare_lmstudio(record, target, initial)
                    else:
                        raise RuntimeError("unsupported_capacity_provider")
                    target["api_model"] = api_model

                    if target.get("load_strategy") == "llama_direct_strict":
                        pre = self._direct_provider_preflight(target, api_model)
                        # Use the model id actually exposed by this exact dynamic endpoint.
                        # This avoids routing a healthy STRICT server back through LM Studio :1234.
                        if pre.get("benchmark_model"):
                            api_model = str(pre["benchmark_model"])
                            target["api_model"] = api_model
                    else:
                        pre = self.resources.provider_preflight(target["provider"], api_model, target.get("backend") or "directml")
                    target["preflight"] = pre
                    if not pre.get("ok"):
                        reasons = ";".join(pre.get("reasons") or [])
                        if self._memory_failure(reasons) or reasons.startswith("resource:"):
                            raise HardwareLimit("provider_preflight:" + reasons)
                        if target.get("load_strategy") == "llama_direct_strict":
                            target.setdefault("load_attempt", {})["failure_class"] = "DIRECT_ENDPOINT_PREFLIGHT_FAILED"
                            raise RuntimeError("direct_provider_preflight:" + reasons)
                        raise RuntimeError("provider_preflight:" + reasons)

                    abort = self.resources.should_abort(target_scope)
                    if abort:
                        raise RuntimeError("resource_safety_abort:" + abort)

                    self._phase(record, target, "BENCHMARK", "CORE QUALITY · 4 frozen tasks · real inference…")
                    t = time.perf_counter()
                    result = run_benchmark(self.root, {
                        "provider": target["provider"], "model": api_model, "backend": target.get("backend") or "directml",
                        "task_keys": list(SUITES["core"]), "ab": False, "profile": "engineering",
                        "max_new_tokens": record["max_new_tokens"], "allow_download": False,
                        "resource_scope_id": target_scope, "suite": "capacity_core",
                        "correlation_id": f"{run_id}-{target['target_id']}",
                        "base_url": target.get("benchmark_base_url"),
                    }, self.repo, resource_supervisor=self.resources)
                    target["timing"]["benchmark_ms"] = round((time.perf_counter() - t) * 1000, 2)
                    self.repo.append_ai_benchmark(result)
                    target["benchmark"] = result.get("benchmark_id")
                    target["quality"] = self._benchmark_summary(result)

                    abort = self.resources.should_abort(target_scope)
                    if abort:
                        raise RuntimeError("resource_safety_abort:" + abort)

                except HardwareLimit as exc:
                    target["status"] = "LOAD_FAILED_RESOURCE_PRESSURE" if (target.get("capacity_group") == "7B_RECOVERY" or str(target.get("capacity_group") or "").startswith("14B_")) else "HARDWARE_LIMIT"
                    target["quality_status"] = "NOT_RUN" if not target.get("quality") else "UNKNOWN"
                    raw_error = str(exc)
                    target["error_raw"] = raw_error
                    target["error"] = self._compact_failure_message(raw_error, target)
                    target["error_summary"] = target["error"]
                    if target["provider"] == "lmstudio":
                        lower_hardware_limit = True
                except ModelDownloadError as exc:
                    target["status"] = "DOWNLOAD_FAIL"
                    target["quality_status"] = "NOT_RUN"
                    target["error"] = str(exc)
                    self.repo.write_error("capacity_target_download_failed", exc, capacity_run_id=run_id, target_id=target["target_id"], provider=target["provider"], model=target["model"])
                except ModelImportError as exc:
                    target["status"] = "IMPORT_FAIL"
                    target["quality_status"] = "NOT_RUN"
                    target["error"] = str(exc)
                    self.repo.write_error("capacity_target_import_failed", exc, capacity_run_id=run_id, target_id=target["target_id"], provider=target["provider"], model=target["model"])
                except Exception as exc:
                    text = f"{type(exc).__name__}: {exc}"
                    target["error_raw"] = text
                    target["error"] = self._compact_failure_message(text, target)
                    target["error_summary"] = target["error"]
                    low_text = text.lower()
                    if "capacity_stop_requested" in text:
                        target["status"] = "STOPPED"
                    elif "direct_llama_port_busy:" in low_text:
                        target["status"] = "INVALID_RUN"
                        target.setdefault("load_attempt", {})["failure_class"] = "PORT_COLLISION"
                    elif "resource_safety_abort:" in text:
                        target["status"] = "RESOURCE_GUARD_ABORT"
                    elif self._memory_failure(text):
                        target["status"] = "LOAD_FAILED_RESOURCE_PRESSURE" if (target.get("capacity_group") == "7B_RECOVERY" or str(target.get("capacity_group") or "").startswith("14B_")) else "HARDWARE_LIMIT"
                        if target["provider"] == "lmstudio":
                            lower_hardware_limit = True
                    elif "http 500" in low_text or "httperror" in low_text or "runtimehttperror" in low_text:
                        target["status"] = "HTTP_RUNTIME_ERROR"
                        target.setdefault("load_attempt", {}).setdefault("failure_class", "HTTP_RUNTIME_ERROR")
                    elif target.get("provider") == "lmstudio" and "llama-server" in low_text and "healthy" in low_text:
                        target["status"] = "ENGINE_LOAD_CRASH"
                    else:
                        target["status"] = "RUNTIME_FAIL"
                    self.repo.write_error("capacity_target_failed", exc, capacity_run_id=run_id, target_id=target["target_id"], provider=target["provider"], model=target["model"])
                finally:
                    self._phase(record, target, "CLEANUP", "Unload + RAM/GPU/process release verification…")
                    cleanup_started = time.perf_counter()
                    try:
                        direct_stop = None
                        if target.get("load_strategy") == "llama_direct_strict":
                            try:
                                stop_job = self.runtime_control.start("lmstudio_direct_stop", {"pid": int(target.get("direct_process_pid") or 0), "port": int(target.get("direct_port") or 0), "stale_alias_prefix": "capacity-"})
                                direct_stop = self._wait_job(record, target, stop_job, "STRICT llama.cpp stop", 60).get("result")
                            except Exception as stop_exc:
                                direct_stop = {"stopped": False, "error": f"{type(stop_exc).__name__}: {stop_exc}"}
                        cleanup = self.resources.release_provider(target["provider"], target.get("api_model") or target["model"], reason="capacity_target_finally", final=True, scope_id=target_scope)
                        if direct_stop is not None and isinstance(cleanup, dict):
                            cleanup["direct_strict_stop"] = direct_stop
                    except Exception as exc:
                        cleanup = {"status": "FAIL", "cleanup_verified": False, "error": f"{type(exc).__name__}: {exc}"}
                        self.repo.write_error("capacity_target_cleanup_failed", exc, capacity_run_id=run_id, target_id=target["target_id"])
                    target["timing"]["cleanup_ms"] = round((time.perf_counter() - cleanup_started) * 1000, 2)
                    target["cleanup"] = cleanup
                    try:
                        resource_summary = self.resources.end_scope(target_scope, status=target["status"], cleanup=cleanup)
                    except Exception as exc:
                        resource_summary = {"status": "ERROR", "error": f"{type(exc).__name__}: {exc}", "peaks": {}}
                    target["resources"] = resource_summary
                    observations = (resource_summary or {}).get("observations") or {}
                    observed_cfg = observations.get("latest_llama_server_config")
                    if observed_cfg:
                        target["observed_runtime_config"] = observed_cfg
                        # This is the actual llama-server command-line configuration seen
                        # on Windows even when LM Studio never reached HEALTHY.  It is more
                        # useful than a LOW-confidence estimate for failed 7B attempts.
                        if not target.get("actual_load_config"):
                            target["actual_load_config"] = observed_cfg
                    if target["status"] == "RUNNING" and target.get("quality"):
                        target["status"], target["quality_status"] = self._classify_supported(target, resource_summary)
                    elif target["status"] not in {"HARDWARE_LIMIT", "LOAD_FAILED_RESOURCE_PRESSURE", "ENGINE_LOAD_CRASH", "HTTP_RUNTIME_ERROR", "INVALID_RUN", "DOWNLOAD_FAIL", "IMPORT_FAIL", "STOPPED", "RESOURCE_GUARD_ABORT"} and not (cleanup or {}).get("cleanup_verified", True):
                        target["status"] = "RESOURCE_LEAK_SUSPECTED"
                    if target.get("quality") and not target.get("quality_status"):
                        _, target["quality_status"] = self._classify_supported(target, resource_summary)
                    if target["provider"] == "lmstudio" and target["status"] in {"RESOURCE_GUARD_ABORT", "RESOURCE_LEAK_SUSPECTED"}:
                        lower_hardware_limit = True
                    target["completed_at"] = utc_now()
                    target["duration_ms"] = round((time.perf_counter() - target_started) * 1000, 2)
                    target["phase"] = "DONE"
                    target.pop("runtime_job", None)
                    record["completed_targets"] += 1
                    record["progress"] = round(record["completed_targets"] / record["total_targets"] * 100, 1)
                    record["current_target"] = ""
                    self._persist(record, target, "capacity.target.completed", target_id=target["target_id"], status=target["status"], quality_status=target.get("quality_status"), timing=target["timing"])

            # Keep the authoritative in-memory record; disk may have been briefly locked.
            record.pop("_perf_started", None)
            record["status"] = "finalizing"
            record["summary"] = self._selection_summary(record["targets"])
            record["proven_profiles"] = self._update_proven_profiles(record)
            self._persist(record, event="capacity.workload_completed", summary=record["summary"], proven_profiles=record["proven_profiles"])
        except Exception as exc:
            try:
                record = self.get(run_id)
            except Exception:
                record = {"capacity_run_id": run_id, "targets": []}
            record["status"] = "failed"
            record["error"] = f"{type(exc).__name__}: {exc}"
            self.repo.write_error("capacity_lab_failed", exc, capacity_run_id=run_id)
            self._persist(record, event="capacity.failed", error=record["error"])
        finally:
            try:
                final_cleanup = self.resources.release_all(reason="capacity_lab_finally", scope_id=run_scope)
            except Exception as exc:
                final_cleanup = {"status": "FAIL", "error": f"{type(exc).__name__}: {exc}"}
                self.repo.write_error("capacity_final_cleanup_failed", exc, capacity_run_id=run_id)
            if run_scope:
                try:
                    try:
                        scope_status = self.get(run_id).get("status", "unknown")
                    except Exception:
                        scope_status = "unknown"
                    self.resources.end_scope(run_scope, status=scope_status, final_cleanup=final_cleanup)
                except Exception:
                    pass
            try:
                record = self.get(run_id)
            except Exception:
                record = {"capacity_run_id": run_id, "targets": []}
            cancelled = run_id in self._cancel
            if record.get("status") == "finalizing":
                record["status"] = "stopped" if cancelled else "completed"
            record["completed_at"] = utc_now()
            record["final_cleanup"] = final_cleanup
            record["summary"] = self._selection_summary(record.get("targets") or [])
            # Build the report before exposing terminal status to polling clients so
            # `completed` means all primary evidence artifacts have been attempted.
            try:
                self.repo.write_capacity_report(run_id, self._report(record))
            except (PermissionError, OSError) as exc:
                record.setdefault("persistence_warnings", []).append({"at": utc_now(), "errors": [f"REPORT.md:{type(exc).__name__}:{exc}"]})
            self._persist(record, event="capacity.finished", status=record.get("status"), summary=record.get("summary"), final_cleanup=final_cleanup)
            with self._lock:
                self._cancel.discard(run_id)
                self._paused_downloads.discard(run_id)
                if self._active_id == run_id:
                    self._active_id = ""
