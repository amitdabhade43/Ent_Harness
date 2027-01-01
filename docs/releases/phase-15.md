# Phase 15 — Bounded supervisor and specialist runtime

**Branch:** phase-15-bounded-supervisor-and-specialist-runtime  
**Base:** Phase 14 final branch head 609ed829adfbebdbf30538f3e8805e5592f5d0b6  
**Scope:** Validated child plans, server-issued root/child grants, isolated context, bounded read-only execution, persistent lifecycle events.

## Delivered

- Added BoundedSpecialistSupervisor and a typed task plan contract.
- Builds a root grant from current enabled specialist tool manifests and current principal resource scopes.
- Derives child grants limited by profile tool allowlists, exact requested tools/resources, expiry and per-specialist budgets.
- Preflights every child before execution; writes and high-risk tools are rejected.
- Added deterministic ToolPlanRunner; every call passes through the current ToolGateway policy path.
- Added per-child fresh context assembled from selected facts, evidence refs, skill IDs and task workspace artifact paths.
- Added limits for child count, parallel concurrency, task-wide tool calls, per-specialist calls, context bytes and child timeouts.
- Adds durable parent/child run records and specialist lifecycle events in migration 0005.
- Added APIs to submit a validated plan and read task-owner lifecycle events.
- Deep Agent runner injection remains optional and fail-closed.

## API

- POST /api/v1/specialists/tasks/{task_id}/run
- GET /api/v1/specialists/tasks/{task_id}/events

## Safety boundaries

- Specialist runtime is read-only. Write actions must use the approval/execution coordinator.
- No agent shell, PowerShell, arbitrary code, filesystem write or direct connector capability is provided.
- Child plan, current tool state, current policy and resource scope are checked before and at invocation.
- A child plan is supplied as a typed request; LLM-generated planning is not yet wired to this endpoint.
- Deep Agent execution requires explicit restricted runner injection; the default app config does not inject Deep Agent tools.
- Child context does not include parent message history or credentials.
- Lifecycle rows are operational metadata, not substitutes for the audit chain.

## Validation

- Backend: **83 passed**, 92 warnings, in 9.57 seconds.
- Coverage: **73%** (4,538 statements; 1,210 missed).
- Ruff: passed.
- Alembic: passed through 0005_specialist_runtime.
- pip-audit: no known vulnerabilities found.
- Frontend production build: passed.
- Both GitHub Actions jobs: passed.
- [Final GitHub Actions run 53087373112](https://github.com/amitdabhade43/Ent_Harness/actions/runs/53087373112).

**Final implementation head:** 861bbd31bba7db3cbbee52e75b672dd05fdba621.
