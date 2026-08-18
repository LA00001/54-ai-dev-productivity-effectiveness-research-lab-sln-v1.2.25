from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _http_json(url: str, payload: dict[str, Any] | None = None, timeout: float = 2.0) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        raw = response.read()
    return json.loads(raw.decode("utf-8"))


def _find_lms() -> str | None:
    direct = shutil.which("lms") or shutil.which("lms.exe") or shutil.which("lms.cmd")
    if direct:
        return direct
    home = Path(os.environ.get("USERPROFILE") or str(Path.home()))
    for candidate in (
        home / ".lmstudio" / "bin" / "lms.exe",
        home / ".lmstudio" / "bin" / "lms.cmd",
        home / ".lmstudio" / "bin" / "lms",
    ):
        if candidate.is_file():
            return str(candidate)
    return None


DEFAULT_POLICY: dict[str, Any] = {
    "schema": "resource-policy-v1",
    "idle_sample_seconds": 15.0,
    "active_sample_seconds": 3.0,
    "ram_warning_percent": 95.0,
    # v1.2.21: RAM/pagefile pressure is TELEMETRY ONLY.  Do not block or abort
    # Capacity/benchmark work at an arbitrary 512 MB or 95% threshold.  Windows
    # remains the final memory manager; the lab records pressure and lets the
    # actual model/runtime succeed or fail on its own.
    "ram_blocking_enabled": False,
    "ram_min_available_mb": 0,
    "pagefile_blocking_enabled": False,
    "pagefile_min_free_mb": 0,
    "pagefile_critical_free_mb": 0,
    "disk_telemetry_warning_gb": 5.0,
    "cpu_temperature_warning_c": 90.0,
    "cpu_temperature_critical_c": 97.0,
    "gpu_temperature_warning_c": 85.0,
    "gpu_temperature_critical_c": 92.0,
    "generic_temperature_critical_c": 98.0,
    "critical_consecutive_samples": 2,
    "cleanup_wait_seconds": 20.0,
    "provider_prepare_wait_seconds": 45.0,
    "auto_abort_on_critical": True,
    "lmstudio_keep_server_hot": True,
    "lmstudio_stop_server_between_rows": False,
    "lmstudio_final_process_escalation": False,
    "lmstudio_keepalive_seconds": 20.0,
    "transformers_generation_timeout_seconds": 120.0,
    "notes": [
        "Temperature limits are conservative project guardrails, not hardware specifications.",
        "If a trustworthy temperature sensor is unavailable, temperature is logged as UNAVAILABLE and no temperature-based decision is fabricated.",
        "Modern hardware/firmware remains the final thermal-protection layer; this supervisor is an additional software guardrail, not a guarantee against hardware failure.",
    ],
}


@dataclass
class ScopeState:
    scope_id: str
    kind: str
    started_at: str
    tags: dict[str, Any]
    stage: str = "starting"
    abort_reason: str | None = None
    critical_streak: int = 0
    samples: int = 0
    peaks: dict[str, float] | None = None
    baseline: dict[str, float] | None = None
    observations: dict[str, Any] | None = None


