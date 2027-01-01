# Phase 17 — Enterprise People and end-user Access workflows

**Branch:** phase-17-enterprise-people-and-access-workflows  
**Base:** Phase 16 documentation head 340a7415be8b7cbea235dcac30f8d0c338728a94  
**Scope:** Category-aware NinjaOne people resolution, accessible-device readback and one fixed approval-gated end-user access grant.

## Delivered

- Added complete-or-fail People lookup across the dedicated end-user, general users/console users, technician and contacts inventories.
- Added exact matching by email, full name or complete first/last-name token; fuzzy person matching is not used to prepare writes.
- Preserved category plus ID as the unique identity key, preventing a technician or console user with the same numeric ID from being substituted for an end user.
- Bound approved access to exact end-user ID and email and rechecked both through the dedicated end-user detail GET before execution/readback.
- Added accessible-device listing based on accessibleDeviceIds, while separately reporting assignedDeviceIds.
- Added safe device-detail resolution and readable device names, DNS names, IDs and organization IDs.
- Added a single fixed ninjaone.end_user.device_access.add tool. It is seeded disabled and is locked to risk=high, permission access:grant, end-user resource scope, never_retry and independent readback verification.
- Added exact OpenAPI PATCH catalogue validation for /v2/user/end-user/{id}/device-access and its addDeviceIds integer array request schema.
- Added signed-in technician/delegated-OAuth requirement, current user/device revalidation, already-accessible filtering, cross-organization acknowledgement, exact-action approval and idempotency.
- Extended the NinjaOne transport for only the exact PATCH path and body; arbitrary PATCH/REST execution is not exposed.
- Extended the execution coordinator to use fresh runtime identity/policy/tool resolution when bound and to pass the authenticated principal to principal-aware verifiers.
- Added independent readback against accessibleDeviceIds; assigned IDs alone cannot satisfy verification.
- Added People/Access API routes and focused tests for identity categories, ambiguity, pagination completeness, email binding, access semantics, cross-organization guard, exact connector envelope, approval and verifier behavior.
- No database migration is required; the workflow reuses the existing tenant catalogue, tool, approval, execution and audit tables.

## APIs

- GET /api/v1/people/ninjaone/search?q={name-or-email}
- GET /api/v1/people/ninjaone/end-users/{end_user_id}/accessible-devices
- POST /api/v1/people/ninjaone/end-user-device-access/requests
- POST /api/v1/people/ninjaone/end-user-device-access/execute

## Safety boundaries

- Only end-user records support this direct device-access operation; technician, console-user and contact records cannot be targets.
- The action changes only accessibleDeviceIds; assigned-device fields are not used as a proxy.
- A different organization requires an explicit acknowledgement.
- The PATCH body contains only addDeviceIds; email is bound to the approval but is not sent to NinjaOne.
- The action is never automatically retried. Acknowledgement is not completion; independent readback is required.
- No generic PATCH tool, arbitrary endpoint or shell execution was added.
- The APIs are available; a dedicated React workspace/event-stream rendering is Phase 18.

## Validation

- Backend: **105 passed**, 92 warnings, in 12.32 seconds.
- Coverage: **72%** (5,795 statements; 1,598 missed).
- Ruff: passed.
- Alembic: passed through `0006_ninjaone_openapi_catalog`.
- pip-audit: no known vulnerabilities found.
- Frontend production build: passed.
- Both GitHub Actions jobs: passed.
- [Final GitHub Actions run 53091237591](https://github.com/amitdabhade43/Ent_Harness/actions/runs/53091237591).

**Final implementation head:** fe123ec71ac1b0469488120cdccda80a7ad501c6.
