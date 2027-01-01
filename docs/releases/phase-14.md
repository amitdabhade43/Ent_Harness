# Phase 14 — Specialist skills and persistent task workspace

**Branch:** phase-14-skills-and-persistent-specialist-workspace  
**Base:** Phase 12 commit 425ff5ddb8977f58c982b000c79b3edde91d1f7a  
**Final head:** 4a0949acd959b32519b7f164b8a91c787e20f854  
**CI:** [GitHub Actions run 53086471430 — successful](https://github.com/amitdabhade43/Ent_Harness/actions/runs/53086471430)

## Delivered

- Tenant-scoped Markdown skills and immutable skill-version snapshots with SHA-256 checksums.
- Platform Owner skill management, tenant skill discovery and explicit specialist skill resolution APIs.
- Known-specialist validation, 32 KiB per skill, maximum eight unique skill documents per bundle, and explicit guidance-only authority.
- Owner-bound task workspace artifacts (plan, evidence, note, result and reference) with safe relative paths, traversal/reserved namespace rejection, bounded content and credential-like value redaction.
- Revisioned structured continuation summaries that preserve objective, confirmed entities, completed steps, evidence references, pending questions and approval status without a chain-of-thought field.
- Selective context assembly from explicit skill IDs and artifact paths.
- Migration 0004_specialist_workspace, persistence models, API router and focused tests.
- Security hardening: Platform Owner authority now checks immutable roles from verified IdP claims, so locally assigned tenant roles cannot promote a technician to Platform Owner.

## API

- GET /api/v1/workspace/skills
- PUT /api/v1/workspace/skills/{skill_id} (Platform Owner)
- POST /api/v1/workspace/skills/resolve
- GET /api/v1/workspace/tasks/{task_id}/artifacts
- GET and PUT /api/v1/workspace/tasks/{task_id}/artifacts/{path}
- GET and PUT /api/v1/workspace/tasks/{task_id}/context-summary

## Validation

- Backend: **77 passed**, 92 warnings, in 9.80 seconds.
- Coverage: **72%** (4,152 statements; 1,145 missed).
- Ruff: passed.
- Alembic: passed through migration 0004_specialist_workspace.
- pip-audit: no known vulnerabilities found.
- Frontend production build: passed.
- Both GitHub Actions jobs: passed.

## Boundaries and limitations

- Skills are untrusted guidance only; they cannot grant tools, approvals or permissions.
- The workspace is a working-context store, not an audit, approval or execution database.
- Task ownership is bound to the originating principal. Delegated child work must remain within this owner boundary.
- The supervisor does not yet automatically dispatch specialists. Phase 15 implements bounded runtime orchestration.
- UI administration for skill authoring/workspace browsing is not yet a dedicated page; this phase exposes the APIs and contracts.
- Credential redaction is a defensive filter, not a substitute for secret-manager controls.
