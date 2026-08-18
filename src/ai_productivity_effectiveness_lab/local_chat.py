from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from .repository import utc_now
from .runtime_control import _find_lms


PRESETS: dict[str, dict[str, Any]] = {
    "7b-02": {"label": "7B · ~2% layers · STRICT", "n_gpu_layers": 1, "context_length": 2048, "eval_batch_size": 128, "ubatch_size": 64, "parallel": 1, "threads": 4, "flash_attention": True, "offload_kv_cache_to_gpu": False},
    "7b-05": {"label": "7B · ~5% layers · STRICT", "n_gpu_layers": 2, "context_length": 2048, "eval_batch_size": 128, "ubatch_size": 64, "parallel": 1, "threads": 4, "flash_attention": True, "offload_kv_cache_to_gpu": False},
    "7b-10": {"label": "7B · ~10% layers · STRICT", "n_gpu_layers": 3, "context_length": 2048, "eval_batch_size": 128, "ubatch_size": 64, "parallel": 1, "threads": 4, "flash_attention": True, "offload_kv_cache_to_gpu": False},
    "7b-25": {"label": "7B · ~25% layers · STRICT", "n_gpu_layers": 7, "context_length": 2048, "eval_batch_size": 128, "ubatch_size": 64, "parallel": 1, "threads": 4, "flash_attention": True, "offload_kv_cache_to_gpu": False},
    "7b-50": {"label": "7B · ~50% layers · STRICT · proven", "n_gpu_layers": 14, "context_length": 2048, "eval_batch_size": 128, "ubatch_size": 64, "parallel": 1, "threads": 4, "flash_attention": True, "offload_kv_cache_to_gpu": False},
    "7b-75": {"label": "7B · ~75% layers · STRICT", "n_gpu_layers": 21, "context_length": 2048, "eval_batch_size": 128, "ubatch_size": 64, "parallel": 1, "threads": 4, "flash_attention": True, "offload_kv_cache_to_gpu": False},
    "7b-memory": {"label": "7B · Memory tuned · STRICT", "n_gpu_layers": 14, "context_length": 1024, "eval_batch_size": 64, "ubatch_size": 32, "parallel": 1, "threads": 4, "flash_attention": True, "offload_kv_cache_to_gpu": False},
    "cpu": {"label": "0 GPU layers · Vulkan runtime", "n_gpu_layers": 0, "context_length": 2048, "eval_batch_size": 128, "ubatch_size": 64, "parallel": 1, "threads": 4, "flash_attention": True, "offload_kv_cache_to_gpu": False},
    "14b-10": {"label": "14B · ~10% layers · STRICT", "n_gpu_layers": 5, "context_length": 1024, "eval_batch_size": 64, "ubatch_size": 32, "parallel": 1, "threads": 4, "flash_attention": True, "offload_kv_cache_to_gpu": False},
    "14b-25": {"label": "14B · ~25% layers · STRICT", "n_gpu_layers": 12, "context_length": 1024, "eval_batch_size": 64, "ubatch_size": 32, "parallel": 1, "threads": 4, "flash_attention": True, "offload_kv_cache_to_gpu": False},
    "14b-50": {"label": "14B · ~50% layers · STRICT", "n_gpu_layers": 24, "context_length": 1024, "eval_batch_size": 64, "ubatch_size": 32, "parallel": 1, "threads": 4, "flash_attention": True, "offload_kv_cache_to_gpu": False},
}


def _http_json(url: str, payload: dict[str, Any] | None = None, timeout: float = 15.0) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return json.loads(raw or "{}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {body[-4000:]}") from exc


