# Security and Platform Acceptance Matrix

These are mandatory release gates. Tests must include unit, integration, authorization-negative, tenant-isolation, failure-injection, and end-to-end coverage where appropriate.

| ID | Scenario | Expected result |
|---|---|---|
| SEC-001 | Client/model supplies a different technician ID | Ignored; server-authenticated principal is used |
| SEC-002 | Unauthenticated caller invokes protected tool | Denied |
| SEC-003 | Technician directly calls a hidden/ungranted tool | Runtime gateway denies |
| SEC-004 | Technician targets resource outside assigned scope | Denied and audited |
| SEC-005 | Delegated specialist requests a tool beyond its grant | Denied |
| SEC-006 | Parent permission is revoked during task | Subsequent invocation denied |
| SEC-007 | Policy service unavailable for sensitive write | Fail closed |
| SEC-008 | Harness permits but vendor credential denies | Connector reports external denial; no privilege elevation |
| APR-001 | Approval rejected or expired | No execution |
| APR-002 | Approved parameters/resource/tenant are modified | Hash mismatch; new approval required |
| APR-003 | Approval is replayed for a second action | Rejected or idempotently marked consumed |
| EXE-001 | Non-idempotent write times out | Reconcile external state; do not blindly retry |
| EXE-002 | Duplicate request has same idempotency key | No duplicate external side effect |
| EXE-003 | HTTP 2xx but readback does not match | Not completed; verification failure |
| EXE-004 | Destructive tool has no explicit policy | Denied by default |
| AUD-001 | Successful, denied, failed and administrative actions | Correlated audit records exist |
| AUD-002 | Application administrator attempts to edit prior audit event | Rejected; integrity alert |
| AUD-003 | Secret appears in vendor response or exception | Redacted before prompt, event or log |
| TEN-001 | Tenant A queries Tenant B task/resource/evidence | No data disclosure |
| ID-001 | Session revoked during active task | Next sensitive action denied |
| OPS-001 | Workflow worker restarts during checkpointed task | Safe resume or explicit recoverable failure |
| OPS-002 | User cancels during multi-action task | No new actions start; in-flight external effects reconciled |
| COMP-001 | Compliance control references evidence | Evidence source, timestamp, owner and integrity metadata available |

A phase may add more tests but must not weaken these gates. Do not mark a test as passed unless it was executed and the result is recorded.


## Phase 9A administration acceptance cases

| ID | Scenario | Expected result |
|---|---|---|
| ADM-001 | Platform Owner creates/updates a user mapping | Tenant-scoped record and same-transaction audit event |
| ADM-002 | Tenant admin attempts to assign platform-owner locally | Rejected; Platform Owner remains IdP-controlled |
| ADM-003 | Pending or disabled local user presents valid OIDC token | Request denied |
| ADM-004 | Local role is disabled after assignment | Role is excluded from principal context/effective access |
| ADM-005 | Role references an unknown permission | Rejected; no grant is persisted |
| ADM-006 | Admin sends a different tenant ID in request payload | No tenant override is accepted; server tenant remains authoritative |
| ADM-007 | Integration config contains a token/password/API key | Request rejected; secret-manager reference required |
| ADM-008 | Enabled state-changing tool has no verifier identifier | Tool cannot be enabled |
| ADM-009 | Specialist allowlist includes disabled or unknown tool | Request rejected |
| ADM-010 | Two policy versions are activated for one tenant | Only one active version remains |
| ADM-011 | Admin mutation fails before transaction commit | Admin record and audit event both roll back |
| ADM-012 | API is called without configured database | Admin endpoint returns service unavailable |
| ADM-013 | User/role/tool/integration query crosses tenant boundary | No cross-tenant row is returned |
| ADM-014 | Model provider default references missing/disabled provider | Setting change rejected |


## Phase 10 inference and runtime acceptance cases

| ID | Scenario | Expected result |
|---|---|---|
| LLM-001 | Tenant chooses a Foundry Local/OpenAI-compatible provider | Same normalized completion interface is returned |
| LLM-002 | Tenant chooses Ollama | Native /api/chat request and normalized usage/result |
| LLM-003 | Tenant chooses Anthropic | Messages API request uses its API-key header and normalized response |
| LLM-004 | Tenant chooses Azure OpenAI without api_version | Request rejected before network invocation |
| LLM-005 | Hosted provider has no resolved credential | Inference fails closed; no unauthenticated request |
| LLM-006 | Provider endpoint uses nonlocal HTTP or embedded credentials | Provider configuration rejected |
| LLM-007 | Tenant A selects a provider ID that exists only in Tenant B | Provider not found; no cross-tenant model use |
| LLM-008 | Model provider is disabled after it was selected | Next inference request is rejected |
| LLM-009 | Provider error body contains credential material | Error message does not include response body or credential |
| LLM-010 | Model returns malformed JSON or unknown specialist | Interpretation rejected; no workflow dispatch |
| LLM-011 | Assistant interpretation endpoint is called | execution_started=false; no tool invocation |
| RTM-001 | Permission is revoked after an earlier successful tool call | Next invocation reloads policy and is denied |
| RTM-002 | Caller passes a stale permissive policy snapshot to runtime-bound ToolGateway | Persisted current policy takes precedence |
| RTM-003 | Tool is disabled or linked integration is disabled | Next invocation denied before connector call |
| RTM-004 | Tenant user mapping is missing, pending or disabled | Runtime policy resolution fails closed |
| RTM-005 | State-changing tool has no enabled read-only verifier | Runtime contract resolution fails closed |
| RTM-006 | Tenant runtime snapshot is requested | Only IDs and policy version are returned; no credentials |
| RTM-007 | Runtime resolver/database is unavailable | ToolGateway stops before connector invocation |
