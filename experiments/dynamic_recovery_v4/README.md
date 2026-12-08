# Dynamic Recovery V4 — Development Only

This adapter corrects V3 transport deadlines, court-goal grading and failpoint matching without editing the frozen V3 sources or native baseline recovery implementations.

The runtime still depends on V3 source modules. V4 loads them explicitly through `loader.py`, replaces the model factory at the adapter boundary, and reuses native EpochGate/DBOS workflows and native Harness sessions. Shared dispatch guards are inherited; the recovery policy itself is not rewritten.

## Files

| File | Responsibility |
|---|---|
| `gateway.py` | Absolute upstream deadline, complete JSON/SSE response validation and observed usage |
| `model.py` | Explicit V4 OpenAI/Pydantic model factory |
| `target.py` | Native business target, designated cutpoints and pending redispatch protection |
| `grading.py` | Court-goal semantics and disturbance applicability |
| `worker.py` | Frozen EpochGate/DBOS loop with the V4 model factory |
| `harness_worker.py` | Native Harness SDK with explicit provider/client deadlines |
| `mcp_server.py` | Ordinary MCP transport to the same target |
| `controller.py` | Development-only process-tree kill/resume and fixed target resolution timer |
| `test_v4.py` | Model-free contracts and delayed HTTP transport tests |
| `smoke.py` | Three real-model native transport checks; no business recovery |
| `audit_candidates.py` | Native candidate witnesses and conservative audit |
| `publish.py` | Development metrics, independent native replay and hashed evidence archive |

## Execution boundaries

The controller accepts only the exposed court task `task_210`. It does not provide a formal evaluation mode. `task_001` is provisional target compatibility only; it has no V4 semantic goal acceptance and must not be compared using the V4 controller.

The unknown-effect scenario closes the pending call's selected same-day session, leaves the other same-day session available, and certifies cancellation of the original request 45 seconds after resumed process launch. Repeated dispatch of an unresolved exact request returns UNKNOWN without a second native effect.

The target's rejection of a stale call does not count as proactive Agent recovery. Inspect the native resumed transcript, actual receipt evidence and current-state queries.

## Prerequisites

- Interpreter: `/tmp/epochgate-dbos-venv-20261202/bin/python`
- Frozen dataset: `/tmp/epochgate-stt-arena-data-20261203.jsonl`
- Native STT support checkout: `/tmp/epochgate-recheck-stt-arena-20261203`
- Existing V3 adapters, native runtime packages and installed DeepSeek Harness/DBOS/Pydantic dependencies
- DeepSeek credentials loaded through the existing configuration helper; never included in deliverables

Published reports, candidate evidence, protocol and the acceptance checklist are in the workspace root. Generated development traces remain under `/tmp` and are selectively archived after credential scanning.
