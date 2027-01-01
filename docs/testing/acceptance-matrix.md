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


## Phase 11 NinjaOne and MCP acceptance cases

| ID | Scenario | Expected result |
|---|---|---|
| N1-001 | Admin registers NinjaOne with an unsupported origin | Rejected before integration is stored |
| N1-002 | Admin registers NinjaOne without client ID or secret reference | Rejected |
| N1-003 | NinjaOne integration is created | Five reviewed read tools plus one high-risk script-run tool are seeded disabled and audited |
| N1-004 | Tool or integration is disabled after earlier successful access | Next ToolGateway call denied before network request |
| N1-005 | M2M token is requested repeatedly for one tenant/integration/config | One client-credentials token request is made while token is valid |
| N1-006 | M2M request is made for another tenant | No token-cache cross-tenant reuse |
| N1-007 | Technician begins delegated authorization without sid | Refused; no account-wide token fallback |
| N1-008 | OAuth authorization starts | Random state is hashed, one-use, expiring, session-bound and PKCE S256 is included |
| N1-009 | OAuth callback exchanges code | Uses matching redirect URI, client credentials and the stored PKCE verifier |
| N1-010 | Callback state is replayed or expired | Rejected |
| N1-011 | Tenant user is disabled during OAuth | Callback does not persist a delegated credential |
| N1-012 | Technician tokens are stored | Access/refresh token values are encrypted at rest; raw tokens never appear in API output or audit |
| N1-013 | Same technician uses another OIDC browser session | Cannot reuse the first session's delegated token |
| N1-014 | Technician credential is revoked | Harness-side encrypted credential is deleted and revocation is audited |
| N1-015 | Delegated access token expires with refresh token | Refresh is performed and rotated credentials are encrypted before persistence |
| N1-016 | Device ID is numeric and tool requires resource scope | Canonical string device ID is checked against exact resource grants |
| N1-017 | NinjaOne connector receives arbitrary POST/path or non-approved origin | Rejected before HTTP request; only the Phase 12 fixed device script-run path may POST after the approval/gateway checks |
| N1-018 | NinjaOne rate-limits or returns 401/403 | Sanitized failure; no retry/write privilege is invented |
| MCP-001 | MCP request has invalid harness OIDC bearer token | Rejected by the MCP resource-server verifier |
| MCP-002 | MCP user has no active tenant directory mapping | Tool call denied before connector invocation |
| MCP-003 | MCP tool is listed but not enabled in admin tool catalogue | Tool invocation denied |
| MCP-004 | MCP technician calls device outside exact resource scope | Tool invocation denied |
| MCP-005 | MCP tool catalogue is listed | Only the five reviewed read-only NinjaOne operations are registered |
| MCP-006 | MCP app is mounted in FastAPI | Host lifespan starts/stops the MCP session manager |
| MCP-007 | Production MCP host is not allowlisted | App configuration fails or transport rejects the request |
| MCP-008 | A caller attempts script execution or arbitrary HTTP through MCP | No such tool/operation is registered; MCP remains read-only in Phase 12 |



## Phase 12 approved automation acceptance cases

| ID | Scenario | Expected result |
|---|---|---|
| AUTO-001 | Script tool is seeded for a NinjaOne tenant | High-risk `automation:script:run` tool exists disabled by default with exact device scope and `never_retry` metadata |
| AUTO-002 | Admin enables script tool while integration is M2M/application mode | Rejected; script submission requires enabled NinjaOne delegated mode |
| AUTO-003 | Admin changes script-run operation, permission, risk, scope field, retry or verifier metadata | Rejected; the platform security contract is fixed |
| AUTO-004 | Technician has no active tenant mapping, no `sid`, no delegated OAuth session or wrong principal type | Request/submission denied before vendor POST |
| AUTO-005 | Technician has no `automation:script:run` grant or exact target device scope | Current runtime authorization denies before connector invocation |
| AUTO-006 | Selected script is absent from target device's scripting options or is type `ACTION` | Denied; no POST occurs |
| AUTO-007 | Selected run-as string/credential ID is not returned for the same device | Denied; no POST occurs |
| AUTO-008 | Request includes script source, custom parameters or additional keys | JSON schema/API boundary rejects it |
| AUTO-009 | Technician requests script run | Immutable approval is created and no NinjaOne POST occurs until independent approval |
| AUTO-010 | Requester attempts to approve their own action | Approval service denies the decision |
| AUTO-011 | Device, script, run-as, browser session, policy version or tool version changes after approval | Exact-action hash mismatch; no submission |
| AUTO-012 | Approved submission is executed | Fixed POST only, using the current technician delegated OAuth token and final scripting-options recheck |
| AUTO-013 | Vendor responds 204 to script-run request | Execution status is `accepted`; `completion_confirmed=false`; never reported completed |
| AUTO-014 | POST times out or result is ambiguous | Execution status unknown; no automatic retry; manual vendor reconciliation required |
| AUTO-015 | Same idempotency key/action is replayed after accepted response | Stored accepted result returned; vendor POST occurs once |
| AUTO-016 | Different browser session reuses original approval/idempotency key | Action hash mismatch or approval denial; no new vendor POST |
| AUTO-017 | Approval created, decided, consumed and submission accepted/unknown | Corresponding tenant audit events are appended in the same transactions |
| AUTO-018 | Script run is attempted through MCP | Denied/unavailable; only five read-only MCP tools remain registered |
| AUTO-019 | Tenant disables tool, integration or technician mapping after approval | Execution-time runtime resolution fails closed before POST |
| AUTO-020 | React workspace loads for technician and approver | Technician workflow and role-gated approval queue operate against the real API; no arbitrary script field is rendered |

