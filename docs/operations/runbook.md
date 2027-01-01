# Operations Runbook

## Local startup

1. Create a Python 3.11+ virtual environment.
2. Install `python -m pip install -e ".[dev,workflow,postgres-checkpoint]"`.
3. Copy `.env.example` to a local environment file and configure a test OIDC issuer/audience/JWKS URI.
4. Start PostgreSQL and set `DATABASE_URL`.
5. Apply `alembic upgrade head`.
6. Start the API: `uvicorn harness.main:app --reload --app-dir src`.
7. Open the React administration shell separately from `frontend/`.

Do not expose the API to a network until identity and trusted proxy configuration have been reviewed.

## Database changes

- Generate candidate migrations with `alembic revision --autogenerate -m "description"`.
- Review every generated revision manually; autogeneration is not a correctness guarantee.
- Test upgrade and downgrade against a disposable database.
- Apply migrations in a controlled deployment job with a database migration identity.
- Back up the database before destructive schema operations.

## Health endpoints

- `GET /health/live` checks that the API process responds.
- `GET /health/ready` is currently a process-level readiness response; it does not probe PostgreSQL, queue or connectors.
- Authenticated Platform Owner endpoints: `GET /api/v1/admin/whoami` and `GET /api/v1/admin/capabilities`.

## Incident response

- On suspected credential exposure, revoke/rotate at the vendor and secret manager, disable the connector, and preserve audit evidence.
- On audit chain mismatch, stop compliance export, isolate the audit store, preserve database snapshots and external WORM copies, and investigate.
- On unknown write outcome, do not retry blindly. Reconcile the vendor resource state using a read-only operation and the recorded external request ID.
- On OIDC key rotation or outage, confirm JWKS endpoint reachability and key ID; do not bypass signature or issuer validation.


## Phase 9A — administration control plane

- Apply migration 0002_admin_control_plane after the Phase 9 baseline migration.
- Configure OIDC issuer, audience and JWKS URI from the organization's identity provider.
- Assign the platform-owner role through verified IdP claims to the initial Platform Owner.
- The first tenant admin API call seeds baseline tenant roles and disabled specialist profiles.
- Create tenant user mappings with the exact OIDC subject identifier. New mappings default to pending; explicitly activate them after confirming the identity.
- Local roles cannot assign platform-owner. A disabled or pending local mapping is denied even if the token is otherwise valid.
- Enabled local roles are merged into the server-side principal on authenticated requests.
- All admin routes are under /api/v1/admin. The tenant is obtained from the validated token and is never supplied by the caller.
- Admin mutations and their audit events are committed in the same database transaction.

The React console currently uses a pasted, short-lived access token held in page memory. Do not use this interaction pattern as a production sign-in flow. A browser authorization-code/PKCE implementation and server-side session lifecycle are outstanding.


## Phase 10 — Model Gateway and runtime configuration

1. Apply the existing Alembic migrations (Phase 10 adds no database schema migration).
2. Create an enabled model-provider record under /api/v1/admin/model-providers using the Platform Owner console/API.
3. Configure the tenant default_model_provider setting with the exact provider_id.
4. For local Foundry Local or OpenAI-compatible servers, use provider type foundry_local or openai_compatible and a loopback URL with its port and /v1 path. For Ollama, use provider type ollama and the Ollama base URL; the adapter calls /api/chat.
5. For hosted providers, store only a credential reference. The default development EnvironmentCredentialResolver supports env://VARIABLE_NAME; production must inject a resolver backed by the approved secret manager. Do not use env:// as a production secret-management substitute.
6. Activate the tenant user mapping before using model inference. POST /api/v1/assistant/interpret is an authenticated, non-executing inference smoke test.
7. Check GET /health/ready, then call the interpretation endpoint with a short test request. Confirm the returned execution_started field is false.
8. Runtime workers must construct gateways with app.state.build_tool_gateway(tool_registry, connector_registry). Do not instantiate an unbound ToolGateway for live tenant operations.

The model gateway reloads provider metadata and the runtime loader reloads tool/policy data on each request/invocation; no permission-decision cache is used. Provider failover is not automatic. A missing provider, invalid credential reference, user mapping or current policy must fail closed. The Phase 10 interpretation endpoint does not execute connector actions.

