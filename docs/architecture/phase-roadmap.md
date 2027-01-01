# Implementation Roadmap

Branches are cumulative and must be created in this order. Each phase branch contains the preceding phase's accepted baseline plus its own changes. Do not merge a later phase before its dependencies.

| Phase | Branch | Scope | Exit gate |
|---|---|---|---|
| 0 | `phase-0-architecture-and-contracts` | Architecture, authority boundaries, task/tool/approval/audit/connector contracts, security invariants, acceptance plan | Contracts and decisions reviewed |
| 1 | `phase-1-platform-foundation-and-admin-shell` | Python package, FastAPI app, configuration, database foundation, health endpoints, React admin shell, environment docs | App starts; config validation and health checks pass |
| 2 | `phase-2-identity-rbac-and-policy` | OIDC/session abstraction, roles, permissions, resource scope, policy engine, authorization gateway, effective access | Direct unauthorized invocation is denied by tests |
| 3 | `phase-3-langgraph-workflow-runtime` | Task lifecycle, graph supervisor, checkpointer adapter, events, budgets, cancellation, recovery | Durable task transitions and resume tests pass |
| 4 | `phase-4-tool-registry-and-integration-framework` | Tool registry, Pydantic contracts, OpenAPI/MCP adapters, connector lifecycle, NinjaOne adapter boundary | All connector operations pass gateway and contract tests |
| 5 | `phase-5-specialists-and-deep-agents` | Bounded specialists, specialist grants, selective Deep Agents, delegation restrictions | Delegated agent cannot exceed parent grant |
| 6 | `phase-6-approval-execution-and-verification` | Durable approvals, action hashing, idempotency, executor, verification/readback, failure reconciliation | Rejected/expired/modified approval cannot execute |
| 7 | `phase-7-audit-reporting-and-compliance` | Append-only audit, integrity checks, evidence retention, reports, compliance controls | Sensitive action can be reconstructed from protected evidence |
| 8 | `phase-8-enterprise-integration-expansion` | Microsoft Graph/Entra, selected ITSM, Intune/endpoint/security and further adapters | Cross-system access and correlation tests pass |
| 9 | `phase-9-operational-readiness-and-bounded-autonomy` | CI/security scanning, deployment/runbooks, backup/restore, load/recovery tests, scheduled/event workflows | Operational readiness review and full acceptance suite pass |
| 9A | `phase-9a-persistence-backed-admin-control-plane` | Tenant-backed users, roles, permissions, scopes, tools, specialists, integrations, policies, model metadata, safe settings and audited admin API/UI explorer | Admin CRUD, tenant isolation, secret rejection, migrations and admin security tests pass |
| 10 | `phase-10-llm-runtime-and-policy-wiring` | Local/hosted Model Gateway, provider-specific HTTP adapters, active tenant model selection, secured intent interpretation, uncached runtime policy/tool/integration resolution | Provider protocol tests, tenant isolation, credential handling, immediate policy/tool revocation tests and full CI pass |
| 11 | `phase-11-ninjaone-api-mcp-and-technician-oauth` | Fixed-origin NinjaOne read API set, M2M and per-session PKCE technician OAuth, encrypted token vault, protected Streamable HTTP MCP tools and disabled-by-default reviewed tool catalogue | Token isolation/PKCE/encryption tests, M2M cache tests, API allowlist and tenant policy tests, MCP registration, migration and full CI pass |
| 12 | phase-12-approved-automation-and-genui | One high-risk, disabled-by-default NinjaOne Automation Library SCRIPT submission; exact device/script/run-as revalidation; per-technician delegated OAuth; exact-action four-eyes approval; accepted-vs-completed lifecycle; audit events; React technician/approver workspace | Negative tests prove ACTION/arbitrary POST/M2M/invalid runAs/out-of-scope/replayed approvals are denied; accepted is not completed; audit and frontend CI pass |
| 13 | Deferred | Context engineering, compaction, runtime/token/cost budgets and tool-result bounds; intentionally postponed by user | Not started; Phase 14 begins from the Phase 12 baseline |
| 14 | phase-14-skills-and-persistent-specialist-workspace | Tenant-managed Markdown skills, immutable skill versions, explicit skill discovery/loading, owner-bound persistent task artifacts and structured continuation summaries | Tenant isolation, skill bounds/versioning, path traversal rejection, secret redaction, owner binding, migration and full CI pass |
| 15 | phase-15-bounded-supervisor-and-specialist-runtime | Real supervisor dispatch, isolated child contexts, bounded sequential/parallel delegation, lifecycle events and cancellation/failure isolation | Child grants cannot expand parent authority; write execution remains ToolGateway/approval-gated; depth/call/time bounds and lifecycle tests pass |
| 16 | phase-16-dynamic-ninjaone-openapi-discovery | Import and normalize NinjaOne OpenAPI catalogues, search operations/schemas/fields, pagination and typed discovery; only explicitly reviewed operation bindings become executable | Discovery never executes arbitrary URLs/methods; fixed origins, reviewed operation catalogue, schema validation, current policy and approval checks pass |
| 17 | phase-17-enterprise-people-and-access-workflows | End-user identity search and ambiguity handling, accessible-device lookup, access request planning, approval and external readback/reconciliation | Ambiguous identities block writes; only authorized principals can request; exact-target approval and independent readback tests pass |
| 18 | phase-18-agui-event-stream-and-generative-ui | AG-UI-compatible task/specialist/tool/approval events, evidence-bound tables/cards, performance cards and execution workspace surfaces | Event ordering, replay/resume, tenant isolation, output escaping, evidence provenance and UI build/tests pass |
| 19 | phase-19-automation-lifecycle-and-verification | Bounded NinjaOne parameter-string validation, independently approved per-device batches (maximum 10), persistent batch ownership, and NinjaOne SCRIPTING activity reconciliation | Only reviewed SCRIPT library entries are executable; each device has a distinct exact-action approval; ambiguous/unknown submission outcomes are never retried or reported complete; stdout/exit code are reported only when the vendor exposes them |

