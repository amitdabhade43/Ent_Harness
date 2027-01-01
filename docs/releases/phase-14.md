# Phase 14 — Specialist skills and persistent task workspace

**Branch:** phase-14-skills-and-persistent-specialist-workspace  
**Base:** Phase 12 commit 425ff5ddb8977f58c982b000c79b3edde91d1f7a  
**Scope:** Database-backed Markdown skills, explicit skill selection, persistent task artifacts, structured continuation summaries.

## Delivered

- Added tenant-scoped skill records and immutable version snapshots with SHA-256 checksums.
- Added Platform Owner skill management, tenant skill discovery and explicit specialist skill resolution APIs.
- Restricted skill IDs to known specialists, skill content to 32 KiB, and selection to eight unique documents per bundle.
- Added owner-bound task workspace artifacts for plan, evidence, note, result and reference content.
- Added relative POSIX path validation, traversal/reserved namespace rejection, content bounds and credential-like content redaction.
- Added revisioned structured task continuation summaries; no chain-of-thought field is accepted.
- Added context assembly that loads only explicit skills and artifact references and labels them as context-only.
- Added Alembic migration 0004_specialist_workspace, persistence models, API routes and automated tests.

## API

- GET /api/v1/workspace/skills
- PUT /api/v1/workspace/skills/{skill_id} (Platform Owner)
- POST /api/v1/workspace/skills/resolve
- GET /api/v1/workspace/tasks/{task_id}/artifacts
- GET and PUT /api/v1/workspace/tasks/{task_id}/artifacts/{path}
- GET and PUT /api/v1/workspace/tasks/{task_id}/context-summary

## Validation

- ruff check .
- pytest --cov=harness --cov-report=term-missing
- alembic upgrade head
- cd frontend && npm run build

CI status: pending until GitHub Actions completes for the phase commit. This release note must be updated with the exact run URL and observed results after CI.

## Boundaries and limitations

- Skills are untrusted guidance only; they cannot grant tools, approvals or permissions.
- The workspace is a working-context store, not an audit, approval or execution database.
- Task ownership is bound to the originating principal. Delegated child work executes under the same task owner boundary.
- The supervisor does not yet automatically dispatch specialists. Phase 15 implements bounded runtime orchestration.
- UI administration for skill authoring/workspace browsing is not yet a dedicated page; this phase exposes the APIs and contracts.
- Secrets are redacted from workspace artifacts and rejected in skill content; this is a defensive filter, not a substitute for secret-manager controls.