class ResourceSupervisor:
    """Always-on host telemetry + bounded AI-runtime cleanup.

    The supervisor has two roles:
    1) Forensics: emit host/process/resource snapshots continuously into the session log.
    2) Guardrail: preflight workloads, isolate providers, and release model/runtime memory after tests.

    It deliberately never invents sensor values. Missing/unsupported telemetry is explicit.
    """

    RELATED_PATTERN = "python|ollama|lmstudio|llama|llmster|torch|transformers"
    LMSTUDIO_ESCALATION_ALLOWLIST = {
        "llama-server.exe", "llama-server", "llmster.exe", "llmster",
        "lmstudio_service.exe", "lmstudio-service.exe", "lmstudio_service", "lmstudio-service",
    }

    def __init__(self, root: Path, repo: Any):
        self.root = root
        self.repo = repo
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._scopes: dict[str, ScopeState] = {}
        self._latest: dict[str, Any] = {}
        self._recent: list[dict[str, Any]] = []
        self._runtime_control = None
        self._lmstudio_last_keepalive = 0.0
        self._lmstudio_heal_lock = threading.Lock()
        self._lmstudio_heal_active = False
        self.policy_path = self.repo.data_dir / "resource-policy.json"
        self.policy = self._load_policy()
        self._thread = threading.Thread(target=self._sampler_loop, daemon=True, name="resource-supervisor")
        self._thread.start()
        self.repo.write_resource_event(event="resource_supervisor_started", policy=self.policy)
        if os.name == "nt" and bool(self.policy.get("lmstudio_keep_server_hot", True)):
            threading.Thread(target=self._recover_lmstudio_keepalive, kwargs={"reason": "startup"}, daemon=True, name="lmstudio-hot-startup").start()

    def attach_runtime_control(self, manager: Any) -> None:
        self._runtime_control = manager

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)
        try:
            self.repo.write_resource_event(event="resource_supervisor_stopped")
        except Exception:
            pass

    def _load_policy(self) -> dict[str, Any]:
        project_policy = self.root / "data" / "resource_policy.json"
        user_policy = self.policy_path
        policy = dict(DEFAULT_POLICY)
        for path in (project_policy, user_policy):
            try:
                if path.exists():
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(payload, dict):
                        policy.update(payload)
            except Exception as exc:
                try:
                    self.repo.write_error("resource_policy_load_failed", exc, path=str(path))
                except Exception:
                    pass
        # Migrate away legacy blocking resource gates even when an old LocalAppData
        # policy file survives an upgrade.  Disk percentage is telemetry-only since
        # v1.2.18.  v1.2.21 also removes arbitrary RAM/pagefile stop thresholds:
        # no more 512 MB / 95% preflight aborts.
        policy.pop("disk_min_free_percent", None)
        policy.pop("disk_min_free_gb", None)
        policy["ram_blocking_enabled"] = False
        policy.pop("ram_critical_percent", None)
        policy["ram_min_available_mb"] = 0
        policy["pagefile_blocking_enabled"] = False
        policy["pagefile_min_free_mb"] = 0
        policy["pagefile_critical_free_mb"] = 0
        try:
            self.repo.write_json(user_policy, policy)
        except Exception:
            pass
        return policy

    # ----------------- scope lifecycle -----------------
    def begin_scope(self, kind: str, scope_id: str | None = None, **tags: Any) -> str:
        scope_id = scope_id or f"resource-{uuid.uuid4().hex[:12]}"
        with self._lock:
            self._scopes[scope_id] = ScopeState(scope_id, kind, utc_now(), dict(tags))
        self.repo.write_resource_event(event="scope_started", scope_id=scope_id, kind=kind, tags=tags)
        baseline_sample = self.snapshot(reason="scope_started", scope_id=scope_id, force=True)
        with self._lock:
            state = self._scopes.get(scope_id)
            if state:
                state.baseline = self._scope_metrics(baseline_sample, state.tags)
                state.observations = {}
        return scope_id

    def stage(self, scope_id: str, stage: str, **payload: Any) -> None:
        with self._lock:
            state = self._scopes.get(scope_id)
            if state:
                state.stage = stage
        self.repo.write_resource_event(event="scope_stage", scope_id=scope_id, stage=stage, **payload)
        self.snapshot(reason="stage:" + stage, scope_id=scope_id, force=True)

    def end_scope(self, scope_id: str, status: str, **payload: Any) -> dict[str, Any]:
        sample = self.snapshot(reason="scope_ended", scope_id=scope_id, force=True)
        with self._lock:
            state = self._scopes.pop(scope_id, None)
        summary = {
            "scope_id": scope_id,
            "kind": state.kind if state else None,
            "started_at": state.started_at if state else None,
            "completed_at": utc_now(),
            "status": status,
            "abort_reason": state.abort_reason if state else None,
            "sample_count": state.samples if state else 0,
            "peaks": dict(state.peaks or {}) if state else {},
            "baseline": dict(state.baseline or {}) if state else {},
            "peak_delta": self._peak_delta(dict(state.baseline or {}) if state else {}, dict(state.peaks or {}) if state else {}),
            "observations": json.loads(json.dumps(state.observations or {}, ensure_ascii=False, default=str)) if state else {},
            "last_snapshot": sample,
            **payload,
        }
        self.repo.write_resource_summary(scope_id, summary)
        self.repo.write_resource_event(event="scope_ended", **summary)
        return summary

    def should_abort(self, scope_id: str) -> str | None:
        with self._lock:
            state = self._scopes.get(scope_id)
            return state.abort_reason if state else None

    # ----------------- sampling -----------------
    def latest(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._latest, ensure_ascii=False, default=str)) if self._latest else self.snapshot(reason="api_latest", force=True)

    def recent(self, limit: int = 60) -> list[dict[str, Any]]:
        with self._lock:
            return json.loads(json.dumps(self._recent[-max(1, min(limit, 600)):], ensure_ascii=False, default=str))

    def status(self) -> dict[str, Any]:
        with self._lock:
            scopes = [
                {"scope_id": s.scope_id, "kind": s.kind, "started_at": s.started_at, "stage": s.stage, "abort_reason": s.abort_reason, "tags": s.tags}
                for s in self._scopes.values()
            ]
        return {
            "checked_at": utc_now(),
            "policy": self.policy,
            "active_scopes": scopes,
            "latest": self.latest(),
            "paths": {
                "samples": str(self.repo.resource_samples_path),
                "events": str(self.repo.resource_events_path),
                "scopes": str(self.repo.resource_scopes_dir),
            },
        }

    def _sampler_loop(self) -> None:
        while not self._stop.is_set():
            try:
                with self._lock:
                    active = list(self._scopes)
                sample = self.snapshot(reason="active_tick" if active else "idle_tick", scope_id=active[0] if len(active) == 1 else None)
                self._lmstudio_keepalive_tick()
                if active and len(active) > 1:
                    # Mirror the one host snapshot into every concurrent logical scope
                    # (for example release-matrix + nested benchmark) for forensics.
                    for active_scope_id in active:
                        scoped = dict(sample)
                        scoped['scope_id'] = active_scope_id
                        scoped['shared_active_tick'] = True
                        self.repo.write_resource_scope_sample(active_scope_id, scoped)
                if active:
                    evaluation = sample.get("safety") or {}
                    criticals = evaluation.get("critical") or []
                    for scope_id in active:
                        with self._lock:
                            state = self._scopes.get(scope_id)
                            if not state:
                                continue
                            state.samples += 1
                            state.peaks = self._merge_peaks(state.peaks or {}, sample, state.tags)
                            state.observations = self._merge_observations(state.observations or {}, sample, state.tags)
                            state.critical_streak = state.critical_streak + 1 if criticals else 0
                            if (
                                criticals
                                and bool(self.policy.get("auto_abort_on_critical", True))
                                and state.critical_streak >= int(self.policy.get("critical_consecutive_samples", 2))
                                and not state.abort_reason
                            ):
                                state.abort_reason = "; ".join(criticals)
                                self.repo.write_resource_event(
                                    event="safety_abort_requested", scope_id=scope_id,
                                    reason=state.abort_reason, snapshot_id=sample.get("sample_id"),
                                )
                                threading.Thread(target=self.release_all, kwargs={"reason": "critical_resource_guard"}, daemon=True).start()
                interval = float(self.policy.get("active_sample_seconds" if active else "idle_sample_seconds", 3.0 if active else 15.0))
            except Exception as exc:
                try:
                    self.repo.write_error("resource_sampler_failed", exc)
                except Exception:
                    pass
                interval = 10.0
            self._stop.wait(max(1.0, interval))

    def snapshot(self, reason: str, scope_id: str | None = None, force: bool = False) -> dict[str, Any]:
        del force
        sample = self._capture_windows() if os.name == "nt" else self._capture_generic()
        sample.update({
            "sample_id": "rs-" + uuid.uuid4().hex[:12],
            "captured_at": utc_now(),
            "reason": reason,
            "scope_id": scope_id,
        })
        sample["safety"] = self._evaluate_safety(sample)
        with self._lock:
            self._latest = sample
            self._recent.append(sample)
            self._recent = self._recent[-600:]
            # Forced stage/end snapshots are evidence too. v1.2.15 only merged
            # periodic sampler ticks into scope peaks/observations, so a short-lived
            # llama-server could appear in raw logs but vanish from the Capacity card.
            if scope_id:
                state = self._scopes.get(scope_id)
                if state:
                    state.peaks = self._merge_peaks(state.peaks or {}, sample, state.tags)
                    state.observations = self._merge_observations(state.observations or {}, sample, state.tags)
        self.repo.write_resource_sample(sample)
        if scope_id:
            self.repo.write_resource_scope_sample(scope_id, sample)
        return sample

    def _capture_generic(self) -> dict[str, Any]:
        disk = shutil.disk_usage(self.root)
        memory: dict[str, Any] = {"source": "generic", "total_bytes": None, "available_bytes": None, "used_percent": None}
        if hasattr(os, "sysconf"):
            try:
                page = os.sysconf("SC_PAGE_SIZE")
                total = page * os.sysconf("SC_PHYS_PAGES")
                avail = page * os.sysconf("SC_AVPHYS_PAGES")
                memory.update(total_bytes=total, available_bytes=avail, used_percent=round((1 - avail / total) * 100, 2) if total else None)
            except Exception:
                pass
        return {
            "platform": platform.platform(),
            "system": {
                "cpu": {"source": "generic", "load_average": list(os.getloadavg()) if hasattr(os, "getloadavg") else []},
                "memory": memory,
                "disk": {"project_volume_total_bytes": disk.total, "project_volume_used_bytes": disk.used, "project_volume_free_bytes": disk.free, "io": {"available": False}},
                "network": {"available": False, "attribution": "UNAVAILABLE"},
                "gpu": {"available": False, "controllers": [], "processes": [], "note": "Windows GPU counters are collected on target Windows."},
                "thermal": {"available": False, "sensors": [], "source": "UNAVAILABLE"},
            },
            "related_processes": [],
        }

    def _capture_windows(self) -> dict[str, Any]:
        powershell = shutil.which("powershell.exe") or shutil.which("powershell")
        if not powershell:
            return {"platform": platform.platform(), "system": {"thermal": {"available": False, "source": "powershell_not_found", "sensors": []}}, "related_processes": [], "probe_error": "powershell_not_found"}
        script = r'''
$ErrorActionPreference='SilentlyContinue'
$os=Get-CimInstance Win32_OperatingSystem
$cpuRows=@(Get-CimInstance Win32_Processor)
$cpu=[math]::Round(($cpuRows | Measure-Object LoadPercentage -Average).Average,1)
$logical=($cpuRows | Measure-Object NumberOfLogicalProcessors -Sum).Sum
$disks=@(Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3" | ForEach-Object {[pscustomobject]@{drive=$_.DeviceID;size_bytes=[long]$_.Size;free_bytes=[long]$_.FreeSpace}})
$diskPerf=Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk | Where-Object {$_.Name -eq '_Total'} | Select-Object -First 1
$netPerf=@(Get-CimInstance Win32_PerfFormattedData_Tcpip_NetworkInterface | ForEach-Object {[pscustomobject]@{name=$_.Name;bytes_per_sec=[long]$_.BytesTotalPersec;received_per_sec=[long]$_.BytesReceivedPersec;sent_per_sec=[long]$_.BytesSentPersec}})
$gpuControllers=@(Get-CimInstance Win32_VideoController | ForEach-Object {[pscustomobject]@{name=$_.Name;adapter_ram_bytes=[long]$_.AdapterRAM;driver=$_.DriverVersion;status=$_.Status}})
$related=@(Get-CimInstance Win32_Process | Where-Object {$_.Name -match 'python|ollama|lmstudio|llama|llmster|torch|transformers'} | ForEach-Object {[pscustomobject]@{name=$_.Name;pid=[int]$_.ProcessId;parent_pid=[int]$_.ParentProcessId;working_set_bytes=[long]$_.WorkingSetSize;read_bytes=[long]$_.ReadTransferCount;write_bytes=[long]$_.WriteTransferCount;command_line=$_.CommandLine;executable=$_.ExecutablePath}})
$pids=@($related | ForEach-Object {$_.pid})
$procPerf=@(Get-CimInstance Win32_PerfFormattedData_PerfProc_Process | Where-Object {$pids -contains [int]$_.IDProcess} | ForEach-Object {[pscustomobject]@{pid=[int]$_.IDProcess;cpu_percent=[double]$_.PercentProcessorTime;private_working_set_bytes=[long]$_.WorkingSetPrivate;io_read_bytes_per_sec=[long]$_.IOReadBytesPersec;io_write_bytes_per_sec=[long]$_.IOWriteBytesPersec}})
$tcp=@();try {$tcp=@(Get-NetTCPConnection | Where-Object {$pids -contains [int]$_.OwningProcess} | ForEach-Object {[pscustomobject]@{pid=[int]$_.OwningProcess;state=$_.State;local_address=$_.LocalAddress;local_port=[int]$_.LocalPort;remote_address=$_.RemoteAddress;remote_port=[int]$_.RemotePort}})} catch {}
$gpuEngine=@()
try {$gpuEngine=@((Get-Counter '\GPU Engine(*)\Utilization Percentage' -MaxSamples 1).CounterSamples | ForEach-Object {if($_.InstanceName -match 'pid_(\d+)_'){[pscustomobject]@{pid=[int]$matches[1];instance=$_.InstanceName;utilization=[double]$_.CookedValue}}})} catch {}
$gpuMem=@()
try {
  $ded=@((Get-Counter '\GPU Process Memory(*)\Dedicated Usage' -MaxSamples 1).CounterSamples)
  $shr=@((Get-Counter '\GPU Process Memory(*)\Shared Usage' -MaxSamples 1).CounterSamples)
  $map=@{}
  foreach($s in $ded){if($s.InstanceName -match 'pid_(\d+)'){ $procId=[int]$matches[1]; if(-not $map.ContainsKey($procId)){$map[$procId]=[ordered]@{pid=$procId;dedicated_bytes=0L;shared_bytes=0L}}; $map[$procId].dedicated_bytes=[long]$s.CookedValue }}
  foreach($s in $shr){if($s.InstanceName -match 'pid_(\d+)'){ $procId=[int]$matches[1]; if(-not $map.ContainsKey($procId)){$map[$procId]=[ordered]@{pid=$procId;dedicated_bytes=0L;shared_bytes=0L}}; $map[$procId].shared_bytes=[long]$s.CookedValue }}
  $gpuMem=@($map.Values | ForEach-Object {[pscustomobject]$_})
} catch {}
$thermal=@();$thermalSource='UNAVAILABLE'
try {$thermal=@(Get-CimInstance -Namespace root/LibreHardwareMonitor -Class Sensor | Where-Object {$_.SensorType -in @('Temperature','Power','Fan')} | ForEach-Object {[pscustomobject]@{name=$_.Name;hardware=$_.Parent;sensor_type=$_.SensorType;value=[double]$_.Value;min=[double]$_.Min;max=[double]$_.Max}}); if($thermal.Count -gt 0){$thermalSource='LibreHardwareMonitor'}} catch {}
if($thermal.Count -eq 0){try {$thermal=@(Get-CimInstance -Namespace root/OpenHardwareMonitor -Class Sensor | Where-Object {$_.SensorType -in @('Temperature','Power','Fan')} | ForEach-Object {[pscustomobject]@{name=$_.Name;hardware=$_.Parent;sensor_type=$_.SensorType;value=[double]$_.Value;min=[double]$_.Min;max=[double]$_.Max}}); if($thermal.Count -gt 0){$thermalSource='OpenHardwareMonitor'}} catch {}}
if($thermal.Count -eq 0){try {$thermal=@(Get-CimInstance -Namespace root/wmi -Class MSAcpi_ThermalZoneTemperature | ForEach-Object {[pscustomobject]@{name=$_.InstanceName;hardware='ACPI';sensor_type='Temperature';value=[math]::Round(($_.CurrentTemperature/10.0)-273.15,1);min=$null;max=$null}} | Where-Object {$_.value -gt -50 -and $_.value -lt 150}); if($thermal.Count -gt 0){$thermalSource='ACPI_ThermalZone'}} catch {}}
[pscustomobject]@{
 cpu=[pscustomobject]@{percent=$cpu;logical_processors=[int]$logical}
 memory=[pscustomobject]@{total_bytes=[long]$os.TotalVisibleMemorySize*1024;available_bytes=[long]$os.FreePhysicalMemory*1024;pagefile_total_bytes=[long]$os.SizeStoredInPagingFiles*1024;pagefile_free_bytes=[long]$os.FreeSpaceInPagingFiles*1024}
 disks=$disks
 disk_io=[pscustomobject]@{bytes_per_sec=[long]$diskPerf.DiskBytesPersec;read_bytes_per_sec=[long]$diskPerf.DiskReadBytesPersec;write_bytes_per_sec=[long]$diskPerf.DiskWriteBytesPersec;queue=[double]$diskPerf.AvgDiskQueueLength}
 network_rate=$netPerf
 gpu=[pscustomobject]@{controllers=$gpuControllers;engine=$gpuEngine;process_memory=$gpuMem}
 thermal=[pscustomobject]@{source=$thermalSource;sensors=$thermal}
 process_perf=$procPerf
 tcp_connections=$tcp
 related_processes=$related
} | ConvertTo-Json -Depth 8 -Compress
'''
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25,
                creationflags=flags,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                raise RuntimeError((proc.stderr or f"powershell_exit_{proc.returncode}")[-1200:])
            raw = json.loads(proc.stdout.strip())
        except Exception as exc:
            return {
                "platform": platform.platform(),
                "system": {"thermal": {"available": False, "source": "probe_failed", "sensors": []}},
                "related_processes": [],
                "probe_error": f"{type(exc).__name__}: {exc}",
            }

        mem = raw.get("memory") or {}
        total = float(mem.get("total_bytes") or 0)
        avail = float(mem.get("available_bytes") or 0)
        mem["used_percent"] = round((1 - avail / total) * 100, 2) if total else None
        mem["available_mb"] = round(avail / 1024 / 1024, 1) if avail else 0.0
        pf_free = float(mem.get("pagefile_free_bytes") or 0)
        mem["pagefile_free_mb"] = round(pf_free / 1024 / 1024, 1) if pf_free else 0.0

        gpu = raw.get("gpu") or {}
        engines = gpu.get("engine") or []
        if isinstance(engines, dict):
            engines = [engines]
        memrows = gpu.get("process_memory") or []
        if isinstance(memrows, dict):
            memrows = [memrows]
        proc_gpu: dict[int, dict[str, Any]] = {}
        max_total = 0.0
        for row in engines:
            try:
                pid = int(row.get("pid"))
                util = max(0.0, float(row.get("utilization") or 0))
            except Exception:
                continue
            max_total = max(max_total, util)
            entry = proc_gpu.setdefault(pid, {"pid": pid, "max_engine_percent": 0.0, "dedicated_bytes": 0, "shared_bytes": 0})
            entry["max_engine_percent"] = max(float(entry["max_engine_percent"]), util)
        for row in memrows:
            try:
                pid = int(row.get("pid"))
            except Exception:
                continue
            entry = proc_gpu.setdefault(pid, {"pid": pid, "max_engine_percent": 0.0, "dedicated_bytes": 0, "shared_bytes": 0})
            entry["dedicated_bytes"] = int(row.get("dedicated_bytes") or 0)
            entry["shared_bytes"] = int(row.get("shared_bytes") or 0)
        gpu["max_engine_percent"] = round(max_total, 2)
        gpu["processes"] = list(proc_gpu.values())
        gpu["available"] = bool(gpu.get("controllers"))

        process_perf = raw.get("process_perf") or []
        if isinstance(process_perf, dict):
            process_perf = [process_perf]
        perf_by_pid = {int(r.get("pid")): r for r in process_perf if r.get("pid") is not None}
        related = raw.get("related_processes") or []
        if isinstance(related, dict):
            related = [related]
        tcp = raw.get("tcp_connections") or []
        if isinstance(tcp, dict):
            tcp = [tcp]
        tcp_by_pid: dict[int, list[dict[str, Any]]] = {}
        for conn in tcp:
            try: tcp_by_pid.setdefault(int(conn.get("pid")), []).append(conn)
            except Exception: pass
        gpu_by_pid = {int(r.get('pid')): r for r in gpu.get('processes') or [] if r.get('pid') is not None}
        for row in related:
            try: pid = int(row.get("pid"))
            except Exception: continue
            row.update(perf_by_pid.get(pid) or {})
            row["tcp_connections"] = tcp_by_pid.get(pid, [])
            grow = gpu_by_pid.get(pid) or {}
            row['gpu_engine_percent'] = float(grow.get('max_engine_percent') or 0)
            row['gpu_dedicated_bytes'] = int(grow.get('dedicated_bytes') or 0)
            row['gpu_shared_bytes'] = int(grow.get('shared_bytes') or 0)
            row['resource_owner'] = self._classify_process(row)
            row['command_line'] = self._redact_command_line(row.get('command_line'))

        owner_map: dict[str, dict[str, Any]] = {}
        for row in related:
            owner = str(row.get('resource_owner') or 'other')
            agg = owner_map.setdefault(owner, {
                'owner': owner, 'process_count': 0, 'pids': [], 'cpu_percent': 0.0,
                'ram_bytes': 0, 'disk_read_bytes_per_sec': 0, 'disk_write_bytes_per_sec': 0,
                'gpu_engine_percent': 0.0, 'gpu_dedicated_bytes': 0, 'gpu_shared_bytes': 0,
                'tcp_connections': 0,
            })
            agg['process_count'] += 1
            agg['pids'].append(row.get('pid'))
            agg['cpu_percent'] += float(row.get('cpu_percent') or 0)
            agg['ram_bytes'] += int(row.get('working_set_bytes') or 0)
            agg['disk_read_bytes_per_sec'] += int(row.get('io_read_bytes_per_sec') or 0)
            agg['disk_write_bytes_per_sec'] += int(row.get('io_write_bytes_per_sec') or 0)
            agg['gpu_engine_percent'] = max(float(agg['gpu_engine_percent']), float(row.get('gpu_engine_percent') or 0))
            agg['gpu_dedicated_bytes'] += int(row.get('gpu_dedicated_bytes') or 0)
            agg['gpu_shared_bytes'] += int(row.get('gpu_shared_bytes') or 0)
            agg['tcp_connections'] += len(row.get('tcp_connections') or [])
        resource_owners = sorted(owner_map.values(), key=lambda x: (x['ram_bytes'] + x['gpu_dedicated_bytes'] + x['gpu_shared_bytes']), reverse=True)

        thermal_raw = raw.get("thermal") or {}
        sensors = thermal_raw.get("sensors") or []
        if isinstance(sensors, dict):
            sensors = [sensors]
        temps = [float(s.get("value")) for s in sensors if s.get("sensor_type") == "Temperature" and isinstance(s.get("value"), (int, float))]
        thermal = {
            "source": thermal_raw.get("source") or "UNAVAILABLE",
            "available": bool(temps),
            "sensors": sensors,
            "max_celsius": max(temps) if temps else None,
        }
        return {
            "platform": platform.platform(),
            "system": {
                "cpu": raw.get("cpu") or {},
                "memory": mem,
                "disk": {"volumes": raw.get("disks") or [], "io": raw.get("disk_io") or {}},
                "network": {"adapters": raw.get("network_rate") or [], "attribution": "HOST_TOTAL"},
                "gpu": gpu,
                "thermal": thermal,
            },
            "related_processes": related,
            "resource_owners": resource_owners,
            "attribution_notes": {
                "cpu_ram_disk_gpu": "PID-attributed where Windows performance counters expose it",
                "network": "TCP ownership is PID-attributed; byte-rate is host/adapter total because a reliable generic per-process byte counter is not used here",
                "temperature_power_fan": "Sensor values are recorded only when LibreHardwareMonitor/OpenHardwareMonitor/ACPI exposes them; unavailable values remain UNAVAILABLE",
            },
        }

    @staticmethod
    def _redact_command_line(value: Any) -> str:
        """Keep forensic process attribution without persisting obvious credentials."""
        text = str(value or "")
        if not text:
            return text
        # CLI secrets: --token X, --api-key=X, --password X, --secret X, bearer/auth variants.
        text = re.sub(r'(?i)(--?(?:api[-_]?key|token|access[-_]?token|password|passwd|secret|auth|authorization|bearer)\s*(?:=|:)\s*)([^\s"\']+)', r'\1<REDACTED>', text)
        text = re.sub(r'(?i)(--?(?:api[-_]?key|token|access[-_]?token|password|passwd|secret|auth|authorization|bearer)\s+)(["\']?)[^\s"\']+\2', r'\1<REDACTED>', text)
        # Environment-style assignments that sometimes appear in launch command lines.
        text = re.sub(r'(?i)\b([A-Z0-9_]*(?:API_KEY|TOKEN|PASSWORD|PASSWD|SECRET|AUTH)[A-Z0-9_]*\s*=\s*)([^\s;]+)', r'\1<REDACTED>', text)
        return text

    @staticmethod
    def _classify_process(row: dict[str, Any]) -> str:
        text = (str(row.get('name') or '') + ' ' + str(row.get('command_line') or '')).lower()
        if 'model_worker.py' in text and ('local-transformers-hot-server' in text or '52-local-transformers-hot-server' in text):
            return 'local_transformers_hot_worker'
        if 'start_server.py' in text and ('local-transformers-hot-server' in text or '52-local-transformers-hot-server' in text):
            return 'local_transformers_hot_controller'
        if 'transformers_worker.py' in text:
            return 'legacy_local_transformers_worker'
        if 'ollama' in text:
            return 'ollama'
        if 'llama-server' in text:
            return 'lmstudio_llama_server'
        if 'llmster' in text or 'lmstudio_service' in text or 'lmstudio-service' in text:
            return 'lmstudio_service'
        if 'lm studio' in text or 'lmstudio' in text:
            return 'lmstudio_gui_or_service'
        if 'python' in text:
            return 'python_other'
        return 'other'

    def _protected_drives(self) -> set[str]:
        """Return only volumes that can affect this project's workloads.

        Windows often exposes small recovery/OEM volumes (for example D:) that have
        little free space by design. They remain visible in forensic telemetry, but
        must not block AI workloads unless the project/runtime/cache actually lives
        on that volume.
        """
        candidates: list[Path] = [
            self.root, self.repo.home, self.repo.session_dir, self.repo.data_dir,
            Path.home() / '.cache' / 'huggingface', Path(os.environ.get('TEMP') or os.environ.get('TMP') or str(Path.home())),
        ]
        for env_name in ('HF_HOME', 'HUGGINGFACE_HUB_CACHE', 'TRANSFORMERS_CACHE', 'OLLAMA_MODELS', 'AI_TOOL_EFFECTIVENESS_AI_PYTHON'):
            value = (os.environ.get(env_name) or '').strip()
            if value:
                candidates.append(Path(value))
        drives: set[str] = set()
        for path in candidates:
            try:
                drive = (path.drive or '').upper()
            except Exception:
                drive = ''
            if drive:
                drives.add(drive)
        return drives

    def _evaluate_safety(self, sample: dict[str, Any]) -> dict[str, Any]:
        warnings: list[str] = []
        critical: list[str] = []
        informational: list[str] = []
        sysrow = sample.get("system") or {}
        memory = sysrow.get("memory") or {}
        used = memory.get("used_percent")
        available_mb = memory.get("available_mb")
        pagefile_mb = memory.get("pagefile_free_mb")
        # RAM/pagefile pressure is evidence, not a software stop gate.  Previous
        # builds could load a model to HEALTHY and then immediately classify it as
        # LOAD_FAILED_RESOURCE_PRESSURE merely because available RAM dipped below
        # 512 MB.  That destroys the experiment.  Record pressure, never fabricate
        # a hardware limit from an arbitrary headroom threshold.
        if isinstance(used, (int, float)) and used >= float(self.policy.get("ram_warning_percent", 95.0)):
            warnings.append(f"RAM pressure {used:.1f}% (telemetry only; non-blocking)")
        if isinstance(available_mb, (int, float)) and available_mb >= 0:
            informational.append(f"RAM available {available_mb:.0f} MB (telemetry only; no minimum headroom gate)")
        pagefile_total = float(memory.get('pagefile_total_bytes') or 0)
        if pagefile_total > 0 and isinstance(pagefile_mb, (int, float)):
            informational.append(f"Pagefile free {pagefile_mb:.0f} MB (telemetry only; non-blocking)")

        # Disk occupancy is telemetry only for workload safety.
        #
        # v1.2.17 incorrectly promoted a low *percentage* of free space to a CRITICAL
        # resource condition.  On a large Windows volume this blocked an already-cached
        # 7B model even with >20 GiB physically free.  Capacity/benchmark loads do not
        # need arbitrary free-percent headroom, so disk space must never enter the
        # workload critical list here.
        #
        # Downloads are guarded separately by CapacityLabManager._disk_guard_fast(),
        # which compares the concrete expected file size + reserve against free BYTES.
        # This keeps "can I download this file?" distinct from "can I load this model?".
        protected_drives = self._protected_drives()
        for volume in (sysrow.get("disk") or {}).get("volumes", []) or []:
            total = float(volume.get("size_bytes") or 0)
            free = float(volume.get("free_bytes") or 0)
            if not total:
                continue
            free_gb = free / 1024**3
            free_pct = free / total * 100
            low = free_gb < float(self.policy.get("disk_telemetry_warning_gb", 5.0))
            if not low:
                continue
            drive = str(volume.get('drive') or '').upper()
            relevant = not protected_drives or drive in protected_drives
            if relevant:
                informational.append(
                    f"Disk {volume.get('drive')} free {free_gb:.1f} GB ({free_pct:.1f}%) · telemetry only; workload preflight is NOT blocked; downloads use a byte-accurate file-size guard"
                )
            else:
                informational.append(f"Unmanaged disk {volume.get('drive')} free {free_gb:.1f} GB ({free_pct:.1f}%) · monitored for forensics, ignored for workload preflight")

        thermal = sysrow.get("thermal") or {}
        source = str(thermal.get("source") or "UNAVAILABLE")
        reliable_specific = source in {"LibreHardwareMonitor", "OpenHardwareMonitor"}
        for sensor in thermal.get("sensors") or []:
            if sensor.get("sensor_type") != "Temperature":
                continue
            try:
                temp = float(sensor.get("value"))
            except Exception:
                continue
            label = (str(sensor.get("name") or "") + " " + str(sensor.get("hardware") or "")).lower()
            if "gpu" in label:
                warn, crit = float(self.policy["gpu_temperature_warning_c"]), float(self.policy["gpu_temperature_critical_c"])
            elif any(token in label for token in ("cpu", "package", "core")):
                warn, crit = float(self.policy["cpu_temperature_warning_c"]), float(self.policy["cpu_temperature_critical_c"])
            else:
                warn, crit = float(self.policy["cpu_temperature_warning_c"]), float(self.policy["generic_temperature_critical_c"])
            if temp >= crit and (reliable_specific or source != "ACPI_ThermalZone"):
                critical.append(f"Temperature {sensor.get('name')} {temp:.1f}C >= {crit:.1f}C")
            elif temp >= warn:
                warnings.append(f"Temperature {sensor.get('name')} {temp:.1f}C >= {warn:.1f}C")
        return {
            "state": "CRITICAL" if critical else ("WARNING" if warnings else "OK"),
            "warning": warnings,
            "critical": critical,
            "informational": informational,
            "protected_drives": sorted(protected_drives),
            "temperature_source": source,
            "temperature_available": bool(thermal.get("available")),
        }

    @staticmethod
    def _scope_owner_filter(tags: dict[str, Any] | None) -> set[str] | None:
        provider = str((tags or {}).get("provider") or "").lower()
        if provider == "lmstudio":
            return {"lmstudio_llama_server"}
        if provider == "ollama":
            return {"ollama"}
        if provider == "transformers":
            return {"local_transformers_hot_worker", "legacy_local_transformers_worker"}
        return None

    @classmethod
    def _scope_metrics(cls, sample: dict[str, Any], tags: dict[str, Any] | None = None) -> dict[str, float]:
        sysrow = sample.get("system") or {}
        cpu = sysrow.get("cpu") or {}; mem = sysrow.get("memory") or {}; gpu = sysrow.get("gpu") or {}; disk = (sysrow.get("disk") or {}).get("io") or {}; net = (sysrow.get("network") or {}).get("adapters") or []; thermal = sysrow.get("thermal") or {}
        related = sample.get("related_processes") or []
        owners = cls._scope_owner_filter(tags)
        scoped_rows = [r for r in related if owners is None or str(r.get("resource_owner") or "") in owners]
        model_gpu = sum(float(r.get("gpu_dedicated_bytes") or 0) + float(r.get("gpu_shared_bytes") or 0) for r in scoped_rows)
        model_gpu_engine = max([float(r.get("gpu_engine_percent") or 0) for r in scoped_rows] or [0.0])
        active_related_gpu = sum(float(r.get("gpu_dedicated_bytes") or 0) + float(r.get("gpu_shared_bytes") or 0) for r in related)
        host_counter_gpu = sum(float(r.get("dedicated_bytes") or 0) + float(r.get("shared_bytes") or 0) for r in gpu.get("processes") or [])
        return {
            "cpu_percent": float(cpu.get("percent") or 0),
            "ram_used_percent": float(mem.get("used_percent") or 0),
            "gpu_max_engine_percent": float(gpu.get("max_engine_percent") or 0),
            "model_process_gpu_engine_percent": model_gpu_engine,
            "disk_bytes_per_sec": float(disk.get("bytes_per_sec") or 0),
            "network_bytes_per_sec": sum(float(r.get("bytes_per_sec") or 0) for r in net),
            "temperature_c": float(thermal.get("max_celsius") or 0),
            "related_process_ram_bytes": sum(float(r.get("working_set_bytes") or 0) for r in scoped_rows),
            # v1.2.16: tracked_gpu_memory_bytes is now PROCESS-SCOPED.  The previous
            # implementation summed every Windows GPU Process Memory counter, including
            # unrelated/stale PIDs, which produced absurd values such as 3.34 GiB for
            # `--gpu off`.  Keep host counters separately for forensic comparison.
            "tracked_gpu_memory_bytes": model_gpu,
            "model_process_gpu_memory_bytes": model_gpu,
            "active_related_gpu_memory_bytes": active_related_gpu,
            "host_gpu_counter_memory_bytes": host_counter_gpu,
        }

    @classmethod
    def _merge_peaks(cls, peaks: dict[str, float], sample: dict[str, Any], tags: dict[str, Any] | None = None) -> dict[str, float]:
        values = cls._scope_metrics(sample, tags)
        out = dict(peaks)
        for key, value in values.items():
            out[key] = max(float(out.get(key) or 0), value)
        return out

    @staticmethod
    def _peak_delta(baseline: dict[str, float], peaks: dict[str, float]) -> dict[str, float]:
        out: dict[str, float] = {}
        for key in ("ram_used_percent", "tracked_gpu_memory_bytes", "model_process_gpu_memory_bytes", "active_related_gpu_memory_bytes", "host_gpu_counter_memory_bytes"):
            if key in peaks or key in baseline:
                out[key] = max(0.0, float(peaks.get(key) or 0) - float(baseline.get(key) or 0))
        return out

    @staticmethod
    def _parse_llama_server_config(command_line: Any) -> dict[str, Any]:
        text = str(command_line or "")
        if not text or "llama-server" not in text.lower():
            return {}
        def value(flag: str) -> str | None:
            m = re.search(r"(?:^|\s)" + re.escape(flag) + r"\s+([^\s]+)", text, flags=re.IGNORECASE)
            return m.group(1) if m else None
        def integer(flag: str) -> int | None:
            raw = value(flag)
            try: return int(raw) if raw is not None else None
            except Exception: return None
        exe_match = re.search(r"([^\s]*llama-server\.exe)", text, flags=re.IGNORECASE)
        runtime_match = re.search(r"llama\.cpp-[^\\/\s]+", text, flags=re.IGNORECASE)
        flash = value("--flash-attn")
        kv = None
        if re.search(r"(?:^|\s)--no-kv-offload(?:\s|$)", text, flags=re.IGNORECASE): kv = False
        elif re.search(r"(?:^|\s)--kv-offload(?:\s|$)", text, flags=re.IGNORECASE): kv = True
        return {
            "runtime": runtime_match.group(0) if runtime_match else None,
            "executable": exe_match.group(1) if exe_match else None,
            "n_gpu_layers": integer("--n-gpu-layers"),
            "ctx_size": integer("--ctx-size"),
            "batch_size": integer("--batch-size"),
            "ubatch_size": integer("--ubatch-size"),
            "threads": integer("--threads"),
            "parallel": integer("--parallel"),
            "flash_attention": flash,
            "kv_offload": kv,
            "split_mode": value("--split-mode"),
            "tensor_split": value("--tensor-split"),
            "mlock": bool(re.search(r"(?:^|\s)--mlock(?:\s|$)", text, flags=re.IGNORECASE)),
        }

    @classmethod
    def _merge_observations(cls, observations: dict[str, Any], sample: dict[str, Any], tags: dict[str, Any] | None = None) -> dict[str, Any]:
        out = dict(observations or {})
        if str((tags or {}).get("provider") or "").lower() != "lmstudio":
            return out
        rows = [r for r in sample.get("related_processes") or [] if str(r.get("resource_owner") or "") == "lmstudio_llama_server"]
        if not rows:
            return out
        pids = set(out.get("llama_server_pids") or [])
        configs = list(out.get("llama_server_configs") or [])
        seen = {json.dumps(c, sort_keys=True, ensure_ascii=False, default=str) for c in configs}
        for row in rows:
            try: pids.add(int(row.get("pid")))
            except Exception: pass
            cfg = cls._parse_llama_server_config(row.get("command_line"))
            if cfg:
                key = json.dumps(cfg, sort_keys=True, ensure_ascii=False, default=str)
                if key not in seen:
                    seen.add(key); configs.append(cfg)
        out["llama_server_pids"] = sorted(pids)
        out["llama_server_configs"] = configs[-8:]
        if configs:
            out["latest_llama_server_config"] = configs[-1]
        out["gpu_memory_attribution"] = "LIVE_LLAMA_SERVER_PID_ONLY"
        return out

    # ----------------- preflight / provider lifecycle -----------------
    def active_runtime_jobs(self) -> list[dict[str, Any]]:
        manager = self._runtime_control
        if manager is None:
            return []
        try:
            return [j for j in manager.list_jobs(100) if j.get("status") in {"queued", "running"}]
        except Exception:
            return []

    def provider_preflight(self, provider: str, model: str, backend: str = "directml", snapshot: dict[str, Any] | None = None, provider_state: dict[str, Any] | None = None) -> dict[str, Any]:
        from .ai_providers import provider_status
        reasons: list[str] = []
        active_jobs = self.active_runtime_jobs()
        if active_jobs:
            reasons.append("runtime_job_active:" + ",".join(str(j.get("job_id")) for j in active_jobs))
        snap = snapshot or self.snapshot(reason="provider_preflight", force=True)
        criticals = (snap.get("safety") or {}).get("critical") or []
        reasons.extend("resource:" + item for item in criticals)
        status = provider_state or provider_status(model)
        if provider == "transformers":
            row = status.get("transformers") or {}
            if not row.get("server_ready"):
                reasons.append("transformers_server_not_ready")
            elif not row.get("runtime_ready"):
                reasons.append("transformers_runtime_not_ready")
            if backend == "directml" and not row.get("directml"):
                reasons.append("directml_not_ready")
            if row.get("server_ready") and not row.get("default_model_cached"):
                reasons.append("model_not_cached")
        elif provider == "ollama":
            row = status.get("ollama") or {}
            if not row.get("available"):
                reasons.append("ollama_not_ready")
            if model not in (row.get("models") or []):
                reasons.append("ollama_model_not_present")
        elif provider == "lmstudio":
            row = status.get("lmstudio") or {}
            if not row.get("available"):
                reasons.append("lmstudio_not_ready")
            models = row.get("models") or []
            if models and model not in models:
                reasons.append("lmstudio_model_not_visible")
        else:
            reasons.append("unsupported_provider")
        receipt = {
            "checked_at": utc_now(), "provider": provider, "model": model, "backend": backend,
            "ok": not reasons, "reasons": reasons, "resource_snapshot_id": snap.get("sample_id"),
        }
        self.repo.write_resource_event(event="provider_preflight", **receipt)
        return receipt

    def matrix_preflight(self, models: list[dict[str, Any]]) -> dict[str, Any]:
        from .ai_providers import provider_status
        # One host snapshot for the whole matrix preflight. v1.2.4 captured the same
        # expensive Windows GPU/process snapshot three times, making a button click
        # look dead for tens of seconds.
        shared = self.snapshot(reason="matrix_preflight", force=True)
        transformer_model = next((str(m.get('model') or '') for m in models if str(m.get('provider') or '') == 'transformers'), 'HuggingFaceTB/SmolLM2-135M-Instruct')
        provider_state = provider_status(transformer_model)
        receipts = [self.provider_preflight(str(m["provider"]), str(m["model"]), str(m.get("backend") or "directml"), snapshot=shared, provider_state=provider_state) for m in models]
        result = {"checked_at": utc_now(), "ok": all(r["ok"] for r in receipts), "providers": receipts, "resource_snapshot_id": shared.get("sample_id")}
        self.repo.write_resource_event(event="matrix_preflight", **result)
        return result

    def prepare_target(self, provider: str, model: str, scope_id: str | None = None, *, before_snapshot: dict[str, Any] | None = None, fast_isolation: bool = False) -> dict[str, Any]:
        # Capacity Lab can pass the snapshot it already captured and ask for fast
        # isolation. Older builds performed a full 20-25s Windows telemetry capture
        # before/after every release action, so one target could spend minutes in
        # invisible PRECHECK before the first download byte. Fast isolation preserves
        # one authoritative before/after snapshot around the whole provider switch,
        # while the individual unload actions are still verified without repeating
        # expensive WMI/GPU/thermal probes.
        before = before_snapshot or self.snapshot(reason=f"prepare_{provider}_before", scope_id=scope_id, force=True)
        actions: dict[str, Any] = {}
        isolation_failures: list[str] = []
        for other in ("transformers", "ollama", "lmstudio"):
            if other != provider:
                receipt = self.release_provider(
                    other, reason=f"isolate_for_{provider}", final=False, scope_id=scope_id,
                    capture_snapshots=not fast_isolation,
                )
                actions[other] = receipt
                if not receipt.get('cleanup_verified'):
                    isolation_failures.append(other)
        if isolation_failures:
            self.repo.write_resource_event(event='provider_isolation_failed', scope_id=scope_id, target_provider=provider, failures=isolation_failures, actions=actions)
            raise RuntimeError('resource_isolation_failed:' + ','.join(isolation_failures))
        # LM Studio is a managed-hot control-plane service. Model memory may be
        # released between rows, but the OpenAI-compatible endpoint stays READY.
        if provider == "lmstudio":
            actions["target_start"] = self._ensure_lmstudio_server()
        after = self.snapshot(reason=f"prepare_{provider}_after", scope_id=scope_id, force=True)
        result = {"provider": provider, "model": model, "before": before.get("sample_id"), "after": after.get("sample_id"), "actions": actions, "fast_isolation": fast_isolation}
        self.repo.write_resource_event(event="provider_prepared", scope_id=scope_id, **result)
        return result

    def release_provider(self, provider: str, model: str | None = None, *, reason: str, final: bool, scope_id: str | None = None, capture_snapshots: bool = True) -> dict[str, Any]:
        before = self.snapshot(reason=f"release_{provider}_before", scope_id=scope_id, force=True) if capture_snapshots else {"sample_id": None}
        started = time.perf_counter()
        if provider == "transformers":
            action = self._release_transformers_workers()
        elif provider == "ollama":
            action = self._release_ollama(model)
        elif provider == "lmstudio":
            keep_hot = bool(self.policy.get("lmstudio_keep_server_hot", True))
            stop_server = (not keep_hot) and (final or bool(self.policy.get("lmstudio_stop_server_between_rows", False)))
            action = self._release_lmstudio(stop_server=stop_server, escalate=bool(stop_server and final))
        else:
            action = {"ok": False, "detail": "unsupported_provider"}
        deadline = time.monotonic() + float(self.policy.get("cleanup_wait_seconds", 20.0))
        while time.monotonic() < deadline:
            time.sleep(0.75)
            if self._cleanup_verified(provider, model, final=final):
                break
        verified = self._cleanup_verified(provider, model, final=final)
        after = self.snapshot(reason=f"release_{provider}_after", scope_id=scope_id, force=True) if capture_snapshots else {"sample_id": None}
        result = {
            "provider": provider, "model": model, "reason": reason, "final": final,
            "action": action, "cleanup_verified": verified,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "before_snapshot": before.get("sample_id"), "after_snapshot": after.get("sample_id"),
            "memory_delta": self._memory_delta(before, after) if capture_snapshots else {},
            "capture_snapshots": capture_snapshots,
            "status": "PASS" if verified else "FAIL",
        }
        self.repo.write_resource_event(event="provider_released", scope_id=scope_id, **result)
        return result

    def release_all(self, reason: str, scope_id: str | None = None) -> dict[str, Any]:
        results = {
            "transformers": self.release_provider("transformers", reason=reason, final=True, scope_id=scope_id),
            "ollama": self.release_provider("ollama", reason=reason, final=True, scope_id=scope_id),
            "lmstudio": self.release_provider("lmstudio", reason=reason, final=True, scope_id=scope_id),
        }
        receipt = {"reason": reason, "status": "PASS" if all(r.get("cleanup_verified") for r in results.values()) else "DEGRADED", "providers": results}
        self.repo.write_resource_event(event="release_all_completed", scope_id=scope_id, **receipt)
        return receipt

    def _release_transformers_workers(self) -> dict[str, Any]:
        # The separate project 52 owns the heavy DirectML worker. The main project must
        # never kill arbitrary python.exe processes; it asks the hot server to unload.
        try:
            result = _http_json("http://127.0.0.1:8152/api/model/unload", {}, timeout=15.0)
            return {"ok": True, "via": "localhost_api", "endpoint": "http://127.0.0.1:8152", "result": result}
        except Exception as exc:
            # Server offline means no managed worker can be holding a model through it.
            try:
                _http_json("http://127.0.0.1:8152/api/health", timeout=1.0)
            except Exception:
                return {"ok": True, "via": "localhost_api", "server_offline": True, "note": "controller offline; no API-owned worker can remain reachable"}
            return {"ok": False, "via": "localhost_api", "error": f"{type(exc).__name__}: {exc}"}


    def _release_ollama(self, model: str | None) -> dict[str, Any]:
        try:
            payload = _http_json("http://127.0.0.1:11434/api/ps", timeout=2)
        except Exception as exc:
            return {"ok": True, "available": False, "detail": f"{type(exc).__name__}: {exc}"}
        names = []
        for row in payload.get("models", []) if isinstance(payload, dict) else []:
            name = str(row.get("name") or row.get("model") or "").strip()
            if name and name not in names:
                names.append(name)
        if model and model in names:
            names = [model] + [n for n in names if n != model]
        released, errors = [], []
        for name in names:
            try:
                _http_json("http://127.0.0.1:11434/api/generate", {"model": name, "prompt": "", "stream": False, "keep_alive": 0}, timeout=30)
                released.append(name)
            except Exception as exc:
                errors.append(f"{name}:{type(exc).__name__}:{exc}")
        return {"ok": not errors, "loaded_before": names, "released": released, "errors": errors}

    def _lmstudio_loaded_models(self) -> dict[str, Any]:
        lms = _find_lms()
        if not lms:
            return {"available": False, "models": [], "error": "lms_cli_not_found"}
        try:
            proc = subprocess.run([lms, "ps", "--json"], capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if proc.returncode != 0:
                return {"available": True, "models": [], "returncode": proc.returncode, "error": (proc.stderr or proc.stdout or "")[-1200:]}
            raw = (proc.stdout or "").strip()
            payload = json.loads(raw) if raw else []
            if isinstance(payload, list):
                models = payload
            elif isinstance(payload, dict):
                candidate = payload.get("models") or payload.get("loadedModels") or payload.get("data") or []
                models = candidate if isinstance(candidate, list) else []
            else:
                models = []
            return {"available": True, "models": models, "returncode": proc.returncode}
        except Exception as exc:
            return {"available": True, "models": [], "error": f"{type(exc).__name__}: {exc}"}

    def _stop_direct_capacity_llama_servers(self) -> list[dict[str, Any]]:
        """Stop only strict Capacity Lab llama-server instances (identified by alias).

        Never blanket-kill LM Studio workers: normal managed instances must be preserved.
        """
        if os.name != "nt":
            return []
        powershell = shutil.which("powershell.exe") or shutil.which("powershell")
        if not powershell:
            return []
        script = r'''
$out=@()
Get-CimInstance Win32_Process | Where-Object {
  $_.Name -eq 'llama-server.exe' -and $_.CommandLine -like '*--alias capacity-*'
} | ForEach-Object {
  try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop; $out += [pscustomobject]@{pid=[int]$_.ProcessId;stopped=$true} }
  catch { $out += [pscustomobject]@{pid=[int]$_.ProcessId;stopped=$false;error=$_.Exception.Message} }
}
$out | ConvertTo-Json -Compress
'''
        try:
            proc = subprocess.run([powershell, "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            raw = (proc.stdout or "").strip()
            if not raw:
                return []
            payload = json.loads(raw)
            return payload if isinstance(payload, list) else [payload]
        except Exception as exc:
            return [{"stopped": False, "error": f"{type(exc).__name__}: {exc}"}]

    def _release_lmstudio(self, *, stop_server: bool, escalate: bool) -> dict[str, Any]:
        # Strict Capacity Lab probes own :1234 directly; remove only alias-tagged probes
        # before restoring the normal LM Studio control-plane server.
        direct_stopped = self._stop_direct_capacity_llama_servers()
        lms = _find_lms()
        keep_hot = bool(not stop_server and self.policy.get("lmstudio_keep_server_hot", True))
        hot_before = None
        if keep_hot:
            hot_before = self._ensure_lmstudio_server() if os.name == "nt" else {"ready": True, "test_platform": os.name}
        commands: list[dict[str, Any]] = []
        if lms:
            for args in (["unload", "--all"], ["server", "stop"] if stop_server else []):
                if not args:
                    continue
                try:
                    proc = subprocess.run([lms, *args], capture_output=True, text=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    commands.append({"args": args, "returncode": proc.returncode, "stdout": (proc.stdout or "")[-1200:], "stderr": (proc.stderr or "")[-1200:]})
                except Exception as exc:
                    commands.append({"args": args, "error": f"{type(exc).__name__}: {exc}"})
        escalated: list[dict[str, Any]] = []
        if escalate and bool(self.policy.get("lmstudio_final_process_escalation", False)) and os.name == "nt":
            time.sleep(1.0)
            escalated = self._stop_lmstudio_allowlisted_processes()
        hot_after = None
        if keep_hot:
            hot_after = self._ensure_lmstudio_server() if os.name == "nt" else {"ready": True, "test_platform": os.name}
        loaded = self._lmstudio_loaded_models() if not stop_server else {"available": bool(lms), "models": []}
        command_ok = all(int(c.get("returncode", 0)) == 0 and not c.get("error") for c in commands)
        return {
            "ok": bool(command_ok and (stop_server or not keep_hot or (hot_after or {}).get("ready", False))),
            "cli": lms, "commands": commands, "escalated": escalated, "gui_preserved": True,
            "server_kept_hot": keep_hot, "server_before": hot_before, "server_after": hot_after,
            "direct_capacity_stopped": direct_stopped, "loaded_after": loaded,
        }

    def _stop_lmstudio_allowlisted_processes(self) -> list[dict[str, Any]]:
        powershell = shutil.which("powershell.exe") or shutil.which("powershell")
        if not powershell:
            return []
        allow = ",".join("'" + name.replace("'", "''") + "'" for name in sorted(self.LMSTUDIO_ESCALATION_ALLOWLIST))
        script = f"""
$allow=@({allow})
$out=@()
Get-CimInstance Win32_Process | Where-Object {{$allow -contains $_.Name.ToLowerInvariant()}} | ForEach-Object {{
  try{{Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop;$out += [pscustomobject]@{{pid=[int]$_.ProcessId;name=$_.Name;stopped=$true}}}}
  catch{{$out += [pscustomobject]@{{pid=[int]$_.ProcessId;name=$_.Name;stopped=$false;error=$_.Exception.Message}}}}
}}
$out | ConvertTo-Json -Compress
"""
        proc = subprocess.run([powershell, "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            payload = json.loads(proc.stdout) if proc.stdout.strip() else []
            return payload if isinstance(payload, list) else [payload]
        except Exception:
            return []

    def ensure_lmstudio_hot_async(self, *, reason: str = "status_probe") -> dict[str, Any]:
        """Keep the LM Studio API as a hot control-plane service.

        This intentionally does *not* load a model.  It only ensures that the
        OpenAI-compatible server is reachable.  Workload cleanup is allowed to
        unload model memory, but must not tear down port 1234.
        """
        if os.name != "nt" or not bool(self.policy.get("lmstudio_keep_server_hot", True)):
            return {"enabled": False, "ready": False, "recovering": False}
        try:
            _http_json("http://127.0.0.1:1234/v1/models", timeout=0.8)
            return {"enabled": True, "ready": True, "recovering": False}
        except Exception:
            pass
        with self._lmstudio_heal_lock:
            if self._lmstudio_heal_active:
                return {"enabled": True, "ready": False, "recovering": True}
            self._lmstudio_heal_active = True
        threading.Thread(target=self._recover_lmstudio_keepalive, kwargs={"reason": reason}, daemon=True, name="lmstudio-hot-recovery").start()
        return {"enabled": True, "ready": False, "recovering": True}

    def _lmstudio_keepalive_tick(self) -> None:
        if os.name != "nt" or not bool(self.policy.get("lmstudio_keep_server_hot", True)):
            return
        now = time.monotonic()
        every = max(5.0, float(self.policy.get("lmstudio_keepalive_seconds", 20.0)))
        if now - self._lmstudio_last_keepalive < every:
            return
        self._lmstudio_last_keepalive = now
        self.ensure_lmstudio_hot_async(reason="watchdog")

    def _recover_lmstudio_keepalive(self, *, reason: str) -> None:
        try:
            result = self._ensure_lmstudio_server()
            self.repo.write_resource_event(event="lmstudio_keepalive_recovery", reason=reason, result=result)
        except Exception as exc:
            try:
                self.repo.write_error("lmstudio_keepalive_recovery_failed", exc, reason=reason)
            except Exception:
                pass
        finally:
            with self._lmstudio_heal_lock:
                self._lmstudio_heal_active = False

    def _ensure_lmstudio_server(self) -> dict[str, Any]:
        try:
            _http_json("http://127.0.0.1:1234/v1/models", timeout=1.5)
            return {"ready": True, "already_running": True}
        except Exception:
            pass
        lms = _find_lms()
        if not lms:
            return {"ready": False, "error": "lms_cli_not_found"}
        try:
            proc = subprocess.run([lms, "server", "start", "--port", "1234"], capture_output=True, text=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as exc:
            return {"ready": False, "error": f"{type(exc).__name__}: {exc}"}
        deadline = time.monotonic() + float(self.policy.get("provider_prepare_wait_seconds", 45.0))
        while time.monotonic() < deadline:
            try:
                models = _http_json("http://127.0.0.1:1234/v1/models", timeout=2)
                return {"ready": True, "already_running": False, "returncode": proc.returncode, "models": [m.get("id") for m in models.get("data", [])]}
            except Exception:
                time.sleep(1.0)
        return {"ready": False, "returncode": proc.returncode, "stderr": (proc.stderr or "")[-1000:]}

    def _cleanup_verified(self, provider: str, model: str | None, *, final: bool) -> bool:
        try:
            if provider == "ollama":
                payload = _http_json("http://127.0.0.1:11434/api/ps", timeout=1.5)
                loaded = [str(m.get("name") or m.get("model") or "") for m in payload.get("models", [])]
                return (model not in loaded) if model else not loaded
            if provider == "lmstudio":
                keep_hot = bool(self.policy.get("lmstudio_keep_server_hot", True))
                if keep_hot:
                    # Server readiness and model-memory release are separate invariants.
                    # LM Studio documents `lms ps --json` as the loaded-model view, so
                    # verify that it is empty while the API endpoint remains reachable.
                    _http_json("http://127.0.0.1:1234/v1/models", timeout=1.5)
                    loaded = self._lmstudio_loaded_models()
                    if loaded.get("available") and not loaded.get("error"):
                        return len(loaded.get("models") or []) == 0
                    # If CLI introspection is temporarily unavailable, do not kill the
                    # server merely to prove cleanup; retain HOT readiness and let
                    # resource telemetry flag unresolved pressure separately.
                    return True
                if final or bool(self.policy.get("lmstudio_stop_server_between_rows", False)):
                    endpoint_down = False
                    try:
                        _http_json("http://127.0.0.1:1234/v1/models", timeout=1.0)
                    except Exception:
                        endpoint_down = True
                    inference_processes = self._matching_lmstudio_inference_processes()
                    return endpoint_down and not inference_processes
                return True
            if provider == "transformers":
                try:
                    health = _http_json("http://127.0.0.1:8152/api/health", timeout=1.5)
                    worker = health.get("worker") or {}; model_state = (health.get("model") or {}).get("state")
                    return health.get("service") == "READY" and worker.get("state") == "STOPPED" and model_state == "UNLOADED"
                except Exception:
                    return True
        except Exception:
            return False
        return True

    def _lightweight_process_probe(self, *, names: set[str] | None = None, command_contains: str | None = None) -> list[dict[str, Any]]:
        if os.name != "nt":
            return []
        powershell = shutil.which("powershell.exe") or shutil.which("powershell")
        if not powershell:
            return []
        name_expr = "$true"
        if names:
            safe_names = ",".join("'" + n.lower().replace("'", "''") + "'" for n in sorted(names))
            name_expr = f"@({safe_names}) -contains $_.Name.ToLowerInvariant()"
        cmd_expr = "$true"
        if command_contains:
            safe_cmd = command_contains.replace("'", "''")
            cmd_expr = f"$_.CommandLine -like '*{safe_cmd}*'"
        script = f"""
$rows=@(Get-CimInstance Win32_Process | Where-Object {{{name_expr} -and {cmd_expr}}} | ForEach-Object {{[pscustomobject]@{{name=$_.Name;pid=[int]$_.ProcessId;parent_pid=[int]$_.ParentProcessId;working_set_bytes=[long]$_.WorkingSetSize;command_line=$_.CommandLine;executable=$_.ExecutablePath}}}})
$rows | ConvertTo-Json -Compress
"""
        try:
            proc = subprocess.run([powershell, "-NoProfile", "-Command", script], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=6, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            payload = json.loads(proc.stdout) if proc.stdout.strip() else []
            rows = payload if isinstance(payload, list) else ([payload] if payload else [])
            for row in rows:
                if isinstance(row, dict):
                    row["command_line"] = self._redact_command_line(row.get("command_line"))
            return rows
        except Exception:
            return []

    def _matching_lmstudio_inference_processes(self) -> list[dict[str, Any]]:
        return self._lightweight_process_probe(names={"llama-server.exe", "llama-server"})

    def _matching_transformers_workers(self) -> list[dict[str, Any]]:
        worker_path = str((self.root / "scripts" / "transformers_worker.py").resolve())
        return self._lightweight_process_probe(names={"python.exe", "pythonw.exe"}, command_contains=worker_path)

    @staticmethod
    def _memory_delta(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
        def mem(row: dict[str, Any]) -> dict[str, Any]:
            return ((row.get("system") or {}).get("memory") or {})
        b, a = mem(before), mem(after)
        return {
            "available_mb_before": b.get("available_mb"),
            "available_mb_after": a.get("available_mb"),
            "available_mb_delta": round(float(a.get("available_mb") or 0) - float(b.get("available_mb") or 0), 1),
            "ram_used_percent_before": b.get("used_percent"),
            "ram_used_percent_after": a.get("used_percent"),
        }