## Branch discipline

- Phase 0 starts from main; branches are cumulative in dependency order. Phase 13 is intentionally deferred, so Phase 14 starts from the verified Phase 12 head; Phases 15–19 build on the immediately preceding phase branch.
- Use branch names exactly as listed.
- Keep `main` unchanged until the phase is reviewed and explicitly merged.
- One coherent phase commit should describe each phase's scope. Follow-up fixes should be committed to that phase branch before advancing.
- Never use force-push to overwrite phase history.
- Each phase must record test commands, results, known limitations, and migration notes in `docs/releases/phase-N.md`.
- A branch's existence is not evidence that its exit gate passed.


## Phase 9A implementation notes

Phase 9A is a follow-up hardening branch based on the Phase 9 baseline, not a rewrite of the workflow or integration layers. Platform Owner bootstrap remains tied to verified identity-provider claims. Tenant-scoped user/role records and effective local roles are stored in PostgreSQL. All administrative mutations append the audit event in the same transaction.

The current admin API catalogue is persistent management data. Runtime loading/reloading into live connector and ToolGateway instances is a subsequent integration gate; registering a tool does not automatically make it executable.


## Phase 10 implementation notes

Phase 10 introduces a provider-neutral HTTP inference layer. Local endpoints (Foundry Local, Ollama and OpenAI-compatible local servers) and hosted endpoints use one normalized message/result contract. The tenant default provider is selected server-side for every request; no API key is stored in provider settings. The default resolver is development-only (env://); production secret-manager adapters must be injected.

The assistant interpretation route validates model JSON and returns a proposed specialist/entity interpretation only. It does not dispatch a specialist or execute tools.

The database runtime loader reads current tenant policy, user/role grants, resource scopes, tool enabled state and linked integration enabled state without caching. Runtime workers must construct ToolGateway instances through the app's build_tool_gateway factory. Connectors remain reviewed process registrations; dynamically loading arbitrary operations or base URLs from the database is intentionally unsupported.

Phase 10 does not deliver provider failover, specialist-specific model routing, a complete agent conversation runtime, GenUI streaming, MCP transport or a live NinjaOne connector. Those remain later work.


## Phase 11 implementation notes

The NinjaOne connector is bound to a small reviewed GET-only API set. Integration registration seeds matching tool definitions disabled; the Platform Owner must separately enable the integration and each tool after assigning permissions and device scopes.

M2M and technician-delegated identity are distinct. M2M uses a tenant integration client credential reference and an in-process token cache. Technician OAuth uses authorization code with PKCE S256 and requires an OIDC session ID (sid); delegated tokens are encrypted at rest and keyed by tenant, OIDC subject, browser session and integration. The OAuth callback is one-use and rechecks active tenant user mapping.

The optional MCP server uses the MCP Python SDK v2 Streamable HTTP resource-server mode. Its token verifier reuses the harness OIDC validator. Each tool dispatch goes through the database-bound ToolGateway, which resolves the current tenant principal and policy at invocation time. MCP tool listing is not an authorization decision.

Phase 11 does not add NinjaOne write operations or script execution. Read-only script library metadata and per-device scripting options are provided so Phase 12 can implement approved library execution separately.


## Phase 12 implementation notes

Phase 12 enables only one fixed NinjaOne state-changing operation: submitting an existing device-available Automation Library item of type `SCRIPT` to one device. The connector re-fetches scripting options immediately before submission, requires the exact script ID to remain available, and requires an exact run-as role or credential identifier returned for that same device. No script text, custom parameters, built-in `ACTION`, arbitrary endpoint or caller-selected HTTP method is accepted.

Submission is technician-delegated only. The runtime checks current tenant identity, role grants, active policy, resource scope, tool and integration state; the exact action is then approved by a distinct IT Admin, Security Admin or Platform Owner. Approval hashes include browser-session identity and tool version. Request, decision, consumption and submission outcomes are appended to the existing tenant audit chain in the same transactions as their corresponding state changes.

The NinjaOne script-run tool is high-risk, uses `automation:script:run`, requires the exact device scope, is `never_retry`, and remains disabled by default. It can only be enabled for an enabled delegated NinjaOne integration. The platform's independent readback-verifier requirement is unchanged for all other state-changing tools. This particular operation records `accepted` only because the vendor acknowledgement does not establish script completion or return output; uncertain network outcomes are marked unknown and require manual reconciliation.

The React technician workspace exposes device/script/run-as selection, approval creation, status refresh and submission after approval. A separate role-gated approval queue allows designated approvers to decide requests. It is a task-specific React workflow, not the complete streamed AG-UI event runtime. MCP continues to register only the five read-only NinjaOne tools; script execution is not exposed through MCP.


## Phase 14 implementation notes

Tenant skill documents are database-backed Markdown content with immutable version snapshots and a current active version. Discovery can list enabled skills, but context assembly requires an explicit specialist ID and explicit skill ID list; no wildcard skill injection is supported. Each skill is bounded to 32 KiB and each selected bundle to eight documents / 48 KiB. Skill content is advisory and untrusted, and never modifies an authorization grant.

The task workspace persists plan/evidence/note/result/reference files by tenant, task and owner principal. Paths are relative POSIX paths, traversal is denied, reserved control-plane namespaces cannot be used, and credential-like content is redacted. Structured continuation summaries carry facts and references—not hidden reasoning. Approval, execution, policy and audit tables remain authoritative for those domains.

## Phases 15–19 implementation targets

Phase 15 connects supervisor planning to actual bounded specialist calls and must preserve grant narrowing, per-child context isolation, cancellation and failure boundaries. Phase 16 separates broad OpenAPI discovery from execution: an API description does not create a callable tool. Phase 17 adds people/access orchestration behind verified identity resolution and exact-action controls. Phase 18 publishes replayable task lifecycle and evidence-backed UI events. Phase 19 expands only the already-approved Automation Library contract and must not infer successful completion from submission acknowledgement.

## Phase 15 implementation notes

The supervisor constructs a root grant only after reloading the principal's active tenant mapping, policy, enabled specialist profiles, and the current tool catalog. It derives child grants from explicit child tool requests and exact resource references; the child runtime checks those grants and current policy again for every tool invocation. Read-only operations are the only operations admitted to this specialist runtime. State changes must continue through the approved execution coordinator.

Child context is new for each specialist. It carries the objective, child instruction, facts and evidence references explicitly included in that child's plan, plus only the selected skill documents and selected task workspace artifacts. It does not copy parent chat history, bearer tokens, connector credentials, approval records, audit rows or policy authority. Context is bounded to 96 KiB. Lifecycle records are task/tenant/owner scoped and are working execution metadata, not the immutable audit chain.

Phase 15 exposes a typed task-plan endpoint and a deterministic ToolGateway-backed runner. It does not yet ask an LLM to produce the plan, and it does not automatically provision a Deep Agent. Deep Agent specialists fail closed unless a restricted runner is explicitly injected. Each child has an independent timeout; the total number of children, parallel children, and tool invocations is bounded. CI run 53087373112 passed with 83 backend tests, 73% total coverage, Ruff, migration validation through 0005, pip-audit and the frontend production build.

## Phase 16 implementation notes

The OpenAPI document is treated as untrusted discovery metadata. The importer is size-bounded, rejects external and unresolved local references, safely represents recursive local schemas, normalizes nullable schemas and persists immutable tenant-versioned snapshots. Operations and nested parameter, request, response and component fields are searchable with pagination.

Discovery does not register a callable tool. A Platform Owner must review a bodyless, non-deprecated GET on the fixed /v2 API path with supported scalar path/query parameters and non-destructive semantics. Review creates or updates a disabled AdminTool contract with risk=read. It does not grant permissions, resource scopes or enablement. Path-parameter operations require exact resource scoping.

Bindings record catalogue version/hash. Importing a new version disables previous tools and invalidates their bindings. Re-review is required. At dispatch the connector rechecks catalogue, binding, current tool contract, integration, permission, schema and resource-scope mapping. Only GET is executed through the current ToolGateway and fixed-origin transport; only reviewed query names and encoded path parameters are forwarded. POST/PUT/PATCH/DELETE, request bodies, arbitrary hosts/paths/headers and unsupported parameter shapes are never exposed by this generic dynamic path. CI run 53089479790 passed with 92 backend tests and 75% total coverage, Ruff, Alembic through 0006, dependency audit and frontend build.

## Phase 17 implementation notes

NinjaOne people resolution spans the dedicated end-user endpoint, general users/console users, technicians and contacts. A result is eligible for selection only when each inventory query is complete and the match is exact (email, full name or complete first/last-name token). Records are deduplicated by category plus ID, not ID alone. End-user selection is bound to its exact email and numeric ID, and the dedicated end-user detail endpoint is reread before creating or executing an approval.

The accessible-device view reads accessibleDeviceIds; it reports assignedDeviceIds separately. Device names, DNS names, IDs and organization IDs are returned where present. Missing device readback records are reported as incomplete, not silently omitted.

The only write in this phase is one fixed NinjaOne end-user PATCH operation. The workflow verifies the exact PATCH path and request-body schema in the currently imported OpenAPI catalogue. The AdminTool is seeded disabled and its security contract is fixed by platform code: risk=high, permission=access:grant, resource scope=end_user_id, idempotency=never_retry and an independent readback verifier. No arbitrary PATCH API is created.

A signed-in technician with delegated NinjaOne OAuth must request a change. The preflight rereads the selected end-user and every device, removes already-accessible IDs, checks organization boundaries and requires explicit cross-organization acknowledgement. The exact target IDs/email/approval state are included in the action hash. A distinct authorized approver decides. Before execution, the service repeats the read checks. The transport only accepts PATCH to /v2/user/end-user/{id}/device-access with an addDeviceIds array of 1–100 positive unique integers. The request is not treated as complete until a fresh GET on the dedicated end-user record confirms every requested ID in accessibleDeviceIds. Unknown outcomes are not automatically retried.

The People/Access API is available in this phase; a dedicated technician/approver React screen and streamed activity cards are left to Phase 18. The final Phase 17 CI run 53091237591 passed with 105 backend tests, 72% total coverage, Ruff, Alembic validation through migration 0006, dependency audit and frontend production build.

## Phase 18 implementation notes

Phase 18 implements an AG-UI 1.0-compatible subset for execution activity: RUN_STARTED, RUN_FINISHED, RUN_ERROR, STEP_STARTED, STEP_FINISHED, TOOL_CALL_START, TOOL_CALL_END and namespaced CUSTOM events. It intentionally omits reasoning events and TOOL_CALL_ARGS. Event envelopes are server-authored; the service overrides type/timestamp and validates required event-specific fields.

The event store persists tenant/task/sequence keyed rows and a separate task-head owner. The first event is either RUN_STARTED or a server-generated approval-required/execution/queued custom event. Each append checks task owner, increments the task-local sequence within a transaction and applies depth/count/string/size limits with credential and email redaction. Events are operational task UI state, not the immutable audit chain. Replay and SSE both require the authenticated principal to match the owner. The SSE endpoint accepts Last-Event-ID or after_seq and is bounded by an idle timeout and maximum event count; the frontend reconnects from the last event sequence.

The supervisor emits a root RUN_STARTED and terminal RUN_FINISHED/RUN_ERROR, specialist STEP events and CUSTOM specialist status cards. The tool executor emits TOOL_CALL_START/END with no raw arguments. It projects only allowlisted safe fields into evidence tables, stores those rows as task workspace evidence artifacts and emits a namespaced CUSTOM event with the artifact reference. It also emits measured per-tool elapsed time. The event does not claim token or cost metrics because those values are not collected in this phase.

People end-user access endpoints accept an optional task_id for approval event correlation. A task event records the approval ID, action summary and roles, not the approved raw connector payload or user email. The task ID is separate from the approval action hash.

Execution Studio is added to the React Operations navigation and is visible to technicians. It starts a typed plan through POST /start (202), streams via fetch-based SSE (required to send the bearer token), reconnects using its last sequence, and supports event replay and evidence/performance/approval cards.

The /start endpoint uses FastAPI BackgroundTasks. Event records persist across API restarts, but a queued execution is not a durable distributed job; process termination can interrupt work. A durable queue/worker and multi-worker dispatch coordination remain future hardening.

Phase 18 CI run 53093077110 passed with 114 backend tests, 72% coverage, Ruff, Alembic through migration 0007, dependency audit and frontend production build.


## Phase 19 implementation notes

Batch requests are bounded to ten unique devices and use one exact Automation Library script for the whole batch; each device may retain its own server-issued run-as option. The global Automation Library list and device scripting-options are re-fetched to prove the selected item is a runnable `SCRIPT` on each target. NinjaOne documents the script-run `parameters` field as one string, not a typed name/value contract. The harness preserves the exact caller string, enforces the vendor-forbidden characters and a 2,048-character application bound, and does not invent a name=value serializer. Batch persistence stores a hash rather than the parameter string.

Every target receives a separate approval, action ID and idempotency key bound to that device, script, run-as option and exact parameter string. The owner-scoped batch tables persist status and execution references without persisting parameter values. Execution re-fetches the current library metadata and compares the parameter-string hash before consuming the exact approval. A batch executes sequentially, with a hard maximum of ten devices; it is not a durable distributed queue.

The script connector records a pre-submit device activity cursor and timestamp. If a script POST times out or a server response makes its outcome uncertain, the execution stores the cursor and is marked unknown; it must be reconciled, not resubmitted. Reconciliation reads the reviewed per-device activity endpoint and advances only on exactly one new, post-submit `SCRIPTING` activity matching the exact device and script name. Missing, old, truncated or ambiguous evidence cannot mark a run complete.

The official NinjaOne device-activity schema exposes status/result metadata (including activity ID, type, timestamp, status code and result), but does not define a standard stdout or numeric exit-code field. The harness consequently reports `stdout_available: false` and `exit_code: null`. The activity tool is disabled by default and needs explicit tenant enablement and `automation:activity:read` grants. The current workflow does not provide a durable background queue or live tenant acceptance.