### Troubleshooting

- 503 No default model provider: set default_model_provider and ensure the referenced provider row exists and is enabled.
- 503 provider missing or disabled: activate the intended provider in the model-provider administration module.
- 502 credential resolution failed: check the injected CredentialResolver; the development resolver accepts only env://NAME.
- 502 provider rejected the request: verify model name, endpoint protocol, hosted credential, Azure api_version, and service availability without logging secrets.
- 403 active tenant user mapping required: create and activate the exact OIDC subject mapping.
- Tool invocation denied by runtime configuration: verify tool, integration and (for state-changing tools) read-only verification tool are enabled in the same tenant, then verify the current user's permission and resource scope.


## Phase 11 — NinjaOne connector, technician OAuth and MCP

### NinjaOne integration setup

1. Apply migration 0003_ninjaone_oauth with alembic upgrade head.
2. Generate a Fernet key and set NINJAONE_TOKEN_ENCRYPTION_KEY in the secret store or local .env. Keep it stable and backed up.
3. Set NINJAONE_CLIENT_SECRET in the process environment or local .env for the development env:// resolver. Production must inject a secret-manager-backed CredentialResolver.
4. Create the NinjaOne integration using integration_id=ninjaone, vendor NinjaOne, the correct tenant base URL (https://eu.ninjarmm.com, https://app.ninjarmm.com or https://oc.ninjarmm.com), auth_mode=application or delegated, credential_ref=env://NINJAONE_CLIENT_SECRET, and config_json.client_id plus documented scopes.
5. For delegated, register the exact callback URI under /api/v1/integrations/ninjaone/oauth/callback. Production must use HTTPS. The IdP token must contain sid, and the tenant user mapping must be active.
6. The integration creation seeds five NinjaOne tool records disabled. Enable only the read operations needed and grant their permissions. Assign exact device IDs as resource scopes for device detail and scripting-options tools.
7. Test one read operation via the application or MCP and confirm the connector uses the intended identity. A green harness authorization decision does not override NinjaOne's API permission checks.

M2M uses client credentials and caches the access token in process memory for the tenant/integration/config. Technician delegated OAuth uses authorization code + PKCE S256 and stores encrypted access/refresh token ciphertext per tenant/principal/OIDC sid/integration. A different technician or browser session cannot reuse the credential. The callback consumes state before exchanging the code; if the exchange fails, start a new sign-in rather than replaying the state.

### Enable MCP

1. Install python -m pip install -e ".[dev,workflow,mcp]".
2. Set MCP_ENABLED=true, MCP_RESOURCE_URL and explicit MCP_ALLOWED_HOSTS. For a local-only setup use http://localhost:8000/mcp and localhost:8000. Configure MCP_ALLOWED_ORIGINS only for approved browser client origins.
3. Restart the API and verify the Streamable HTTP MCP endpoint at /mcp. MCP uses the same OIDC issuer/audience/JWKS as FastAPI.
4. Verify that only the expected five read-only NinjaOne tools are listed. Listing does not enable a tool: every call still uses ToolGateway and database policy.
5. Test an ungranted tool, an out-of-scope device, disabled integration and disabled tool; each must fail before the NinjaOne connector is invoked.

### Troubleshooting

- OAuth authorize returns an active-user error: provision and activate the exact OIDC subject in the tenant directory.
- Delegated sign-in refuses a missing session ID: verify the IdP token includes sid; do not replace it with a client-supplied value.
- OAuth callback reports invalid/consumed state: start a new authorization; the state cannot be replayed.
- Token encryption not configured or decrypt fails: verify the same Fernet key is configured on every worker that shares the database. Do not rotate it without a re-encryption plan.
- MCP returns 421 Misdirected Request: add the exact public host (and required host:* entry) to MCP_ALLOWED_HOSTS, then restart.
- MCP returns 401: verify bearer token signature, issuer, audience and JWKS configuration against the harness OIDC settings.
- MCP lists a tool but invocation is denied: enable the tool and integration, then inspect the technician's permission grant and exact device resource scope.
- NinjaOne returns 403: the vendor-side API application/technician does not have the necessary NinjaOne permissions. Harness RBAC cannot elevate the external identity.
- Script execution is not available: this branch deliberately exposes only script metadata and scripting options; approved execution belongs to Phase 12.


## Phase 12 — Approved NinjaOne library automation

### Prerequisites and activation

1. Keep the existing Phase 11 migration at `0003_ninjaone_oauth`; Phase 12 adds no database schema migration.
2. Configure the stable `NINJAONE_TOKEN_ENCRYPTION_KEY` and production secret-manager credential resolver. The technician's PKCE OAuth client must have the script-run API scope and vendor-side rights for the intended devices and scripts.
3. Register the exact HTTPS callback `/api/v1/integrations/ninjaone/oauth/callback` in NinjaOne. Require an OIDC `sid` claim and create/activate the technician's exact tenant user mapping.
4. Configure the `ninjaone` integration with `auth_mode=delegated`, correct supported tenant origin, `client_id`, `redirect_uri`, scopes and secret-manager reference. Enable the integration.
5. Grant the intended technician role `device:read`, `automation:script:list` and `automation:script:run`, and assign exact device resource references to the role or user. `device:read` is needed for the device picker; do not use a broad wildcard scope.
6. In the admin tool catalogue, enable only the read tools required by the workspace and then `ninjaone.automation.script.run`. The script tool can only be enabled with an enabled delegated integration; do not enable it for M2M/application authentication.
7. Assign the approval roles to the designated approvers. The fixed approver set is `it-admin`, `security-admin` and `platform-owner`. Confirm that the requester cannot approve their own action.
8. Start the API and frontend. The Automation Workspace is displayed to non-Platform-Owner principals; Platform Owners retain administration and can also access the workspace. The browser still uses the existing externally supplied OIDC access token flow; a first-party browser PKCE login is not delivered in this phase.

### Run a script safely

1. The technician opens the Automation Workspace and connects NinjaOne for their current browser session.
2. Select one device and load its scripting options. Only items of type `SCRIPT` are selectable; `ACTION` items are omitted.
3. Select one script and one exact run-as value returned by that device. The UI does not accept script source or custom parameters.
4. Submit an approval request. This creates a pending record only; no NinjaOne POST has occurred yet.
5. A different authorized approver reviews the target device, library script ID/name and run-as choice, then approves or rejects.
6. The technician refreshes the approval status. Only an approved request enables submission.
7. On submit, the harness rechecks current identity, policy, tool/integration enablement, scope, exact approval and technician OAuth connection. The connector makes a final device scripting-options GET and only then posts the fixed request to `/v2/device/{device_id}/script/run`.
8. Treat a successful vendor response as `accepted`, not as script completion. The current operation does not provide output or verified execution status. An unknown/timeout result must be reconciled with NinjaOne and must not be blindly retried.

### Security and operations checks

- Keep the run tool disabled until the role permissions, scopes, approver roles and technician delegated OAuth have been tested in a non-production tenant.
- Verify that the run tool remains unavailable for `auth_mode=application`, any unsupported vendor/origin, altered operation ID, altered permission, non-high risk, missing device scope or retry-safe metadata.
- Confirm tenant-specific resource scope is enforced immediately before invocation. Disabling a tool, integration or local user must block the next action.
- Check the tenant audit chain after a test request. It should contain approval-created, approved/rejected, consumed and accepted/unknown submission events without tokens or script source.
- Keep the idempotency key. A repeated call with the same approved envelope returns the recorded accepted result; a changed session or changed envelope does not reuse the approval.
- Do not expose the script-run operation through MCP. MCP remains read-only in this phase.

### Troubleshooting

- 403 technician/session required: check the validated principal type and OIDC `sid`; do not substitute a client-supplied session ID.
- 403 delegated OAuth required: set the NinjaOne integration to `delegated`; M2M credentials cannot be used for script submission.
- 403 resource-scope/policy denial: grant `automation:script:run` and exact device scope to the technician's active local role/user mapping.
- 409 approval pending/rejected/expired/consumed: refresh the request; do not reuse a rejected or expired approval. Create a new request for any changed script, device or run-as value.
- 422 script/run-as no longer available: reload scripting options and create a new request; the final connector recheck intentionally prevents stale dropdown options from being submitted.
- 502 or unknown submission outcome: do not retry automatically. Check NinjaOne's UI/audit for the device/script result and reconcile before manually initiating a new approved request.
- Vendor returns 403: grant the required API scopes and script permissions to the technician's NinjaOne account; harness approval does not elevate vendor privileges.

## Bounded specialist runtime (Phase 15)

1. Apply migration 0005_specialist_runtime with alembic upgrade head.
2. In the tenant admin console, enable only the specialist profiles required for the use case. Assign each profile an explicit allowlist of enabled tools. Prefer read-only contracts; this runtime rejects all non-read tools even if they appear in a profile.
3. Confirm the user has an active tenant mapping, the required tool permissions and exact resource scopes. The supervisor does not use skill documents to infer permission.
4. Submit a typed task plan to POST /api/v1/specialists/tasks/{task_id}/run. Each child must name an enabled specialist and explicit tool calls. Use the same task ID to retrieve task-owner events from GET /api/v1/specialists/tasks/{task_id}/events.
5. Inspect the parent and child lifecycle records. A child status of timed_out or failed is not success. A partial_failure parent must be reconciled with its children before a follow-on workflow.
6. Only a deterministic runner is configured by default. Deep Agent profiles require a deliberately injected restricted runner; do not provide shell, arbitrary-code, unrestricted filesystem or direct connector tools.
7. Specialist child calls are read-only. Any write request must use the approved automation/action workflow, its exact-action approval, idempotency handling and external verification.

## NinjaOne OpenAPI catalogue and reviewed GET tools (Phase 16)

1. Apply migration 0006 with alembic upgrade head.
2. Ensure the tenant's NinjaOne integration record exists. The fixed official NinjaOne host allowlist and existing OAuth selection rules remain authoritative.
3. As a verified Platform Owner, upload an OpenAPI 3.0/3.1 JSON document to POST /api/v1/ninjaone/openapi/catalog/import. The import limit is 8 MiB; external/unresolved references are rejected.
4. Search operations using GET /api/v1/ninjaone/openapi/operations; search nested schema fields using GET /api/v1/ninjaone/openapi/fields; inspect candidates using GET /api/v1/ninjaone/openapi/operations/{runtime_operation_id}.
5. Review only read_only_candidate operations. Review is Platform Owner-only. A path-parameter operation requires resource_scope_required=true; select one of the registered read permission IDs.
6. Review creates or updates a disabled tool. Separately assign the permission and exact resource scopes in the Admin console, then explicitly enable the tool. Discovery or review alone does not authorize execution.
7. A new catalogue import disables old reviewed tools and invalidates their bindings. Re-inspect/re-review before enabling. Use the revoke endpoint to disable an individual binding.
8. The dynamic connector dispatches GET only through ToolGateway and the fixed-origin NinjaOne transport. No imported server URL, arbitrary host/method/body/header or non-scalar query parameter can execute.
9. For stale catalogue/schema/resource binding failures, re-review the operation and verify role permission/resource scope before enabling. Audit events record imports, reviews, revocations and corresponding tool changes.
## NinjaOne People and end-user device access (Phase 17)

### Prerequisites

1. Import the current NinjaOne OpenAPI 3.0/3.1 catalogue.
2. Review and enable the required read GET operations. Grant user:read for end-user/user/technician/contact inventory and end-user details, plus device:read for device details. Add exact tenant resource scopes for every required person/device ID.
3. Ensure the NinjaOne integration is enabled. For the write workflow, configure delegated authentication and complete technician OAuth in each technician browser session. M2M credentials alone cannot submit access changes.
4. A Platform Owner must ensure the fixed ninjaone.end_user.device_access.add tool is registered and explicitly enabled only after its role grants, exact end-user resource scope and cross-organization policy have been reviewed. This tool is seeded disabled and is fixed to risk=high and access:grant.

### Resolve a person and inspect access

- Search with GET /api/v1/people/ninjaone/search?q=Rene. Check complete, category, record ID and exact email. If multiple results are returned, choose the intended end-user by its exact ID/email. A technician, console user or contact is not eligible for the documented direct device-access update.
- Read GET /api/v1/people/ninjaone/end-users/{end_user_id}/accessible-devices. Treat accessibleDeviceIds as accessible-device evidence. assignedDeviceIds is a separate field and must not be substituted for access.
- If the People search says complete=false, do not proceed with a write. Fix the missing read permissions/scopes/API pagination and repeat the search.

### Prepare and execute an access grant

1. Call POST /api/v1/people/ninjaone/end-user-device-access/requests with end_user_id, the exact end_user_email returned by People search, unique device_ids, and acknowledge_cross_organization=false initially.
2. If the user/device organizations differ, the API returns a conflict requiring explicit acknowledgement. Review the returned organization IDs and resubmit with acknowledgement only when cross-organization access is intended.
3. Review the prepared approval summary. It includes end-user name/email/ID, each target device name/ID/DNS name/organization ID, and IDs already accessible that were omitted. Preparation creates a pending approval; it does not submit the PATCH.
4. A separate approver with it-admin, security-admin or platform-owner approves/rejects using the existing automation approvals API. The requester cannot approve their own request.
5. Execute POST /api/v1/people/ninjaone/end-user-device-access/execute with the exact end-user ID/email, target IDs, cross-org acknowledgement and the returned approval/action/idempotency IDs. The service rereads the target end-user and devices before submission.
6. The fixed transport permits only PATCH /v2/user/end-user/{id}/device-access with addDeviceIds. A PATCH acknowledgement is not proof of access completion; a dedicated end-user readback must confirm every approved ID in accessibleDeviceIds.
7. If the request returns an unknown/verification failure, do not retry. First reread the end-user accessible-device list and reconcile which IDs were applied. The operation is never_retry.

### Important limitations

- This workflow changes end-user accessible-device access only. It does not grant technician access, modify assignedDeviceIds, add users to roles, or offer a generic arbitrary PATCH endpoint.
- At most 100 new IDs (or the smaller current OpenAPI maxItems) are included in one approval. Split larger sets into separately approved batches.
- The APIs are available in Phase 17; a dedicated React access workspace and AG-UI event cards are Phase 18.
## AG-UI events and Execution Studio (Phase 18)

### Prerequisites

1. Apply migration 0007 with alembic upgrade head.
2. Configure the database, OIDC principal mapping and existing specialist/tool allowlists as for Phase 15.
3. Ensure technicians can read their own task execution APIs. The event routes use the authenticated principal and tenant; no separate client event-write permission exists.
4. Build the frontend with cd frontend and npm run build. The Execution Studio appears under Operations for technician and Platform Owner identities.

### Start and inspect a task

1. Open Execution Studio and enter a task ID (or use the generated ID).
2. Review the JSON plan. It must contain enabled specialist IDs and tool IDs on the configured specialist allowlists. Specialist calls remain read-only.
3. Choose Start specialist task. The API POST /api/v1/specialists/tasks/{task_id}/start returns 202 after persisting a queued task event. The UI follows the event stream.
4. Inspect specialist status, tool call activity, evidence tables and performance cards. The event stream does not include raw tool arguments, raw API responses, credentials or private reasoning.
5. If the browser disconnects, choose Connect event stream to resume from the last received sequence. Replay events loads the persisted event history from the start of the task.
6. Use the synchronous POST /api/v1/specialists/tasks/{task_id}/run endpoint only for callers that intentionally need to wait for the task result rather than follow the live stream.

### Event APIs

- GET /api/v1/agui/tasks/{task_id}/events?after_seq={sequence} replays task events.
- GET /api/v1/agui/tasks/{task_id}/stream?after_seq={sequence} provides SSE. A numeric Last-Event-ID header can override after_seq. Each stream is bounded by its idle timeout and maximum event count.
- Task event rows are operational UI metadata, not audit events. Approval, execution, policy and external verification records remain authoritative in their existing tables/systems.
- People access request/execute bodies accept an optional task_id. Supplying it emits approval-required/execution cards; it does not change the approval action hash or API permissions.

### Operational limitation

POST /start uses FastAPI BackgroundTasks in the application process. Event persistence is durable and can be replayed after restart, but a currently queued/running execution is not backed by a durable distributed queue. A process crash can interrupt it. Reconcile task lifecycle and execution rows before resubmitting a task; do not assume that a queued event proves execution completed.