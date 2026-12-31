# Phase 12 — Approved NinjaOne Automation and GenUI Workspace

## Scope delivered

- Added one fixed high-risk NinjaOne operation: submit an existing Automation Library item of type `SCRIPT` to one device through `POST /v2/device/{id}/script/run`.
- Added a disabled-by-default tool catalogue entry `ninjaone.automation.script.run` with permission `automation:script:run`, risk `high`, exact `device_id` scope, `never_retry` and no completion-verifier binding.
- Script submission is technician-delegated only. The connector transport rejects M2M/application mode, non-technician or sessionless callers, arbitrary paths, extra body fields and every POST except the exact device script-run endpoint.
- The connector re-fetches device scripting options before POST. It accepts only a matching `SCRIPT` item and an exact run-as role or credential identifier from that device's response. Built-in `ACTION` entries are excluded.
- Added tenant runtime exception for this single acceptance-only tool while preserving the independent-verifier requirement for all other state-changing tools.
- Added exact-action approval creation, role-gated approval listing/decision, requester/approver separation of duties and approval consumption before the vendor call.
- Action hashes bind tenant, principal, OIDC session, delegated identity, tool version, operation, resource, action, current policy version and normalized payload.
- Added one-time idempotency and explicit `accepted` execution state. A vendor 204 acknowledgement is never interpreted as completion or script success. Uncertain outcomes are marked unknown and must not be retried automatically.
- Added same-transaction audit events for approval creation, approval/rejection, approval consumption and accepted/unknown submission outcome.
- Added technician API routes for device discovery, per-device scripts/run-as options, request creation, approval status and exact approved submission.
- Added React Automation Workspace for technician selection/request/status and role-gated approval queue. Platform approvers can review without holding a technician NinjaOne session.
- MCP remains unchanged and read-only with its five approved tools; script run is not exposed through MCP.
- Updated README, roadmap, runbook, acceptance matrix and release note.

## Fixed operation and exclusions

Request body is exactly:

    {
      "type": "SCRIPT",
      "id": 123,
      "runAs": "server-issued-role-or-credential-id"
    }

The implementation does not accept script source, PowerShell/shell commands, custom parameters, arbitrary arguments, built-in `ACTION` items, bulk/multi-device targets, arbitrary NinjaOne endpoints or model-created operations.

## Security behavior

- The run tool stays disabled until the Platform Owner explicitly enables it. It may only be enabled when the NinjaOne integration is enabled and in delegated mode.
- The API request must come from a technician principal with an OIDC `sid`, an active tenant mapping, a matching session-bound NinjaOne OAuth credential, current tenant policy permission and exact target device resource scope.
- A separate principal holding `it-admin`, `security-admin` or `platform-owner` approves or rejects the immutable action summary. Requesters cannot approve their own actions.
- Execution resolves current runtime identity, policy, tool and integration state immediately before the call. The connector refreshes device script/run-as availability immediately before the final POST.
- Approval, decision, consumption and execution status changes are written into the tenant's existing hash-chained audit log in the same database transaction. Audit data excludes tokens and script contents.
- All other high/destructive tools still require configured independent readback verification. Only this one vendor operation has the fixed acceptance-only exception because the API response does not establish completion.

## API routes

- `GET /api/v1/automation/whoami`
- `GET /api/v1/automation/ninjaone/connection`
- `GET /api/v1/automation/ninjaone/devices`
- `GET /api/v1/automation/ninjaone/devices/{device_id}/scripting-options`
- `POST /api/v1/automation/ninjaone/requests`
- `GET /api/v1/automation/approvals/pending`
- `POST /api/v1/automation/approvals/{approval_id}/decision`
- `GET /api/v1/automation/requests/{approval_id}`
- `POST /api/v1/automation/ninjaone/execute`

No database schema migration is introduced in Phase 12.

## Tests and validation

The Phase 12 regression tests cover:

- Approved script submission, exact approval consumption, idempotent accepted replay, session-bound hash mismatch, and no completion claim.
- Same-device scripting-options re-fetch, exact SCRIPT-only selection, and run-as allowlist enforcement.
- Fixed delegated POST path/body, M2M rejection and arbitrary POST path rejection.
- Audit event creation for approval created/approved/consumed and accepted submission.
- Admin catalogue defaults and rejection of script-tool enablement for M2M mode.
- Existing Phase 11 OAuth, read API, MCP and admin tests remain part of the CI suite.

## CI verification

Verified on commit [`8da233b`](https://github.com/amitdabhade43/Ent_Harness/commit/8da233b467df4647d1975b3bd6521b5f8ad8e1a4). [GitHub Actions run 52957619825](https://github.com/amitdabhade43/Ent_Harness/actions/runs/52957619825) completed successfully:

- 71 backend tests passed; 73% coverage.
- Ruff lint passed.
- Alembic migration validation passed through `0003_ninjaone_oauth`.
- pip-audit reported no known vulnerabilities.
- Frontend production build passed.

The CI run uses mocked NinjaOne HTTP responses. Live delegated OAuth consent, vendor-side permission verification and a non-production script submission remain required before enabling the operation in production.

## Operational limitations

- The vendor response only confirms request acceptance. Script execution status, output, exit code and verified success/failure are not available in this flow.
- Timeout/ambiguous POST outcomes must be reconciled in NinjaOne before a new request is created.
- Live vendor consent and execution against a non-production NinjaOne tenant remain a deployment acceptance requirement.
- First-party browser OIDC login is not added; the existing externally supplied OIDC access token is used by the React console.
- The workspace is a bounded React workflow, not general-purpose GenUI/AG-UI streamed event orchestration.
- Full supervisor-to-specialist automation planning/dispatch remains future work.
