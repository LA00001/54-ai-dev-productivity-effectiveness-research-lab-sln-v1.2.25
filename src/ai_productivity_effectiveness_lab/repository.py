from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import sys
import threading
import time
import traceback
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json_safe(value: Any) -> Any:
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except Exception:
        return str(value)


def _slug(value: str) -> str:
    out = []
    for ch in value:
        out.append(ch if ch.isalnum() or ch in {"-", "_", "."} else "_")
    return "".join(out)[:140] or "artifact"


class Repository:
    """Durable storage + deep structured observability for one application session.

    The launcher points ``AI_TOOL_EFFECTIVENESS_RUN_LOG_DIR`` to a versioned session
    directory.  Every significant application action is mirrored there so a single
    Handoff ZIP can reconstruct what happened without relying on screenshots.
    """

    def __init__(self, root: Path):
        self.root = root
        configured = (os.environ.get("AI_TOOL_EFFECTIVENESS_HOME") or os.environ.get("AI_TOOL_EFFECTIVENESS_AGENT_HOME") or "").strip()
        self.home = Path(configured) if configured else (
            Path(os.environ["LOCALAPPDATA"]) / "AIToolEffectivenessResearchLab"
            if os.name == "nt" and os.environ.get("LOCALAPPDATA")
            else root / ".local"
        )
        self.data_dir = self.home / "data"
        self.reports_dir = self.home / "reports"
        requested_session = (os.environ.get("AI_TOOL_EFFECTIVENESS_RUN_LOG_DIR") or "").strip()
        self.logs_dir = Path(requested_session) if requested_session else self.home / "logs" / "standalone" / datetime.now().strftime("%Y%m%d-%H%M%S")
        self.session_dir = self.logs_dir
        self.handoffs_dir = self.home / "handoffs"

        self.events_dir = self.session_dir / "events"
        self.http_dir = self.session_dir / "http"
        self.ui_dir = self.session_dir / "ui"
        self.runtime_dir = self.session_dir / "runtime"
        self.runtime_jobs_dir = self.runtime_dir / "jobs"
        self.runtime_commands_dir = self.runtime_dir / "commands"
        self.runtime_imports_dir = self.runtime_dir / "lmstudio-imports"
        self.benchmarks_dir = self.session_dir / "benchmarks"
        self.matrices_dir = self.session_dir / "matrices"
        self.capacity_labs_dir = self.session_dir / "capacity-labs"
        self.experiments_dir = self.session_dir / "experiments"
        self.datasets_dir = self.session_dir / "datasets"
        self.system_dir = self.session_dir / "system"
        self.errors_dir = self.session_dir / "errors"
        self.diagnostics_dir = self.session_dir / "diagnostics"
        self.resources_dir = self.session_dir / "resources"
        self.resource_scopes_dir = self.resources_dir / "scopes"

        for path in (
            self.data_dir, self.reports_dir, self.session_dir, self.handoffs_dir,
            self.events_dir, self.http_dir, self.ui_dir, self.runtime_dir,
            self.runtime_jobs_dir, self.runtime_commands_dir, self.runtime_imports_dir, self.benchmarks_dir, self.matrices_dir, self.capacity_labs_dir,
            self.experiments_dir, self.datasets_dir, self.system_dir, self.errors_dir,
            self.diagnostics_dir, self.resources_dir, self.resource_scopes_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

        self.history_path = self.reports_dir / "experiment-history.jsonl"
        self.ai_history_path = self.reports_dir / "real-ai-benchmark-history.jsonl"
        self.log_path = self.session_dir / "application.jsonl"  # compatibility + human-readable handoff root
        self.application_events_path = self.events_dir / "application.jsonl"
        self.http_path = self.http_dir / "requests.jsonl"
        self.ui_events_path = self.ui_dir / "events.jsonl"
        self.runtime_events_path = self.runtime_dir / "events.jsonl"
        self.errors_path = self.errors_dir / "errors.jsonl"
        self.resource_samples_path = self.resources_dir / "samples.jsonl"
        self.resource_events_path = self.resources_dir / "events.jsonl"
        self._lock = threading.RLock()
        for stream in (self.log_path, self.application_events_path, self.http_path, self.ui_events_path, self.runtime_events_path, self.errors_path, self.resource_samples_path, self.resource_events_path):
            stream.touch(exist_ok=True)

        self.snapshot_system("environment.json", self.environment_snapshot())

    # ---------- generic durable writers ----------
    def _append(self, path: Path, row: dict[str, Any]) -> None:
        payload = json.dumps(row, ensure_ascii=False, default=str)
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, path.open("a", encoding="utf-8") as handle:
            handle.write(payload + "\n")

    def write_json(self, path: Path, payload: Any) -> Path:
        """Persist JSON robustly on Windows even when readers/AV briefly lock the target.

        Primary path is atomic ``os.replace`` with a unique temp file.  Some Windows
        readers allow ordinary writes but temporarily deny the delete/rename sharing
        required by ``os.replace``; after several atomic retries we therefore attempt a
        locked in-place rewrite.  A final deferred snapshot is preserved before raising
        so evidence is not silently lost.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
        last_exc: Exception | None = None
        for attempt in range(20):
            temp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp")
            try:
                with self._lock:
                    temp.write_text(data, encoding="utf-8")
                    os.replace(temp, path)
                return path
            except PermissionError as exc:
                last_exc = exc
                # WinError 5 can be caused by a reader/indexer denying rename/delete
                # sharing while still permitting a normal overwrite.  This fallback is
                # serialized by the repository lock; polling readers already tolerate a
                # transient parse miss and will retry on the next request.
                if attempt >= 3:
                    try:
                        with self._lock, path.open("w", encoding="utf-8", newline="") as handle:
                            handle.write(data)
                            handle.flush()
                            try:
                                os.fsync(handle.fileno())
                            except OSError:
                                pass
                        try:
                            temp.unlink(missing_ok=True)
                        except Exception:
                            pass
                        return path
                    except (PermissionError, OSError) as direct_exc:
                        last_exc = direct_exc
                try:
                    temp.unlink(missing_ok=True)
                except Exception:
                    pass
                time.sleep(min(0.05 * (attempt + 1), 0.35))
            except Exception:
                try:
                    temp.unlink(missing_ok=True)
                except Exception:
                    pass
                raise
        try:
            deferred = path.with_name(f"{path.name}.deferred.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.json")
            deferred.write_text(data, encoding="utf-8")
        except Exception:
            pass
        assert last_exc is not None
        raise last_exc

    def write_text(self, path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            path.write_text(text, encoding="utf-8")
        return path

    # ---------- event streams ----------
    def write_log(self, event: str, **payload: Any) -> None:
        row = {"ts": utc_now(), "event": event, **{k: _json_safe(v) for k, v in payload.items()}}
        self._append(self.log_path, row)
        self._append(self.application_events_path, row)

    def write_http(self, **payload: Any) -> None:
        self._append(self.http_path, {"ts": utc_now(), **{k: _json_safe(v) for k, v in payload.items()}})

    def write_ui_event(self, event: str, **payload: Any) -> None:
        self._append(self.ui_events_path, {"ts": utc_now(), "event": event, **{k: _json_safe(v) for k, v in payload.items()}})

    def write_runtime_event(self, **payload: Any) -> None:
        self._append(self.runtime_events_path, {"ts": utc_now(), **{k: _json_safe(v) for k, v in payload.items()}})

    def write_error(self, event: str, exc: BaseException, **payload: Any) -> None:
        row = {
            "ts": utc_now(),
            "event": event,
            "error_type": type(exc).__name__,
            "error": str(exc),
            "traceback": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
            **{k: _json_safe(v) for k, v in payload.items()},
        }
        self._append(self.errors_path, row)
        self.write_log("error", source_event=event, error_type=type(exc).__name__, error=str(exc))


    # ---------- resource forensics ----------
    def write_resource_sample(self, payload: dict[str, Any]) -> None:
        self._append(self.resource_samples_path, payload)

    def write_resource_event(self, **payload: Any) -> None:
        self._append(self.resource_events_path, {"ts": utc_now(), **{k: _json_safe(v) for k, v in payload.items()}})

    def write_resource_scope_sample(self, scope_id: str, payload: dict[str, Any]) -> None:
        directory = self.resource_scopes_dir / _slug(scope_id)
        directory.mkdir(parents=True, exist_ok=True)
        self._append(directory / "samples.jsonl", payload)

    def write_resource_summary(self, scope_id: str, payload: dict[str, Any]) -> Path:
        directory = self.resource_scopes_dir / _slug(scope_id)
        return self.write_json(directory / "summary.json", payload)

    # ---------- snapshots / artifacts ----------
    def environment_snapshot(self) -> dict[str, Any]:
        safe_env_names = [
            "AI_TOOL_EFFECTIVENESS_RUN_ID", "AI_TOOL_EFFECTIVENESS_APP_VERSION",
            "AI_TOOL_EFFECTIVENESS_AGENT_HOME", "AI_TOOL_EFFECTIVENESS_RUNTIME_ROOT",
            "AI_TOOL_EFFECTIVENESS_RUN_LOG_DIR", "PYTHONPATH", "PYTHONUNBUFFERED",
        ]
        return {
            "captured_at": utc_now(),
            "python": sys.version,
            "python_executable": sys.executable,
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "os_name": os.name,
            "cwd": os.getcwd(),
            "project_root": str(self.root),
            "managed_home": str(self.home),
            "session_dir": str(self.session_dir),
            "pid": os.getpid(),
            "environment": {name: os.environ.get(name) for name in safe_env_names if os.environ.get(name) is not None},
        }

    def snapshot_system(self, name: str, payload: Any) -> Path:
        return self.write_json(self.system_dir / _slug(name), payload)

    def snapshot_dataset(self, name: str, source_path: Path | None = None, payload: Any | None = None) -> Path | None:
        if source_path is not None and source_path.exists():
            target = self.datasets_dir / _slug(name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with self._lock:
                shutil.copy2(source_path, target)
            return target
        if payload is not None:
            return self.write_json(self.datasets_dir / _slug(name), payload)
        return None

    def append_experiment(self, row: dict[str, Any]) -> None:
        self._append(self.history_path, row)
        experiment_id = str(row.get("experiment_id") or "experiment")
        self.write_json(self.experiments_dir / _slug(experiment_id) / "analysis.json", row)
        self._append(self.experiments_dir / "history.jsonl", row)

    def begin_benchmark(self, benchmark_id: str, configuration: dict[str, Any]) -> Path:
        directory = self.benchmarks_dir / _slug(benchmark_id)
        directory.mkdir(parents=True, exist_ok=True)
        self.write_json(directory / "configuration.json", configuration)
        self._append(self.benchmarks_dir / "history.jsonl", {
            "ts": utc_now(), "event": "benchmark_started", "benchmark_id": benchmark_id, "configuration": configuration,
        })
        return directory

    def log_benchmark_inference(self, benchmark_id: str, index: int, coordinate: dict[str, Any], generation: dict[str, Any]) -> None:
        directory = self.benchmarks_dir / _slug(benchmark_id)
        row = {"ts": utc_now(), "index": index, **coordinate, **generation}
        self._append(directory / "inference.jsonl", row)
        stem = f"{index:03d}-{_slug(str(coordinate.get('task', 'task')))}-{_slug(str(coordinate.get('profile', 'profile')))}"
        raw = str(generation.get("raw_response") or "")
        if raw:
            self.write_text(directory / "raw_responses" / f"{stem}.txt", raw)

    def log_benchmark_trace(self, benchmark_id: str, index: int, row: dict[str, Any]) -> None:
        directory = self.benchmarks_dir / _slug(benchmark_id)
        self._append(directory / "task-traces.jsonl", {"ts": utc_now(), "index": index, **row})
        stem = f"{index:03d}-{_slug(str(row.get('task', 'task')))}-{_slug(str(row.get('profile', 'profile')))}"
        code = str(row.get("generated_code") or "")
        if code:
            self.write_text(directory / "generated_code" / f"{stem}.py", code)
        self.write_json(directory / "task_results" / f"{stem}.json", row)

    def append_ai_benchmark(self, row: dict[str, Any]) -> None:
        self._append(self.ai_history_path, row)
        self.write_json(self.reports_dir / f"{_slug(str(row.get('benchmark_id', 'ai-benchmark')))}.json", row)
        benchmark_id = str(row.get("benchmark_id") or "ai-benchmark")
        directory = self.benchmarks_dir / _slug(benchmark_id)
        self.write_json(directory / "benchmark-full.json", row)
        self.write_json(directory / "summary.json", {
            key: row.get(key) for key in (
                "benchmark_id", "created_at", "data_source", "real_ai", "provider", "model", "backend",
                "requested_transformers_backend", "runtime", "task_count", "profiles", "duration_ms", "groups", "comparison", "claims",
            )
        })
        self.write_json(directory / "statistics.json", {"groups": row.get("groups"), "comparison": row.get("comparison")})
        self.write_json(directory / "failure-taxonomy.json", row.get("failure_taxonomy", {}))
        self.write_json(directory / "runtime.json", row.get("runtime", {}))
        self._append(self.benchmarks_dir / "history.jsonl", {
            "ts": utc_now(), "event": "benchmark_completed", "benchmark_id": benchmark_id,
            "provider": row.get("provider"), "model": row.get("model"), "duration_ms": row.get("duration_ms"),
            "groups": row.get("groups"), "comparison": row.get("comparison"),
        })


    def matrix_dir(self, matrix_run_id: str) -> Path:
        directory = self.matrices_dir / _slug(matrix_run_id)
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def write_matrix(self, matrix_run_id: str, payload: dict[str, Any]) -> Path:
        return self.write_json(self.matrix_dir(matrix_run_id) / "matrix.json", payload)

    def append_matrix_event(self, matrix_run_id: str, event: str, **payload: Any) -> None:
        self._append(self.matrix_dir(matrix_run_id) / "events.jsonl", {"ts": utc_now(), "event": event, **{k: _json_safe(v) for k, v in payload.items()}})

    def write_matrix_cell(self, matrix_run_id: str, ordinal: int, cell_id: str, payload: dict[str, Any]) -> Path:
        return self.write_json(self.matrix_dir(matrix_run_id) / "cells" / f"{ordinal:02d}-{_slug(cell_id)}.json", payload)

    def write_matrix_report(self, matrix_run_id: str, text: str) -> Path:
        return self.write_text(self.matrix_dir(matrix_run_id) / "REPORT.md", text)

    def capacity_dir(self, run_id: str) -> Path:
        directory = self.capacity_labs_dir / _slug(run_id)
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def write_capacity(self, run_id: str, payload: dict[str, Any]) -> Path:
        return self.write_json(self.capacity_dir(run_id) / "capacity.json", payload)

    def append_capacity_event(self, run_id: str, event: str, **payload: Any) -> None:
        self._append(self.capacity_dir(run_id) / "events.jsonl", {"ts": utc_now(), "event": event, **{k: _json_safe(v) for k, v in payload.items()}})

    def write_capacity_target(self, run_id: str, ordinal: int, payload: dict[str, Any]) -> Path:
        name = str(payload.get("target_id") or payload.get("model") or f"target-{ordinal}")
        return self.write_json(self.capacity_dir(run_id) / "targets" / f"{ordinal:02d}-{_slug(name)}.json", payload)

    def write_capacity_report(self, run_id: str, text: str) -> Path:
        return self.write_text(self.capacity_dir(run_id) / "REPORT.md", text)

    def persist_runtime_job(self, job: dict[str, Any]) -> None:
        job_id = _slug(str(job.get("job_id") or "runtime-job"))
        self.write_json(self.runtime_jobs_dir / f"{job_id}.json", job)

    def write_lmstudio_import_event(self, job_id: str, event: str, **payload: Any) -> None:
        """Dedicated forensic stream for verified-GGUF registration/import.

        General runtime/events.jsonl still receives the same high-level lifecycle; this
        per-job stream makes target-PC import stalls diagnosable without searching the
        entire session log.
        """
        path = self.runtime_imports_dir / f"{_slug(job_id)}.jsonl"
        self._append(path, {"ts": utc_now(), "event": event, **{k: _json_safe(v) for k, v in payload.items()}})

    def persist_runtime_command(self, job_id: str, command_no: int, payload: dict[str, Any]) -> None:
        directory = self.runtime_commands_dir / _slug(job_id)
        self.write_json(directory / f"{command_no:03d}.json", payload)
        stdout = str(payload.get("stdout") or "")
        stderr = str(payload.get("stderr") or "")
        if stdout:
            self.write_text(directory / f"{command_no:03d}.stdout.log", stdout)
        if stderr:
            self.write_text(directory / f"{command_no:03d}.stderr.log", stderr)

    def _history(self, path: Path, limit: int) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        out: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        return out[-max(1, min(limit, 200)):][::-1]

    def history(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._history(self.history_path, limit)

    def ai_history(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._history(self.ai_history_path, limit)

    # ---------- diagnostics / handoff ----------
    def logging_status(self) -> dict[str, Any]:
        def line_count(path: Path) -> int:
            if not path.exists():
                return 0
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                return sum(1 for _ in handle)

        benchmark_dirs = [p for p in self.benchmarks_dir.iterdir() if p.is_dir()] if self.benchmarks_dir.exists() else []
        experiment_dirs = [p for p in self.experiments_dir.iterdir() if p.is_dir()] if self.experiments_dir.exists() else []
        matrix_dirs = [p for p in self.matrices_dir.iterdir() if p.is_dir()] if self.matrices_dir.exists() else []
        capacity_dirs = [p for p in self.capacity_labs_dir.iterdir() if p.is_dir()] if self.capacity_labs_dir.exists() else []
        return {
            "checked_at": utc_now(),
            "session_dir": str(self.session_dir),
            "streams": {
                "application_events": line_count(self.application_events_path),
                "http_requests": line_count(self.http_path),
                "ui_events": line_count(self.ui_events_path),
                "runtime_events": line_count(self.runtime_events_path),
                "errors": line_count(self.errors_path),
                "resource_samples": line_count(self.resource_samples_path),
                "resource_events": line_count(self.resource_events_path),
                "benchmarks": len(benchmark_dirs),
                "matrices": len(matrix_dirs),
                "capacity_labs": len(capacity_dirs),
                "experiments": len(experiment_dirs),
            },
            "required_streams_present": all(path.exists() for path in [self.log_path, self.application_events_path, self.http_path, self.ui_events_path, self.runtime_events_path, self.errors_path, self.resource_samples_path, self.resource_events_path]),
            "latest_handoff": self.latest_handoff_info(),
        }

    def _sha256(self, path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def latest_handoff_info(self) -> dict[str, Any] | None:
        files = sorted(self.handoffs_dir.glob("AI_Effectiveness_Handoff_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            return None
        path = files[0]
        return {
            "name": path.name,
            "path": str(path),
            "size_bytes": path.stat().st_size,
            "sha256": self._sha256(path),
            "modified_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
            "download_url": "/api/handoff/latest",
        }

    def build_handoff(self, extra_files: list[tuple[Path, str]] | None = None) -> Path:
        """Create one self-contained handoff archive for the current session.

        ``extra_files`` are copied from managed/project storage using the supplied
        archive-relative paths.  The current session directory is always included.
        """
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        run_id = os.environ.get("AI_TOOL_EFFECTIVENESS_RUN_ID", "standalone")
        archive = self.handoffs_dir / f"AI_Effectiveness_Handoff_{stamp}_{_slug(run_id)[:36]}.zip"

        sources: list[tuple[Path, str]] = []
        for path in sorted(self.session_dir.rglob("*")):
            if path.is_file():
                sources.append((path, f"session/{path.relative_to(self.session_dir).as_posix()}"))
        for source, arcname in extra_files or []:
            if source.exists() and source.is_file():
                sources.append((source, arcname.replace("\\", "/")))

        # De-duplicate archive names while preferring the first/current-session copy.
        unique: dict[str, Path] = {}
        for source, arcname in sources:
            unique.setdefault(arcname, source)

        manifest_files = []
        for arcname, source in sorted(unique.items()):
            manifest_files.append({
                "path": arcname,
                "size_bytes": source.stat().st_size,
                "sha256": self._sha256(source),
            })
        manifest = {
            "format": "AI_EFFECTIVENESS_HANDOFF_V1",
            "created_at": utc_now(),
            "run_id": run_id,
            "version": os.environ.get("AI_TOOL_EFFECTIVENESS_APP_VERSION"),
            "project_root": str(self.root),
            "session_dir": str(self.session_dir),
            "file_count": len(manifest_files),
            "files": manifest_files,
            "note": "This archive is intended to be sufficient for technical analysis without screenshots, except visual/UI-layout defects.",
        }

        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=7) as zf:
            zf.writestr("HANDOFF_MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            for arcname, source in sorted(unique.items()):
                zf.write(source, arcname)
        self.write_log("handoff_built", archive=str(archive), files=len(manifest_files), size_bytes=archive.stat().st_size)
        return archive
