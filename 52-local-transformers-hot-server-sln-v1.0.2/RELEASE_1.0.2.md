# Release 1.0.2 · Windows Redirector PID Compatibility

## Target-PC defect fixed
The v1.2.8 release matrix produced 12/12 HARNESS_ERRORs for Local Transformers because Hot Server v1.0.1 rejected healthy workers when the Windows launcher PID differed from the Python runtime PID.

## Fix
- PID equality is no longer an IPC identity requirement.
- Generation-scoped stdout queues and request ids remain the authoritative protocol binding.
- `launcher_pid` and `runtime_pid` are both recorded.
- `pid_relation=redirected` is a supported Windows state.
- Resource telemetry includes both PIDs.

## Expected target-PC result
Hot Server stays SERVER READY, the worker loads SmolLM2, inference returns real generated text, and the v1.2.8 matrix can distinguish actual model quality from infrastructure failure.