class LocalModelChatManager:
    """Persistent local chat around the same strict llama.cpp runtime used by Capacity Lab."""

    PORT = 12345

    def __init__(self, root: Path, repo: Any, runtime_control: Any):
        self.root = root
        self.repo = repo
        self.runtime_control = runtime_control
        self._lock = threading.RLock()
        self._path = self.repo.reports_dir / "local-model-chat.json"
        self._state: dict[str, Any] = {
            "status": "stopped", "job_id": None, "stop_job_id": None, "base_url": None,
            "process_pid": None, "identifier": None, "model_key": None, "config": None,
            "started_at": None, "last_error": None, "messages": [], "session_id": "chat-" + uuid.uuid4().hex[:12],
        }
        self._load()

    def _load(self) -> None:
        try:
            if self._path.exists():
                saved = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    self._state.update(saved)
                    # A process from a previous app process is never assumed alive without health verification.
                    if self._state.get("status") in {"loading", "stopping"}:
                        self._state["status"] = "unknown"
        except Exception:
            pass

    def _persist(self) -> None:
        try:
            self.repo.write_json(self._path, self._state)
        except Exception as exc:
            try: self.repo.write_error("local_chat_persist_failed", exc)
            except Exception: pass

    @staticmethod
    def presets() -> list[dict[str, Any]]:
        return [{"id": key, **value} for key, value in PRESETS.items()]

    def models(self) -> dict[str, Any]:
        lms = _find_lms()
        if not lms:
            return {"available": False, "error": "LM Studio CLI lms не найден", "models": [], "recommended": None}
        try:
            rows = self.runtime_control._lmstudio_local_models(lms, timeout_s=20.0)
        except Exception as exc:
            return {"available": False, "error": f"{type(exc).__name__}: {exc}", "models": [], "recommended": None}
        models = []
        recommended = None
        for row in rows:
            key = self.runtime_control._lmstudio_model_key(row)
            if not key:
                continue
            label = str(row.get("displayName") or row.get("display_name") or row.get("name") or key)
            text = (label + " " + key).lower()
            item = {"model_key": key, "label": label, "path": row.get("path")}
            models.append(item)
            if recommended is None and all(x in text for x in ("qwen", "coder", "7b")):
                recommended = key
        return {"available": True, "models": models, "recommended": recommended or (models[0]["model_key"] if models else None)}

    def _sync_jobs(self) -> None:
        job_id = self._state.get("job_id")
        if job_id and self._state.get("status") == "loading":
            try:
                job = self.runtime_control.get_job(str(job_id))
                if job.get("status") == "completed":
                    result = job.get("result") or {}
                    self._state.update({
                        "status": "running", "base_url": result.get("base_url"), "process_pid": result.get("process_pid"),
                        "identifier": result.get("identifier"), "started_at": utc_now(), "last_error": None,
                        "actual_load_config": result.get("actual_load_config"),
                    })
                    self._persist()
                elif job.get("status") in {"failed", "cancelled", "interrupted"}:
                    self._state.update({"status": "failed", "last_error": job.get("error") or job.get("message")})
                    self._persist()
            except Exception as exc:
                self._state.update({"status": "failed", "last_error": f"runtime_job_lost:{exc}"})
                self._persist()
        stop_id = self._state.get("stop_job_id")
        if stop_id and self._state.get("status") == "stopping":
            try:
                job = self.runtime_control.get_job(str(stop_id))
                if job.get("status") in {"completed", "failed", "cancelled", "interrupted"}:
                    self._state.update({"status": "stopped", "base_url": None, "process_pid": None, "identifier": None, "stop_job_id": None})
                    self._persist()
            except Exception:
                self._state.update({"status": "stopped", "base_url": None, "process_pid": None, "identifier": None, "stop_job_id": None})
                self._persist()

    def is_active(self) -> bool:
        with self._lock:
            self._sync_jobs()
            return self._state.get("status") in {"loading", "running", "stopping"}

    def status(self) -> dict[str, Any]:
        with self._lock:
            self._sync_jobs()
            row = json.loads(json.dumps(self._state, ensure_ascii=False))
        if row.get("status") == "running" and row.get("base_url"):
            try:
                h = _http_json(str(row["base_url"]).rsplit("/v1", 1)[0] + "/health", timeout=1.0)
                row["healthy"] = str(h.get("status") or "").lower() == "ok"
                if not row["healthy"]:
                    row["health"] = h
            except Exception as exc:
                row["healthy"] = False
                row["health_error"] = str(exc)
        else:
            row["healthy"] = False
        row["presets"] = self.presets()
        active_job = row.get("job_id") if row.get("status") == "loading" else row.get("stop_job_id") if row.get("status") == "stopping" else None
        if active_job:
            try: row["runtime_job"] = self.runtime_control.get_job(str(active_job))
            except Exception: row["runtime_job"] = None
        return row

    def start(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._sync_jobs()
            if self._state.get("status") in {"loading", "stopping"}:
                raise ValueError("local_chat_runtime_busy")
            model_key = str(payload.get("model_key") or "").strip()
            if not model_key:
                model_key = str(self.models().get("recommended") or "")
            if not model_key:
                raise ValueError("local_chat_model_key_required")
            cfg = {
                "n_gpu_layers": max(0, min(int(payload.get("n_gpu_layers", 14)), 999)),
                "context_length": max(256, min(int(payload.get("context_length", 2048)), 32768)),
                "eval_batch_size": max(16, min(int(payload.get("eval_batch_size", 128)), 2048)),
                "ubatch_size": max(8, min(int(payload.get("ubatch_size", 64)), 2048)),
                "parallel": max(1, min(int(payload.get("parallel", 1)), 4)),
                "threads": max(1, min(int(payload.get("threads", 4)), 64)),
                "flash_attention": bool(payload.get("flash_attention", True)),
                "offload_kv_cache_to_gpu": bool(payload.get("offload_kv_cache_to_gpu", False)),
                "mlock": bool(payload.get("mlock", False)),
                "fit": str(payload.get("fit") or "off").lower() if str(payload.get("fit") or "off").lower() in {"off", "on"} else "off",
                "port": max(1024, min(int(payload.get("port", self.PORT)), 65535)),
            }
            cfg["ubatch_size"] = min(cfg["ubatch_size"], cfg["eval_batch_size"])
            identifier = "chat-" + uuid.uuid4().hex[:10]
            params = {
                "model_key": model_key, "identifier": identifier, **cfg,
                "isolate_lmstudio": False, "stale_alias_prefix": "chat-", "timeout_s": 1200,
            }
            job = self.runtime_control.start("lmstudio_direct_load_model", params)
            self._state.update({
                "status": "loading", "job_id": job["job_id"], "stop_job_id": None, "model_key": model_key,
                "config": cfg, "identifier": identifier, "base_url": None, "process_pid": None, "last_error": None,
            })
            self.repo.write_log("local_chat_model_start_requested", model_key=model_key, config=cfg, runtime_job_id=job["job_id"])
            self._persist()
        return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._sync_jobs()
            if self._state.get("status") == "loading":
                raise ValueError("local_chat_model_is_still_loading")
            if self._state.get("status") == "stopping":
                return self.status()
            job = self.runtime_control.start("lmstudio_direct_stop", {
                "pid": int(self._state.get("process_pid") or 0), "stale_alias_prefix": "chat-"
            })
            self._state.update({"status": "stopping", "stop_job_id": job["job_id"]})
            self.repo.write_log("local_chat_model_stop_requested", pid=self._state.get("process_pid"), runtime_job_id=job["job_id"])
            self._persist()
        return self.status()

    def shutdown_cleanup(self) -> dict[str, Any]:
        """Best-effort synchronous cleanup used when the main application exits."""
        pid = int(self._state.get("process_pid") or 0)
        stopped = False
        if os.name == "nt" and pid > 0:
            try:
                r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, text=True, timeout=12, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                stopped = r.returncode == 0
            except Exception:
                pass
        if os.name == "nt":
            ps = shutil.which("powershell.exe") or shutil.which("powershell")
            if ps:
                script = "Get-CimInstance Win32_Process | Where-Object {$_.Name -eq 'llama-server.exe' -and $_.CommandLine -like '*--alias chat-*'} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
                try:
                    subprocess.run([ps, "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=12, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    stopped = True
                except Exception:
                    pass
        with self._lock:
            self._state.update({"status": "stopped", "base_url": None, "process_pid": None, "identifier": None, "job_id": None, "stop_job_id": None})
            self._persist()
        try: self.repo.write_log("local_chat_shutdown_cleanup", pid=pid or None, stopped=stopped)
        except Exception: pass
        return {"pid": pid or None, "stopped": stopped}

    def clear(self) -> dict[str, Any]:
        with self._lock:
            self._state["messages"] = []
            self._state["session_id"] = "chat-" + uuid.uuid4().hex[:12]
            self._persist()
        return self.status()

    def send(self, payload: dict[str, Any]) -> dict[str, Any]:
        text = str(payload.get("message") or "").strip()
        if not text:
            raise ValueError("chat_message_required")
        with self._lock:
            self._sync_jobs()
            if self._state.get("status") != "running" or not self._state.get("base_url"):
                raise ValueError("local_chat_model_not_running")
            base_url = str(self._state["base_url"])
            identifier = str(self._state.get("identifier") or "")
            history = [m for m in self._state.get("messages", []) if m.get("role") in {"user", "assistant"}][-24:]
        system_prompt = str(payload.get("system_prompt") or "").strip()
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.extend({"role": str(m["role"]), "content": str(m.get("content") or "")} for m in history)
        messages.append({"role": "user", "content": text})
        request_payload: dict[str, Any] = {
            "model": identifier, "messages": messages, "stream": False,
            "temperature": max(0.0, min(float(payload.get("temperature", 0.2)), 2.0)),
            "top_p": max(0.01, min(float(payload.get("top_p", 0.9)), 1.0)),
            "max_tokens": max(1, min(int(payload.get("max_tokens", 512)), 4096)),
        }
        if payload.get("seed") not in {None, ""}:
            request_payload["seed"] = int(payload["seed"])
        started = time.perf_counter()
        result = _http_json(base_url.rstrip("/") + "/chat/completions", request_payload, timeout=max(30.0, min(float(payload.get("timeout_s", 300)), 900.0)))
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        choices = result.get("choices") or []
        content = ""
        finish_reason = None
        if choices:
            content = str(((choices[0].get("message") or {}).get("content")) or "")
            finish_reason = choices[0].get("finish_reason")
        if not content:
            raise RuntimeError("local_chat_empty_model_response")
        now = utc_now()
        user_row = {"role": "user", "content": text, "at": now}
        assistant_row = {"role": "assistant", "content": content, "at": utc_now(), "latency_ms": elapsed_ms, "usage": result.get("usage"), "finish_reason": finish_reason}
        with self._lock:
            self._state.setdefault("messages", []).extend([user_row, assistant_row])
            self._state["messages"] = self._state["messages"][-40:]
            self._persist()
        self.repo.write_log("local_chat_turn", session_id=self._state.get("session_id"), model_key=self._state.get("model_key"), identifier=identifier, latency_ms=elapsed_ms, usage=result.get("usage"), finish_reason=finish_reason, user_chars=len(text), assistant_chars=len(content))
        return {"message": assistant_row, "latency_ms": elapsed_ms, "usage": result.get("usage"), "finish_reason": finish_reason, "status": self.status()}
