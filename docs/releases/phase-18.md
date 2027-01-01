# Phase 18 — AG-UI event stream and Execution Studio

**Branch:** phase-18-agui-event-stream-and-generative-ui  
**Base:** Phase 17 final documentation head 088afbe99527d761861d502003cdcf602a591f50  
**Scope:** Persisted AG-UI activity events, replay/SSE, specialist/evidence/performance events, approval activity and technician Execution Studio.

## Delivered

- Added task event sequence-head and event-row persistence with tenant/task scoping, owner binding, sequence ordering and migration 0007.
- Added allowlisted AG-UI 1.0-compatible RUN, STEP, TOOL_CALL and namespaced CUSTOM event types. The service owns event type/timestamp and validates mandatory fields.
- Added event sanitization: depth/collection/string bounds, 48 KiB event limit, bearer/JWT/private-key/email redaction and no client event-write API.
- Added authenticated task event replay and bounded SSE routes with numeric Last-Event-ID / after_seq, heartbeat, idle timeout and maximum event count.
- Added POST /api/v1/specialists/tasks/{task_id}/start with 202 response and asynchronous in-process task start, retaining the previous synchronous /run API.
- Connected the supervisor and specialist ToolGateway executor to emit root lifecycle, child specialist steps/status, tool-call start/end, field-allowlisted evidence tables and measured per-tool elapsed-time events.
- Evidence rows are persisted as task workspace evidence artifacts and referenced by evidenceRef. Raw tool arguments and raw API result bodies are not included in UI events.
- Added optional task_id correlation to end-user device-access prepare/execute requests and emits approval-required/execution custom events without adding task_id to the action payload/hash.
- Added React Execution Studio under Operations for technicians and Platform Owners: typed task plan start, stream/replay/reconnect, specialist status cards, evidence tables, approval activity, performance and timeline.
- Added event service, route, migration, focused event tests and supervisor event integration tests.
- No change to the immutable audit-chain schema; events are operational UI state.

## APIs

- POST /api/v1/specialists/tasks/{task_id}/start — 202 queued execution.
- GET /api/v1/agui/tasks/{task_id}/events?after_seq={sequence} — replay.
- GET /api/v1/agui/tasks/{task_id}/stream?after_seq={sequence} — SSE.
- Existing POST /api/v1/specialists/tasks/{task_id}/run — synchronous compatibility API.

## Safety and protocol boundaries

- AG-UI event subset: RUN_STARTED, RUN_FINISHED, RUN_ERROR, STEP_STARTED, STEP_FINISHED, TOOL_CALL_START, TOOL_CALL_END and CUSTOM.
- No reasoning events, TOOL_CALL_ARGS, raw connector outputs, arbitrary event API writes or credentials are exposed.
- Event replay/stream is scoped to tenant and task owner; task sequence is monotonic.
- Evidence UI includes only safe allowlisted fields and a workspace evidence reference; complete/partial status is explicit.
- Approval events are correlation metadata only; approval/execution/readback tables remain the authoritative records.
- The start endpoint uses FastAPI in-process BackgroundTasks, not a durable distributed worker queue. A process crash may interrupt a running task even though persisted events remain replayable.

## Validation

- Backend: **114 passed**, 92 warnings, in 12.23 seconds.
- Coverage: **72%** (6,157 statements; 1,723 missed).
- Ruff: passed.
- Alembic: passed through `0007_agui_task_events`.
- pip-audit: no known vulnerabilities found.
- Frontend production build: passed.
- Both GitHub Actions jobs: passed.
- [Final GitHub Actions run 53093077110](https://github.com/amitdabhade43/Ent_Harness/actions/runs/53093077110).

**Final implementation head:** a51c0df78b71ba4d1aba633a22afe303e31f79a4.