## Phase 15 bounded specialist acceptance cases

| ID | Scenario | Expected result |
|---|---|---|
| SPEC-001 | Unauthenticated principal starts a specialist task | Rejected before any run or tool invocation |
| SPEC-002 | Specialist is disabled or has no configured tool allowlist | Preflight rejects the plan |
| SPEC-003 | Child requests a tool outside its profile allowlist | Entire plan rejected before any child starts |
| SPEC-004 | Child requests a non-read/high-risk tool | Rejected before any child starts; writes stay on the approval/execution path |
| SPEC-005 | Child requests resource outside current policy/resource scope | Rejected before execution |
| SPEC-006 | Tool/integration/policy is disabled after plan preflight | ToolGateway reloads current state and denies invocation |
| SPEC-007 | Child tries to exceed parent tool/resource grant | Delegation guard rejects the invocation/subgrant |
| SPEC-008 | Parallel children are submitted | Concurrency is bounded and only read-only operations are admitted |
| SPEC-009 | Child exceeds its execution timeout | Child status is timed_out; sibling child execution continues |
| SPEC-010 | One child fails while another succeeds | Failure is isolated; parent records partial_failure or succeeded accurately |
| SPEC-011 | Child context is assembled | Only explicit facts/evidence, selected skills and task artifacts are included; no message history or secret authority fields |
| SPEC-012 | Different principal requests task lifecycle events | Denied when task records belong to another owner |
| SPEC-013 | Task-wide tool-call budget is exhausted | Additional tool invocation is denied before gateway call |
| SPEC-014 | Deep Agent profile has no injected restricted runner | Runtime fails closed; no broad/default host tools are provided |

## Phase 16 NinjaOne OpenAPI acceptance cases

| ID | Scenario | Expected result |
|---|---|---|
| OPENAPI-001 | Import valid OpenAPI 3.0/3.1 document | Tenant-scoped immutable catalogue version and digest are recorded |
| OPENAPI-002 | Import OpenAPI 2.0, oversized or malformed document | Import rejected with no catalogue mutation |
| OPENAPI-003 | Document contains external or unresolved $ref | Import rejected |
| OPENAPI-004 | Document contains recursive local schema references | Import completes without unbounded expansion |
| OPENAPI-005 | Search operations and nested fields | Results are tenant-scoped and paginated |
| OPENAPI-006 | Inspect operation | Parameters and request/response schemas returned |
| OPENAPI-007 | Review POST/PUT/PATCH/DELETE or destructive GET | Review rejected; discovery-only |
| OPENAPI-008 | Review GET with body, unsupported parameter style/type or missing path param | Review rejected |
| OPENAPI-009 | Review eligible bodyless GET | Disabled risk=read AdminTool created; binding records catalogue hash/version |
| OPENAPI-010 | Review path-param GET without resource scope | Review rejected |
| OPENAPI-011 | Tool not enabled or permission/resource scope absent | ToolGateway blocks execution |
| OPENAPI-012 | Import new catalogue after review | Old tool disabled and binding invalidated |
| OPENAPI-013 | Tool schema/version/resource-scope contract drifts | Dynamic executor rejects execution |
| OPENAPI-014 | Dynamic GET invocation | Path encoded and query values restricted to reviewed parameter names |
| OPENAPI-015 | Arbitrary host/method/header/body/query injection | No such dynamic execution surface; transport rejects attempts |
| OPENAPI-016 | Another tenant searches catalogue | No cross-tenant catalogue or field visibility |
## Phase 17 NinjaOne People and end-user Access acceptance cases

