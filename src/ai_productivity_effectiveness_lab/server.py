from __future__ import annotations

import json
import mimetypes
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .application import Application


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler], app: Application):
        super().__init__(address, handler)
        self.app = app


class Handler(BaseHTTPRequestHandler):
    server: Server

    def log_message(self, format: str, *args: object) -> None:
        # Access logging is handled below in structured form. Keeping the default
        # text log as well would only duplicate noise.
        return

    def _begin_request(self) -> None:
        self._req_id = "http-" + uuid.uuid4().hex[:12]
        self._started = time.perf_counter()
        self._response_status = 0
        self._response_size = 0
        self._request_size = int(self.headers.get("Content-Length", "0") or 0)
        self._request_body_summary = None

    def _finish_request(self, error: str | None = None) -> None:
        parsed = urllib.parse.urlparse(self.path)
        self.server.app.repo.write_http(
            request_id=getattr(self, "_req_id", None),
            method=self.command,
            path=parsed.path,
            query=urllib.parse.parse_qs(parsed.query),
            status=getattr(self, "_response_status", 0),
            duration_ms=round((time.perf_counter() - getattr(self, "_started", time.perf_counter())) * 1000, 3),
            request_bytes=getattr(self, "_request_size", 0),
            response_bytes=getattr(self, "_response_size", 0),
            request_body_summary=getattr(self, "_request_body_summary", None),
            client_ip=self.client_address[0] if self.client_address else None,
            user_agent=self.headers.get("User-Agent"),
            referer=self.headers.get("Referer"),
            error=error,
        )

    def _safe_write(self, data: bytes) -> None:
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError) as exc:
            self.server.app.repo.write_log("http_client_disconnect", request_id=getattr(self, "_req_id", None), error=type(exc).__name__)

    def _json(self, payload: object, status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False, indent=2, default=str).encode("utf-8")
        self._response_status = status
        self._response_size = len(data)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self._safe_write(data)

    def _body(self) -> dict:
        size = int(self.headers.get("Content-Length", "0") or 0)
        if size <= 0:
            self._request_body_summary = {"keys": [], "size_bytes": 0}
            return {}
        raw = self.rfile.read(size).decode("utf-8")
        payload = json.loads(raw or "{}")
        if isinstance(payload, dict):
            summary: dict[str, object] = {"keys": sorted(payload.keys()), "size_bytes": size}
            # Useful fields only; never duplicate the imported CSV or secrets into the HTTP log.
            for key in ("provider", "model", "backend", "tasks", "max_new_tokens", "context_length", "ab", "action", "metric", "mode", "iterations"):
                if key in payload:
                    summary[key] = payload.get(key)
            if isinstance(payload.get("params"), dict):
                summary["params_keys"] = sorted(k for k in payload["params"].keys() if k not in {"token", "api_key", "password", "secret"})
            if "csv" in payload:
                summary["csv_chars"] = len(str(payload.get("csv") or ""))
            self._request_body_summary = summary
        return payload

    def _file(self, path: Path, download_name: str | None = None) -> None:
        if not path.exists():
            return self._json({"error": "not_found"}, 404)
        data = path.read_bytes()
        self._response_status = 200
        self._response_size = len(data)
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(str(path))[0] or "application/octet-stream")
        if download_name:
            self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self._safe_write(data)

    def do_GET(self) -> None:
        self._begin_request()
        error = None
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        q = urllib.parse.parse_qs(parsed.query)
        app = self.server.app
        try:
            if path == "/api/health": return self._json(app.health())
            if path == "/api/dashboard": return self._json(app.dashboard())
            if path == "/api/ai/status": return self._json(app.ai_status())
            if path == "/api/ai/tasks": return self._json(app.ai_tasks())
            if path == "/api/ai/history": return self._json(app.ai_history(int(q.get("limit", ["20"])[0])))
            if path == "/api/matrix/3x3/latest": return self._json(app.matrix_latest())
            if path == "/api/capacity/latest": return self._json(app.capacity_latest())
            if path == "/api/local-chat/status": return self._json(app.local_chat_status())
            if path == "/api/local-chat/models": return self._json(app.local_chat_models())
            if path.startswith("/api/capacity/"):
                return self._json(app.capacity_get(path.split("/")[3]))
            if path.startswith("/api/matrix/3x3/"):
                return self._json(app.matrix_get(path.split("/")[4]))
            if path == "/api/runtime/jobs": return self._json(app.runtime_jobs(int(q.get("limit", ["30"])[0])))
            if path == "/api/maturity": return self._json(app.maturity())
            if path == "/api/acceptance": return self._json(app.acceptance())
            if path == "/api/evidence/index": return self._json(app.evidence())
            if path == "/api/logging/status": return self._json(app.logging_status())
            if path == "/api/resources/status": return self._json(app.resource_status())
            if path == "/api/resources/history": return self._json(app.resource_history(int(q.get("limit", ["60"])[0])))
            if path == "/api/handoff/status": return self._json(app.handoff_status())
            if path == "/api/handoff/latest":
                latest = app.repo.latest_handoff_info()
                if not latest: return self._json({"error": "no_handoff_yet"}, 404)
                file_path = Path(latest["path"])
                return self._file(file_path, file_path.name)
            if path.startswith("/evidence/"): return self._evidence(path)
            if path == "/api/dataset/summary": return self._json(app.dashboard()["dataset"])
            if path == "/api/dataset/preview": return self._json(app.dataset_preview(int(q.get("limit", ["40"])[0])))
            if path == "/api/metrics/catalog": return self._json(app.metrics())
            if path == "/api/experiments/history": return self._json(app.history(int(q.get("limit", ["20"])[0])))
            if path == "/api/segment": return self._json(app.segment(q.get("metric", ["cycle_time_minutes"])[0], q.get("by", ["complexity"])[0]))
            if path == "/api/bias": return self._json(app.bias())
            if path == "/api/monitoring": return self._json(app.monitoring())
            if path == "/api/yql/catalog": return self._json(app.yql_catalog())
            if path == "/api/yql/read": return self._json(app.yql_read(q.get("name", [""])[0]))
            if path == "/api/export/report":
                report = app.export_report(); return self._file(report, report.name)
            return self._static(path)
        except KeyError as exc:
            error = f"KeyError:{exc}"; return self._json({"error": "not_found", "detail": str(exc)}, 404)
        except ValueError as exc:
            error = f"ValueError:{exc}"; return self._json({"error": "bad_request", "detail": str(exc)}, 400)
        except Exception as exc:
            error = f"{type(exc).__name__}:{exc}"
            app.repo.write_error("http_get_error", exc, request_id=self._req_id, path=path)
            return self._json({"error": type(exc).__name__, "detail": str(exc)}, 500)
        finally:
            self._finish_request(error)

    def do_POST(self) -> None:
        self._begin_request()
        error = None
        app = self.server.app
        path = urllib.parse.urlparse(self.path).path
        try:
            body = self._body()
            if path == "/api/dataset/regenerate": return self._json(app.regenerate(int(body.get("rows", 6000)), int(body.get("seed", 20260814))))
            if path == "/api/dataset/import-human": return self._json(app.import_human_csv(body), 201)
            if path == "/api/ai/benchmark/run": return self._json(app.run_ai_benchmark(body), 201)
            if path == "/api/matrix/3x3": return self._json(app.matrix_start(body), 202)
            if path == "/api/capacity": return self._json(app.capacity_start(body), 202)
            if path == "/api/local-chat/model/start": return self._json(app.local_chat_start(body), 202)
            if path == "/api/local-chat/model/stop": return self._json(app.local_chat_stop(), 202)
            if path == "/api/local-chat/clear": return self._json(app.local_chat_clear(), 200)
            if path == "/api/local-chat/send": return self._json(app.local_chat_send(body), 200)
            if path.startswith("/api/capacity/") and path.endswith("/pause"):
                return self._json(app.capacity_pause(path.split("/")[3]), 202)
            if path.startswith("/api/capacity/") and path.endswith("/resume"):
                return self._json(app.capacity_resume(path.split("/")[3]), 202)
            if path.startswith("/api/capacity/") and path.endswith("/stop"):
                return self._json(app.capacity_stop(path.split("/")[3]), 202)
            if path.startswith("/api/matrix/3x3/") and path.endswith("/stop"):
                return self._json(app.matrix_stop(path.split("/")[4]), 202)
            if path == "/api/runtime/action": return self._json(app.runtime_action(body), 202)
            if path == "/api/resources/cleanup": return self._json(app.resource_cleanup(), 200)
            if path == "/api/experiments/run": return self._json(app.run_experiment(body), 201)
            if path == "/api/power": return self._json(app.power(body))
            if path == "/api/yql/analyze": return self._json(app.yql_analyze(body))
            if path == "/api/ui/event": return self._json(app.ui_event(body), 202)
            if path == "/api/handoff/build": return self._json(app.build_handoff(), 201)
            if path == "/api/system/shutdown":
                app.repo.write_log("shutdown_requested", request_id=self._req_id)
                self._json({"status": "stopping"})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            return self._json({"error": "not_found"}, 404)
        except KeyError as exc:
            error = f"KeyError:{exc}"; return self._json({"error": "not_found", "detail": str(exc)}, 404)
        except ValueError as exc:
            error = f"ValueError:{exc}"; return self._json({"error": "bad_request", "detail": str(exc)}, 400)
        except Exception as exc:
            error = f"{type(exc).__name__}:{exc}"
            app.repo.write_error("http_post_error", exc, request_id=self._req_id, path=path)
            return self._json({"error": type(exc).__name__, "detail": str(exc)}, 500)
        finally:
            self._finish_request(error)

    def _evidence(self, path: str) -> None:
        root = (self.server.app.root / "evidence").resolve()
        rel = urllib.parse.unquote(path[len("/evidence/"):])
        target = (root / rel).resolve()
        if root not in target.parents and target != root:
            return self._json({"error": "forbidden"}, 403)
        if not target.exists() or not target.is_file():
            return self._json({"error": "not_found"}, 404)
        return self._file(target)

    def _static(self, path: str) -> None:
        root = self.server.app.root / "ui"
        rel = "index.html" if path in {"", "/"} else path.lstrip("/")
        target = (root / rel).resolve()
        if root.resolve() not in target.parents and target != root.resolve():
            return self._json({"error": "forbidden"}, 403)
        if not target.exists() or not target.is_file():
            return self._json({"error": "not_found"}, 404)
        data = target.read_bytes()
        self._response_status = 200
        self._response_size = len(data)
        self.send_response(200)
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.suffix in {".html", ".js", ".css"}:
            content_type += "; charset=utf-8"
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self._safe_write(data)


def serve(root: Path, host: str = "127.0.0.1", port: int = 8151) -> None:
    app = Application(root)
    server = Server((host, port), Handler, app)
    app.repo.write_log("server_started", host=host, port=server.server_address[1], pid=app.health()["pid"])
    print(f"{app.health()['name']} v{app.health()['version']} -> http://{host}:{server.server_address[1]}", flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        app.repo.write_log("server_keyboard_interrupt")
    finally:
        try:
            app.local_chat.shutdown_cleanup()
        except Exception as exc:
            app.repo.write_error("server_shutdown_local_chat_cleanup_failed", exc)
        try:
            app.resource_supervisor.release_all(reason="server_shutdown")
        except Exception as exc:
            app.repo.write_error("server_shutdown_resource_cleanup_failed", exc)
        try:
            app.resource_supervisor.close()
        except Exception:
            pass
        app.repo.write_log("server_stopped", pid=app.health()["pid"])
        server.server_close()