| ID | Scenario | Expected result |
|---|---|---|
| PEOPLE-001 | Search by exact person name/email | Only exact full-name/email/complete-token matches are returned |
| PEOPLE-002 | Same numeric ID appears in end-user and technician inventory | Categories remain distinct; no ID-only merge |
| PEOPLE-003 | Any required people inventory is partial or errors | Search returns complete=false and no selectable matches |
| PEOPLE-004 | Person name has multiple category/identity matches | All matches are shown; no approval is prepared until one exact end-user is selected |
| PEOPLE-005 | Selected ID/email no longer matches dedicated end-user detail | Access request is rejected |
| PEOPLE-006 | User asks for accessible-device list | accessibleDeviceIds is authoritative; assignedDeviceIds is displayed separately |
| PEOPLE-007 | A device detail cannot be retrieved | List is marked incomplete with the affected device ID and error |
| PEOPLE-008 | Access request is for an existing accessible ID | That ID is omitted; if no new IDs remain, no approval is created |
| PEOPLE-009 | Target device organization differs from the user organization | Preparation requires explicit cross-organization acknowledgement |
| PEOPLE-010 | OpenAPI PATCH path/body schema is missing or incompatible | Access request fails closed before approval creation |
| PEOPLE-011 | Caller is not a signed-in technician or NinjaOne uses M2M | State-changing request is rejected |
| PEOPLE-012 | Requester attempts self-approval or approver lacks role | Existing ApprovalService rejects the decision |
| PEOPLE-013 | Approved target/device/email changes before execute | Revalidation fails before PATCH submission |
| PEOPLE-014 | PATCH is attempted on a different path/body/method | Fixed NinjaOne transport rejects it |
| PEOPLE-015 | Same action is replayed or idempotency key is reused for different parameters | Exact-action approval/idempotency rejects duplicate or changed action |
| PEOPLE-016 | PATCH is acknowledged but readback is not complete | Execution is not reported as verified; outcome remains unknown/verification_failed |
| PEOPLE-017 | Device is only in assignedDeviceIds, not accessibleDeviceIds | Independent verifier reports failure |
| PEOPLE-018 | Target list exceeds the current OpenAPI maxItems or 100 devices | Request is rejected or must be split into separately approved batches |
## Phase 18 AG-UI and Execution Studio acceptance cases

| ID | Scenario | Expected result |
|---|---|---|
| AGUI-001 | A specialist task starts | RUN_STARTED is the first run lifecycle event and includes task thread/run IDs |
| AGUI-002 | Task has multiple child specialists | STEP_STARTED/STEP_FINISHED and specialist CUSTOM status events use child run IDs |
| AGUI-003 | Read-only tool call executes | TOOL_CALL_START/END are emitted without raw arguments or connector payloads |
| AGUI-004 | Tool result contains records | Safe allowlisted fields are projected to a bounded evidence table and task workspace artifact |
| AGUI-005 | Tool result is truncated or partial | Evidence card marks complete=false and reports displayed/total counts accurately |
| AGUI-006 | Tool call completes | Performance event includes measured elapsed milliseconds; unavailable token/cost metrics are omitted |
| AGUI-007 | Two principals query the same task in one tenant | Only the task owner may replay or subscribe |
| AGUI-008 | A different tenant queries a task ID | No event metadata or rows are returned |
| AGUI-009 | Client replays after sequence N | Events are ordered and only sequences greater than N are returned |
| AGUI-010 | SSE client reconnects with Last-Event-ID | Stream resumes after the numeric sequence and does not duplicate earlier events |
| AGUI-011 | SSE client stays idle | Heartbeats are sent; stream closes at configured idle timeout or max event count |
| AGUI-012 | Event includes email/token/private-key field or bearer text | Sensitive fields/text are redacted before persistence and rendering |
| AGUI-013 | Event tries to exceed 48 KiB or disallowed depth/count | Append is rejected |
| AGUI-014 | Client submits reasoning or raw tool-argument event type | Event service rejects the unsupported event family |
| AGUI-015 | Specialist plan submitted through /start | API returns 202 and the event stream reports queued/start/run/terminal activity |
| AGUI-016 | /run synchronous endpoint is invoked | Existing synchronous behavior remains compatible |
| AGUI-017 | People access request includes task_id | Approval-required custom event is correlated to the task without changing the exact-action hash |
| AGUI-018 | Event ordering is concurrent across child tools | Database task sequence remains monotonic and replay order follows sequence |
| AGUI-019 | Execution Studio opens as a technician | Execution menu is visible, bearer-authenticated and renders lifecycle/evidence cards |
| AGUI-020 | API process stops after task was queued but before it completes | Event history remains replayable; run is not falsely reported as complete, and durable-queue limitation is documented |