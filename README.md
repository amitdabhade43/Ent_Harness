# Enterprise IT Harness

A vendor-neutral, policy-controlled enterprise IT operations platform. The harness coordinates bounded specialists and enterprise integrations while keeping identity, authorization, approvals, execution, verification, administration and audit under deterministic control.

The first implementation integration is NinjaOne. Microsoft Graph and ServiceNow adapter foundations are also present. The platform is designed to expand through shared connector and tool contracts rather than vendor-specific logic inside specialists.

> **Current development branch:** phase-19-automation-lifecycle-and-verification  
> **Default branch:** main (kept unchanged; phase branches have not been merged)  
> **Maturity:** development foundation; not yet production-ready.

## 1. Core design principles

- The model interprets intent, prepares plans and summarizes evidence. It does not establish identity, create permissions, approve actions or directly execute arbitrary commands.
- The authenticated identity-provider token is the source of principal and tenant context. Client/model-supplied identity fields are not trusted.
- The enterprise control plane owns RBAC, resource scope, risk classification, policy evaluation, approval requirements and audit.
- LangGraph coordinates workflows. Deep Agents are optional, selectively used specialist runtimes—not an authorization boundary or a second enterprise state manager.
- Every integration operation must pass through the shared ToolGateway and be checked again at execution time.
- Sensitive writes require policy evaluation and, when configured, approval bound to the exact action, target and normalized parameters.
- State-changing operations require independent external readback before being reported as completed. A vendor script API that only acknowledges acceptance remains "accepted"; it is never reported as completed without independent status/output evidence.
- Secrets are held in an external secret manager. The application stores credential references only.
- Administrative mutations, policy changes, role grants, approvals and execution outcomes are auditable.

## 2. Architecture

    Technician / Platform Owner / API client
                     |
              React admin / chat UI
                     |
              FastAPI API boundary
                     |
            OIDC identity verification
                     |
         Tenant identity + local role mapping
                     |
          Enterprise control plane (RBAC)
           |       |       |        |
         Users   Roles   Policies  Tool catalog
           |       |       |        |
           +-------+-------+--------+
                     |
              LangGraph workflow
                     |
          Bounded specialist profiles
           Planner / Inventory / People
           Access / Policy / Automation
           Ticketing / Knowledge
                     |
             Shared ToolGateway
                     |
           Connector and tool registry
                     |
           NinjaOne / Graph / ServiceNow
                     |
         Approval -> Execution -> Verify
                     |
           Audit, evidence and reports

### Ownership of state

| State | Authoritative owner |
|---|---|
| Technician identity and tenant | Validated OIDC token and identity provider |
| Tenant user activation and local role assignments | Admin control-plane database |
| Tool permissions and resource scopes | Admin control-plane database and policy resolver |
| Active policy definition/version | Admin policy records |
| Approval decision | Durable approval service/database |
| Business task status | Enterprise task service; further runtime integration remains |
| Workflow continuation | LangGraph checkpointer |
| Specialist working context | Specialist/Deep Agent context |
| Connector credentials | External secret manager, via reference |
| Execution outcome | Execution record plus verified external readback; acceptance-only submissions remain distinct from completion |
| Audit evidence | Tenant-scoped append-only audit chain and independent archive; archive still to be connected |

LangGraph checkpoints are not approval records or business audit evidence. Deep Agent working context is not an identity or permission store.

## 3. Bounded specialists

| Specialist | Responsibility | Default mode |
|---|---|---|
| Planner | Decompose intent into bounded tasks | Deterministic |
| Inventory | Read and correlate device and asset inventory | Deterministic |
| People | Resolve people and organizational identities | Deterministic |
| Access | Coordinate access workflows | Deterministic |
| Policy | Explain and apply policy decisions | Deterministic |
| Automation | Plan approved automation-library operations | Deep Agent capable |
| Ticketing | Coordinate incidents, requests and changes | Deterministic |
| Knowledge | Research governed enterprise knowledge | Deep Agent capable |

Specialists are created disabled by default. They receive explicit tool allowlists, call budgets, model-call budgets and delegation limits. Delegated specialists cannot expand the parent grant. The Deep Agent adapter is designed to expose only ToolGateway-backed custom tools; host shell and arbitrary code execution are not approved capabilities.

## 4. Implementation by phase

The repository work is delivered in cumulative, reviewable branches:

| Phase | Branch | Delivered foundation |
|---|---|---|
| 0 | [phase-0-architecture-and-contracts](https://github.com/amitdabhade43/Ent_Harness/tree/phase-0-architecture-and-contracts) | Architecture, lifecycle, trust boundaries and contracts |
| 1 | [phase-1-platform-foundation-and-admin-shell](https://github.com/amitdabhade43/Ent_Harness/tree/phase-1-platform-foundation-and-admin-shell) | FastAPI package, configuration, health endpoints, React shell and CI |
| 2 | [phase-2-identity-rbac-and-policy](https://github.com/amitdabhade43/Ent_Harness/tree/phase-2-identity-rbac-and-policy) | Authorization gateway, tenant checks, permission decisions and resource scopes |
| 3 | [phase-3-langgraph-workflow-runtime](https://github.com/amitdabhade43/Ent_Harness/tree/phase-3-langgraph-workflow-runtime) | LangGraph task workflow and checkpoint adapter |
| 4 | [phase-4-tool-registry-and-integration-framework](https://github.com/amitdabhade43/Ent_Harness/tree/phase-4-tool-registry-and-integration-framework) | Tool contracts, registries, gateway and NinjaOne adapter boundary |
| 5 | [phase-5-specialists-and-deep-agents](https://github.com/amitdabhade43/Ent_Harness/tree/phase-5-specialists-and-deep-agents) | Eight bounded specialists and delegation controls |
| 6 | [phase-6-approval-execution-and-verification](https://github.com/amitdabhade43/Ent_Harness/tree/phase-6-approval-execution-and-verification) | Exact-action approvals, idempotency and verification interfaces |
| 7 | [phase-7-audit-reporting-and-compliance](https://github.com/amitdabhade43/Ent_Harness/tree/phase-7-audit-reporting-and-compliance) | Hash-chained audit, redaction, reporting and evidence-linked assessments |
| 8 | [phase-8-enterprise-integration-expansion](https://github.com/amitdabhade43/Ent_Harness/tree/phase-8-enterprise-integration-expansion) | Microsoft Graph and ServiceNow adapter foundations |
| 9 | [phase-9-operational-readiness-and-bounded-autonomy](https://github.com/amitdabhade43/Ent_Harness/tree/phase-9-operational-readiness-and-bounded-autonomy) | OIDC/JWKS validation, migration foundation, container and operations docs |
| 9A | [phase-9a-persistence-backed-admin-control-plane](https://github.com/amitdabhade43/Ent_Harness/tree/phase-9a-persistence-backed-admin-control-plane) | Tenant-persisted admin CRUD, local RBAC, policy activation, audit-integrated mutations and API explorer |
| 10 | [phase-10-llm-runtime-and-policy-wiring](https://github.com/amitdabhade43/Ent_Harness/tree/phase-10-llm-runtime-and-policy-wiring) | Local/hosted chat inference adapters, active tenant model selection, secured intent interpretation, uncached runtime policy/tool configuration loading |
| 11 | [phase-11-ninjaone-api-mcp-and-technician-oauth](https://github.com/amitdabhade43/Ent_Harness/tree/phase-11-ninjaone-api-mcp-and-technician-oauth) | Fixed-origin NinjaOne read API set, M2M and per-session PKCE technician OAuth, encrypted token storage, protected Streamable HTTP MCP tools and disabled-by-default reviewed tool catalogue |
| 12 | [phase-12-approved-automation-and-genui](https://github.com/amitdabhade43/Ent_Harness/tree/phase-12-approved-automation-and-genui) | Disabled-by-default high-risk NinjaOne library-script submission, technician delegated OAuth, exact-action four-eyes approval, device-specific script/run-as revalidation, accepted-vs-completed outcome and React technician/approver workspace |
| 13 | Deferred | Context engineering and runtime budgets intentionally postponed; no Phase 13 branch is created in this workstream |
| 14 | [phase-14-skills-and-persistent-specialist-workspace](https://github.com/amitdabhade43/Ent_Harness/tree/phase-14-skills-and-persistent-specialist-workspace) | Tenant-managed Markdown skills with version history, selective specialist skill loading, persistent task artifacts and structured continuation summaries |
| 15 | [phase-15-bounded-supervisor-and-specialist-runtime](https://github.com/amitdabhade43/Ent_Harness/tree/phase-15-bounded-supervisor-and-specialist-runtime) | Server-issued delegation grants, bounded parallel/sequential read-only specialist execution, fresh child contexts and durable lifecycle records |
| 16 | [phase-16-dynamic-ninjaone-openapi-discovery](https://github.com/amitdabhade43/Ent_Harness/tree/phase-16-dynamic-ninjaone-openapi-discovery) | Tenant-versioned NinjaOne OpenAPI ingestion, operation and nested-field search, schema inspection, reviewed disabled GET-only bindings and fixed-origin dynamic transport |
| 17 | [phase-17-enterprise-people-and-access-workflows](https://github.com/amitdabhade43/Ent_Harness/tree/phase-17-enterprise-people-and-access-workflows) | Exact People identity resolution, end-user accessible-device reads, and approval-gated delegated device-access grants with independent readback |
| 18 | [phase-18-agui-event-stream-and-generative-ui](https://github.com/amitdabhade43/Ent_Harness/tree/phase-18-agui-event-stream-and-generative-ui) | Persistent AG-UI task events, replayable SSE, bounded evidence/performance cards, approval activity and technician Execution Studio |
| 19 | [phase-19-automation-lifecycle-and-verification](https://github.com/amitdabhade43/Ent_Harness/tree/phase-19-automation-lifecycle-and-verification) | Typed Automation Library parameter validation, separately approved per-device batches (maximum 10), persisted batch ownership, and NinjaOne SCRIPTING activity reconciliation |

See the [complete roadmap](docs/architecture/phase-roadmap.md) and [phase release notes](docs/releases/).

## 5. Persistence-backed Platform Owner control plane

Phase 9A replaces the earlier diagnostic-only admin endpoints with database-backed tenant management.

### Administration modules

- **Users:** map an OIDC subject to a tenant user record; edit display name/email; set pending, active or disabled; assign local roles; set direct allow/deny permissions and resource scopes.
- **Roles:** create roles, enable/disable them, replace permission grants and define exact resource scopes.
- **Permissions:** view the supported permission catalogue. The permission vocabulary is code-defined; grants and assignments are persisted.
- **Tools:** register versioned tool metadata, input/output JSON Schemas, integration/operation binding, risk, permission, resource-reference field, idempotency and verification metadata.
- **Specialists:** manage the eight baseline specialist profiles, tool allowlists, deterministic/Deep Agent mode, delegation depth and call budgets.
- **Integrations:** register vendor/product metadata, fixed base URL, authentication mode, safe configuration and external credential reference.
- **Policies:** create immutable tenant policy definitions and activate a single current version per tenant. Activation archives the previous active version.
- **Model providers:** record provider type, endpoint, model name, non-secret settings and optional credential reference. Phase 10 adds runtime HTTP adapters and tenant-default provider selection; the configured provider is resolved for each inference request.
- **Platform settings:** update a strict allowlist of typed settings. Arbitrary keys and secret-like fields are rejected.
- **Audit:** list tenant audit events and verify the tenant hash chain.

### Admin API routes

All routes are under /api/v1/admin and require a verified Platform Owner identity.

| Resource | Routes |
|---|---|
| Identity | GET /whoami, GET /capabilities |
| Permissions | GET /permissions |
| Users | GET/POST /users, PATCH /users/{principal_id} |
| User grants | PUT /users/{principal_id}/roles, /permissions, /resource-scopes |
| Roles | GET/POST /roles, PATCH /roles/{role_id} |
| Role grants | PUT /roles/{role_id}/permissions, /resource-scopes |
| Effective access | GET /access/effective/{principal_id} |
| Tools | GET/POST /tools, PATCH /tools/{tool_id} |
| Specialists | GET /specialists, PUT /specialists/{specialist_id} |
| Integrations | GET/POST /integrations, PATCH /integrations/{integration_id} |
| Policies | GET/POST /policies, POST /policies/{policy_id}/activate |
| Model providers | GET /model-providers, PUT /model-providers/{provider_id} |
| Settings | GET /settings, PUT /settings/{setting_key} |
| Audit | GET /audit/events, GET /audit/verify |

The API derives tenant scope from the authenticated principal. There is no tenant selector in mutation payloads. Cross-tenant administration is not exposed by this API.

### Bootstrap and role rules

- Platform Owner must be present in the verified identity-provider role claim (or the token must identify an administrator principal). It cannot be granted through the local role API.
- The first request for a tenant seeds six baseline local roles and eight specialist profiles if they do not already exist. Specialists are seeded disabled, with no tool grants.
- New tenant user mappings default to pending. Activate the mapping only after confirming the subject ID with the identity provider.
- A stored pending/disabled user mapping is denied even when the user presents an otherwise valid OIDC token.
- Enabled local role assignments are merged into the server-verified principal context. Disabled roles do not contribute permissions.
- Explicit user/role denies override grants. Resource scopes are exact resource references; wildcard scope expansion is not supported.

### Audit transaction behavior

Admin mutations and their audit event are flushed in the same SQLAlchemy transaction. A mutation cannot commit successfully without its corresponding audit event in the same database transaction. Audit metadata is sanitized before persistence. The existing hash chain detects edits and sequence gaps, but a production DBA could still rewrite both the event table and chain head; independent WORM storage, restricted database privileges and signing are still required.

### Browser console

The React admin console validates the Platform Owner token through /whoami and then calls the real administration APIs. Its API explorer supports GET, POST, PUT and PATCH requests for the modules above. It currently accepts a short-lived OIDC access token pasted into the page; the token remains in React memory and is not stored in localStorage/sessionStorage. A full OIDC authorization-code/PKCE browser login and server-side session lifecycle remain outstanding.

## 6. Authentication and security model

- OIDC bearer tokens are verified using the configured issuer, audience and HTTPS JWKS endpoint. RS256 is required by the current verifier; expiration, issue time, issuer, audience and subject claims are required.
- The tenant claim is configurable (default tid); roles claim is configurable (default roles).
- Application/M2M identity is distinguished from technician identity where the token provides the application identity claim.
- Platform Owner authorization is based on verified IdP claims, not user/model arguments or locally assignable role grants.
- Local role and user status is read from the tenant database on authenticated requests when the database is configured.
- Tool visibility is not an authorization boundary. Phase 10 adds a database-backed runtime configuration resolver that can load the current tool/integration state and active tenant policy for every ToolGateway invocation; runtime workers must construct gateways with that resolver.
- Destructive operations remain denied by default. High/destructive operations require approval according to policy.
- State-changing tools must declare a verification tool before they can be enabled in the admin catalogue.
- Credential values, API keys and tokens are rejected from integration/model configuration. Only supported reference URIs are stored.

See the security boundaries document, acceptance matrix and production checklist.

## 7. Integrations

| Connector | Current state | Important limitation |
|---|---|---|
| NinjaOne | Five reviewed read operations plus one fixed high-risk library-script submission, separate M2M and per-session delegated OAuth, exact-action approval, encrypted tokens and protected read-only MCP server | Script run remains disabled until explicitly enabled; live non-production vendor acceptance and script completion/output verification remain outstanding |
| Microsoft Graph | Fixed-origin v1.0 read adapter for users, groups and Intune managed devices | Requires tenant-consented Graph permissions, applicable Intune licensing and real token-provider configuration |
| ServiceNow | Fixed incident-table list/get/create/update adapter | Needs instance credentials, vendor ACL validation, tool registration, approvals and readback verification |
| Additional systems | Connector contract available | Each system requires reviewed schemas, scopes, risk, audit and integration tests |

Registering a NinjaOne integration with integration_id=ninjaone seeds six reviewed tool definitions as disabled: five read tools and one high-risk script-submission tool. An administrator must explicitly enable the required tools after assigning permissions and exact resource scopes. The connector exposes five static GET operations and one narrowly pinned POST for an approved Automation Library SCRIPT; it does not accept model-constructed URLs, HTTP methods, shell commands, script text or arbitrary parameters.

## 8. Technology

- **Backend:** Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy async, PostgreSQL/asyncpg.
- **Workflow:** LangGraph; optional PostgreSQL checkpointer.
- **Complex specialist runtime:** optional Deep Agents, selectively enabled.
- **Frontend:** React 18, TypeScript, Vite.
- **Integration:** REST/OpenAPI, MCP-ready tool contract boundary, httpx transport, OIDC/JWKS.
- **Inference:** tenant-aware Model Gateway with HTTP adapters for Ollama, Foundry Local, OpenAI-compatible endpoints, OpenAI, Azure OpenAI and Anthropic.
- **Migrations:** Alembic.
- **Quality:** pytest, pytest-asyncio, Ruff, coverage and pip-audit in GitHub Actions.
- **Deployment foundation:** non-root Python container and Docker Compose PostgreSQL/API services.


## 8A. Phase 10 — Model Gateway and live tenant runtime configuration

Phase 10 turns the persisted model-provider catalogue into a usable inference layer and adds uncached database-backed policy/tool resolution for runtime ToolGateway instances.

### Model providers

The provider-neutral DatabaseModelGateway selects the tenant's default_model_provider setting, loads the provider row on every request, checks that it is enabled and resolves its credential reference for that tenant. No provider credentials or model clients are stored in the database. There is no automatic provider fallback.

| Provider type | Request protocol | Typical configured base URL |
|---|---|---|
| foundry_local | OpenAI-compatible /chat/completions | http://localhost:<port>/v1 |
| openai_compatible | OpenAI-compatible /chat/completions | https://<approved-host>/v1 |
| ollama | Native /api/chat | http://localhost:11434 |
| openai | OpenAI chat completions | https://api.openai.com/v1 |
| azure_openai | Azure deployment chat completions; requires settings_json.api_version | https://<resource>.openai.azure.com |
| anthropic | Messages API /v1/messages | https://api.anthropic.com |

ModelProviderConfig accepts HTTPS endpoints. Plain HTTP is accepted only for explicit local endpoints (localhost, 127.0.0.1, ::1 or host.docker.internal) with a port. Endpoints cannot contain user-info, query strings or fragments. Prompt and response sizes, timeout, temperature and output-token limits are bounded. Provider errors are sanitized; response bodies, tokens and API keys are not copied into exception messages.

### Credential resolution

The default development resolver supports explicit env://VARIABLE_NAME references only. Existing secret://, vault://, azure-key-vault:// and aws-secrets-manager:// references require a production CredentialResolver implementation injected into create_app. Do not put API keys in settings_json, environment values in Git, or credential values in the admin API payload.

Example local endpoint metadata (create it through the Platform Owner model-provider API; this is illustrative configuration, not a pre-seeded provider):

    {
      "provider_id": "local-qwen",
      "display_name": "Local Qwen",
      "provider_type": "foundry_local",
      "base_url": "http://localhost:5273/v1",
      "model_name": "qwen-local",
      "credential_ref": null,
      "settings_json": {"temperature": 0.1, "max_tokens": 1200},
      "enabled": true
    }

Set the tenant default_model_provider setting to local-qwen. For Ollama, use provider type ollama, a local base URL such as http://localhost:11434, and the model tag installed in the Ollama service. For a hosted provider, configure its credential reference and inject a resolver that reads from the approved secret manager.

### Intent interpretation API

The authenticated endpoint POST /api/v1/assistant/interpret sends the message to the tenant's enabled default model and validates a constrained JSON result:

    {
      "message": "Find device VM-68B761 and check its operating system."
    }

It returns a concise summary, intent label, suggested specialist and explicitly extracted entities. It also returns specialist_enabled and execution_started: false. This endpoint is an inference smoke-test/intent-classification surface only: it does not dispatch a specialist, invoke a tool, approve an operation or execute an action. Unknown specialist IDs and malformed model output are rejected.

The endpoint requires a validated OIDC principal and an active tenant user mapping. Model selection is server-side; callers cannot select another tenant's provider or pass credentials.

### Runtime configuration and ToolGateway enforcement

DatabaseRuntimeConfigurationLoader provides:
- Current AuthorizationPolicy from the tenant's active policy, user/role grants, explicit denies and resource scopes.
- Current persisted ToolContract only when its tool and linked integration are enabled for the authenticated tenant.
- An enabled specialist view with tool allowlists intersected against the currently enabled tenant tools.
- A sanitized runtime snapshot containing IDs and policy version only, without credentials.

The loader deliberately does not cache authorization decisions. When passed to ToolGateway(runtime_configuration=...), every invocation reloads the persisted tool/integration state and current policy. A stale policy object supplied by a caller is ignored in this mode. Missing tenant user mappings, inactive users, disabled tools/integrations, invalid contracts and policy/database errors fail closed before the connector is called. State-changing tool contracts must still have an enabled read-only verification tool.

create_app exposes app.state.runtime_configuration, app.state.build_tool_gateway, and app.state.model_gateway when a database is configured. The worker/connector bootstrap must use app.state.build_tool_gateway(tool_registry, connector_registry) so each live ToolGateway is attached to this resolver. Connector instances themselves remain fixed, reviewed process registrations; Phase 10 does not dynamically instantiate arbitrary base URLs or operations from database records.

### Important Phase 10 boundaries

- The model can interpret intent and propose a specialist; it cannot decide authorization or approval.
- The assistant endpoint does not run tools and is not the final agent chat/supervisor.
- Local and hosted inference use the same request/result interface. Provider failover, per-specialist provider assignments, streaming and model health scoring are not implemented.
- Deep Agents remain optional and disabled unless explicitly configured. Their runtime construction and tool wrapping remain deployment/bootstrap work.
- Runtime database policy/tool resolution is available to ToolGateway instances that use the configured loader; a complete background worker, supervisor-to-specialist execution loop and dynamic connector lifecycle are subsequent integration work.


## 8B. Phase 11 — NinjaOne APIs, technician OAuth and MCP

Phase 11 adds a concrete NinjaOne integration while retaining the harness's tenant identity, policy, approval and audit boundaries.

### Reviewed read-only NinjaOne operations

| Harness operation ID | NinjaOne endpoint | Permission |
|---|---|---|
| devices.list | GET /v2/devices | device:read |
| device.get | GET /v2/device/{device_id} | device:read |
| organizations.list | GET /v2/organizations | device:read |
| automation.scripts.list | GET /v2/automation/scripts | automation:script:list |
| device.scripting_options | GET /v2/device/{device_id}/scripting/options | automation:script:list |

The HTTP transport accepts only the fixed NinjaOne tenant origins (app.ninjarmm.com, eu.ninjarmm.com, oc.ninjarmm.com), reviewed /v2/ paths and GET operations. It validates paging/filter parameters and sanitizes vendor errors. Device detail and device scripting-options operations require an exact device resource scope. List operations remain limited by the technician's tenant permissions and vendor account boundary.

When a Platform Owner creates the NinjaOne integration, the service seeds the five corresponding tool catalogue entries. All are disabled by default. The Platform Owner must enable the integration, explicitly enable only the approved tools, grant the corresponding permission IDs and assign resource scopes before the runtime can invoke them.

### Configure the NinjaOne integration

Create the integration through /api/v1/admin/integrations (or the Platform Owner console). Example metadata:

    {
      "integration_id": "ninjaone",
      "display_name": "NinjaOne",
      "vendor": "NinjaOne",
      "product": "RMM",
      "base_url": "https://eu.ninjarmm.com",
      "auth_mode": "application",
      "credential_ref": "env://NINJAONE_CLIENT_SECRET",
      "config_json": {
        "client_id": "[NinjaOne OAuth client ID]",
        "scopes": ["monitoring", "management"]
      },
      "enabled": false
    }

For M2M authentication use auth_mode=application. NinjaOne client credentials are resolved from the external credential resolver; the returned access token is cached in process memory by tenant and integration/config identity and is not persisted to the database. Vendor-side API scopes and the NinjaOne account's permissions remain authoritative.

For technician-delegated authentication use auth_mode=delegated and add a registered redirect_uri to config_json:

    "config_json": {
      "client_id": "[NinjaOne OAuth client ID]",
      "redirect_uri": "https://[your-harness-host]/api/v1/integrations/ninjaone/oauth/callback",
      "scopes": ["monitoring", "management"]
    }

Register that exact redirect URI in the NinjaOne OAuth application. Local development may use an explicit http://localhost:<port>/... redirect; production redirects must use HTTPS. The integration still stores only credential_ref, never the OAuth client secret itself.

The default development EnvironmentCredentialResolver accepts env://NAME references from process environment or the local .env file. For production, inject a resolver backed by the organization's approved secret manager. Do not commit .env or secret values.

### Technician OAuth lifecycle

The authenticated technician routes are:

| Method | Route | Purpose |
|---|---|---|
| POST | /api/v1/integrations/ninjaone/oauth/authorize?integration_id=ninjaone | Start the authorization-code flow and return the NinjaOne authorization URL |
| GET | /api/v1/integrations/ninjaone/oauth/callback | Exchange the returned code after validating one-use state and PKCE |
| GET | /api/v1/integrations/ninjaone/oauth/status?integration_id=ninjaone | Return connection status, expiry and granted scopes for this browser session |
| DELETE | /api/v1/integrations/ninjaone/oauth/connection?integration_id=ninjaone | Revoke this harness-side delegated credential |

Delegated access is keyed by tenant, authenticated technician subject, OIDC sid browser session and integration ID. The authorization state is hashed, one-use, expires, and is bound to that exact identity/session. The authorization request uses PKCE S256. The callback rechecks the tenant user is active before saving the encrypted token. Access and refresh token ciphertext is encrypted using Fernet with NINJAONE_TOKEN_ENCRYPTION_KEY; the key is supplied by the environment and is not stored in the database. API operations use only the matching technician/session token. A different technician or browser session cannot reuse it.

The identity provider must issue an OIDC sid claim for the delegated flow. If the access token has no session ID, delegated sign-in is refused rather than falling back to an unbound technician credential. Local user mapping must exist and be active. Disabling the user causes subsequent ToolGateway authorization and delegated OAuth checks to fail.

Generate an encryption key once for the deployment and store it in a durable secret store:

    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

Keep this key stable and backed up. Key rotation and bulk re-encryption of stored OAuth rows are not yet automated; plan a controlled re-encryption before changing it. Revoking a technician connection deletes the harness-side encrypted credential. It does not claim to revoke the token at NinjaOne's authorization server.

### Protected MCP server

The optional MCP server uses the MCP Python SDK v2 Streamable HTTP transport. Install the optional dependency:

    python -m pip install -e ".[dev,workflow,mcp]"

Set configuration in .env:

    MCP_ENABLED=true
    MCP_RESOURCE_URL=http://localhost:8000/mcp
    MCP_ALLOWED_HOSTS=localhost:8000
    MCP_ALLOWED_ORIGINS=http://localhost:5173

Production must use an HTTPS MCP_RESOURCE_URL and explicit MCP_ALLOWED_HOSTS; set MCP_ALLOWED_ORIGINS for browser-based clients. MCP is disabled by default. It requires the database and the same configured OIDC issuer/audience/JWKS that authenticate the harness. The MCP token verifier delegates to the harness OIDC validator, then passes the validated tenant, principal, roles and session into the same database-bound ToolGateway used by application workflows.

The MCP server currently advertises five read-only tools: ninjaone_list_devices, ninjaone_get_device, ninjaone_list_organizations, ninjaone_list_automation_scripts, and ninjaone_get_device_scripting_options. Tool invocations reload active tenant policy, user/role grants, tool enabled state and integration state before the connector is called. A tool shown by MCP discovery is not thereby authorized; disabled tools and out-of-scope devices are denied at invocation.

### Phase 11 boundaries

- No NinjaOne writes, automation script execution, run-as action execution, deletion or arbitrary REST/MCP calls are exposed. Phase 11 only reads script-library metadata and per-device scripting options.
- The tool catalogue and MCP tool surface are a reviewed static operation set. Arbitrary base URLs and API paths are not dynamically loaded from admin metadata.
- The MCP server requires a valid harness OIDC bearer token; it is not a separate identity provider and does not grant NinjaOne permissions.
- Real NinjaOne OAuth consent, external permission checks, vendor rate-limit behavior and live responses still require validation against a non-production NinjaOne tenant.
- Production secret-manager adapters, multi-worker M2M cache invalidation and token-key rotation procedures remain deployment work.
- Full supervisor-to-specialist routing and AG-UI event streaming remain subsequent work; Phase 12 adds a focused React automation workspace, not a general-purpose GenUI event runtime.



## 8C. Phase 12 — Approved NinjaOne automation and technician workspace

Phase 12 adds one tightly bounded state-changing operation: submission of an existing NinjaOne Automation Library item of type `SCRIPT` to one device. It does not introduce a generic scripting endpoint or arbitrary command execution.

### Fixed script-submission contract

| Field | Enforced value |
|---|---|
| Tool / operation | `ninjaone.automation.script.run` / `automation.script.run` |
| NinjaOne endpoint | `POST /v2/device/{device_id}/script/run` |
| Request body | `type=SCRIPT`, positive integer `id`, exact server-issued `runAs` |
| Permission / risk | `automation:script:run` / high |
| Resource scope | Exact `device_id` |
| Retry policy | `never_retry`; uncertain outcomes require reconciliation |
| Authentication | Current technician's delegated OAuth token, bound to OIDC `sid` |
| Approval | Required independent approver from IT Admin, Security Admin or Platform Owner |

The connector first retrieves the target device's current scripting options. It accepts only a matching `SCRIPT` entry (never a built-in `ACTION`) and an exact run-as role or credential identifier returned for that device. It then submits only the fixed three-field vendor request. No freeform code, PowerShell, shell, custom script parameters, command arguments, credential values or caller-supplied REST paths are accepted.

The script-run tool is seeded disabled. It can only be enabled when the NinjaOne integration is enabled in delegated mode. The admin service and runtime configuration independently enforce its fixed operation, permission, risk, scope, retry and no-verifier metadata. All other state-changing tools continue to require a configured independent read-only verifier.

### Approval and submission lifecycle

1. Technician signs in to the harness and connects their own NinjaOne account using the per-browser-session PKCE OAuth flow.
2. Technician selects one device. The workspace fetches that device's currently available Automation Library scripts and run-as options.
3. Technician selects a `SCRIPT` entry and a returned run-as value. The API rechecks both against a fresh scripting-options response and creates an immutable approval record bound to tenant, technician, browser session, tool version, policy version, device, script and run-as.
4. A separate IT Admin, Security Admin or Platform Owner approves or rejects the request. The requester cannot approve their own action.
5. Before submission, the harness rechecks the active tenant identity, current roles, policy, tool state, integration state, exact approval and technician OAuth session. The connector then refreshes the target device's script/run-as allowlist before posting.
6. The vendor's `204` response is stored as `accepted`, not `completed`. If the request outcome is uncertain, the execution is marked unknown and is not automatically retried.

Approval creation, decision, consumption, accepted submission and unknown submission outcomes are appended to the existing tamper-evident tenant audit chain in the same database transaction as their state changes. Audit metadata excludes tokens, script source and raw execution parameters.

### Technician and approver API

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/v1/automation/whoami` | Return current authenticated identity and local roles |
| GET | `/api/v1/automation/ninjaone/connection` | Return this technician session's NinjaOne connection state |
| GET | `/api/v1/automation/ninjaone/devices` | List devices via the runtime ToolGateway |
| GET | `/api/v1/automation/ninjaone/devices/{device_id}/scripting-options` | Return SCRIPT entries and exact run-as options for one device |
| POST | `/api/v1/automation/ninjaone/requests` | Create an exact-action approval request; does not submit a script |
| GET | `/api/v1/automation/approvals/pending` | List tenant pending approvals for authorized approver roles |
| POST | `/api/v1/automation/approvals/{approval_id}/decision` | Approve or reject an action |
| GET | `/api/v1/automation/requests/{approval_id}` | Read the request's current approval status |
| POST | `/api/v1/automation/ninjaone/execute` | Submit the exact approved action to NinjaOne |

The React Automation Workspace provides the technician selection/request/status flow and role-gated approver queue. It is a focused workflow UI; it is not yet a general-purpose AG-UI event stream or autonomous supervisor chat.

### Phase 12 limitations

- NinjaOne's submission acknowledgement does not expose reliable completion state or script output in this flow. The harness therefore records only acceptance; it does not report script success or failure.
- A network timeout or ambiguous response is marked unknown. Operators must reconcile with NinjaOne before any manual retry.
- The script-run tool is not exposed through MCP. MCP remains limited to the five read-only tools.
- No multi-device/bulk runs, custom script parameters, ACTION operations, arbitrary code, generated shell/PowerShell, delete operations or privileged run-as invention.
- Live non-production tenant execution and vendor-side permission testing remain required before enabling in production.
- Full supervisor-to-specialist dispatch and streamed AG-UI event integration remain future work.

### Phase 12 CI verification

Verified on commit [`8da233b`](https://github.com/amitdabhade43/Ent_Harness/commit/8da233b467df4647d1975b3bd6521b5f8ad8e1a4):

- GitHub Actions: [run 52957619825 — successful](https://github.com/amitdabhade43/Ent_Harness/actions/runs/52957619825).
- Backend: 71 tests passed; 73% coverage.
- Ruff lint: passed.
- Alembic migration validation: passed through `0003_ninjaone_oauth` (Phase 12 adds no schema migration).
- Dependency audit: pip-audit reported no known vulnerabilities.
- Frontend production build: passed.

CI uses mocked NinjaOne HTTP responses; live delegated consent, vendor-side permissions and a non-production device submission remain deployment acceptance tasks.


## 8D. Phase 14 — Specialist skills and persistent task workspace

Phase 14 adds tenant-scoped Markdown skills and a persistent task workspace.

- Platform Owners manage skill documents through PUT /api/v1/workspace/skills/{skill_id}. Every update increments a version and records a SHA-256 checksum and immutable content-version row.
- Skills are linked to one of the eight registered specialists. The resolver requires explicit skill IDs, limits a bundle to eight documents, enforces a 32 KiB per-skill limit, and returns authority=guidance_only.
- Skills are prompt/context guidance only. They cannot grant tools, permissions, resource scopes, approvals, or execution rights. The ToolGateway remains the only connector path.
- Task artifacts are tenant/task scoped and owner-bound. Supported kinds are plan, evidence, note, result and reference. Relative POSIX paths are validated; traversal and control-plane namespaces are rejected; content is bounded and credential-like material is redacted before storage.
- Structured context summaries preserve objective, confirmed entities, completed steps, evidence references, pending questions, approval status and continuation notes. There is no field for hidden reasoning or chain-of-thought.
- The workspace is not an approval, audit, execution or connector-evidence authority. References to those records remain pointers; their source systems remain authoritative.

### Phase 14 APIs

| Method | Route | Purpose |
|---|---|---|
| GET | /api/v1/workspace/skills | Discover enabled tenant skills, optionally by specialist |
| PUT | /api/v1/workspace/skills/{skill_id} | Platform Owner creates/updates a versioned Markdown skill |
| POST | /api/v1/workspace/skills/resolve | Resolve an explicit, bounded skill selection |
| GET/PUT | /api/v1/workspace/tasks/{task_id}/artifacts/{path} | Read or write an owner-bound task artifact |
| GET | /api/v1/workspace/tasks/{task_id}/artifacts | List task artifact metadata |
| GET/PUT | /api/v1/workspace/tasks/{task_id}/context-summary | Read or update compact continuation state |

Migration 0004_specialist_workspace adds tenant skills, immutable skill versions, task artifacts and context summaries. Run alembic upgrade head before using these endpoints. Skills are stored in the tenant database; skills/README.md documents the format and guardrails.

### Phase 14 CI verification

Phase 14 final head: [4a0949a](https://github.com/amitdabhade43/Ent_Harness/commit/4a0949acd959b32519b7f164b8a91c787e20f854). GitHub Actions [run 53086471430](https://github.com/amitdabhade43/Ent_Harness/actions/runs/53086471430) passed both backend and frontend jobs: 77 backend tests passed, 72% total coverage, Ruff, Alembic through migration 0004, pip-audit (no known vulnerabilities), and React/TypeScript production build.


## 8E. Phase 15 — Bounded supervisor and specialist runtime

Phase 15 adds a tenant-aware specialist dispatch service and HTTP API.

- The server resolves the authenticated tenant principal, current policy, enabled specialist profiles and tool contracts before creating any run.
- A root delegation grant is generated server-side. Child grants are narrowed to the configured specialist allowlist, explicitly requested tool IDs, scoped resource references, expiry and tool-call budget.
- The supervisor preflights every child plan before any child starts. Disabled specialists, tools outside profile allowlists, write/high-risk operations, missing scoped resource references and resources outside current tenant scope are rejected before the first tool call.
- The default deterministic runner only executes the explicitly supplied read-only ToolGateway calls. It cannot invoke arbitrary URLs, shell commands or script source. Every invocation reloads current identity/tool/policy state and calls the same ToolGateway used by the rest of the platform.
- Sequential and bounded parallel children run in fresh contexts. Context contains only objective/instruction, explicit facts and evidence references, selected tenant skills, selected task artifacts and structured continuation summary. Parent message history, credentials, approval records and audit rows are not passed to children.
- A task-wide call budget, per-specialist grant budget, child-count limit, concurrency limit and per-child timeout are enforced. A child failure or timeout is recorded and does not automatically cancel successful siblings.
- Parent/child run rows and lifecycle events are persisted in the database. The events API is tenant- and task-owner-scoped.
- All specialist execution is read-only in this phase. Any state-changing action must use the existing approval/execution coordinator and is not exposed as a specialist ToolGateway call.

### Phase 15 APIs

| Method | Route | Purpose |
|---|---|---|
| POST | /api/v1/specialists/tasks/{task_id}/run | Preflight and dispatch a bounded specialist task plan |
| GET | /api/v1/specialists/tasks/{task_id}/events | Read task-owner lifecycle events |

The plan is supplied as a typed request; this phase does not yet generate the plan with an LLM. Deterministic specialist dispatch is available when the administrator has enabled the specialist and its read-only tool allowlist. Deep Agent execution requires an explicitly injected restricted runner and fails closed when none is configured.

Migration 0005_specialist_runtime adds specialist run and lifecycle event tables. Apply alembic upgrade head before using the APIs.

### Phase 15 CI verification

Phase 15 final implementation head: [861bbd3](https://github.com/amitdabhade43/Ent_Harness/commit/861bbd31bba7db3cbbee52e75b672dd05fdba621). [GitHub Actions run 53087373112](https://github.com/amitdabhade43/Ent_Harness/actions/runs/53087373112) passed: 83 backend tests, 73% total coverage, Ruff, Alembic through 0005_specialist_runtime, pip-audit with no known vulnerabilities, and frontend production build.


## 8F. Phase 16 — Dynamic NinjaOne OpenAPI discovery

Phase 16 imports a bounded OpenAPI 3.0/3.1 document into a tenant-versioned catalogue and indexes operations, parameters, request/response schemas and nested component fields.

- Import is Platform Owner-only and limited to 8 MiB. Local JSON Pointer references are resolved safely; external/unresolved references are rejected; recursive schemas are represented without unbounded expansion.
- Operation and field search are tenant-scoped and paginated. Inspection returns normalized parameters and request/response schemas.
- Every endpoint/method is discoverable, but only bodyless GET operations on fixed /v2/ paths, with supported scalar path/query parameters and non-destructive semantics, may be considered for review.
- Platform Owner review creates or updates a NinjaOne AdminTool contract with risk=read and enabled=false. The reviewed binding records catalogue version/hash and reviewer. It does not grant permission/scope or enable the tool.
- Administrators separately assign the selected read permission, resource scopes and explicit tool enablement through the existing control plane.
- Importing a new catalogue disables and invalidates all prior reviewed bindings; operations must be reviewed again. Re-review updates only an existing disabled NinjaOne tool through the audited admin service.
- At execution, the dynamic connector rechecks current catalogue hash/version, binding, integration, enabled tool, permission, version, canonical input schema and resource-scope mapping. It dispatches GET only, encodes path values and permits only reviewed query parameter names through the fixed NinjaOne transport.
- POST/PUT/PATCH/DELETE, GET operations with bodies, non-scalar or unsupported parameter serialization, deprecated routes, unknown paths and destructive/action semantics remain discovery-only. Imported OpenAPI server URLs are never used.

### Phase 16 APIs

| Method | Route | Purpose |
|---|---|---|
| POST | /api/v1/ninjaone/openapi/catalog/import | Platform Owner imports a versioned OpenAPI document |
| GET | /api/v1/ninjaone/openapi/catalog | Read latest tenant catalogue metadata |
| GET | /api/v1/ninjaone/openapi/operations | Search operations by text, method, tag and execution class |
| GET | /api/v1/ninjaone/openapi/fields | Search nested parameter/request/response/component fields |
| GET | /api/v1/ninjaone/openapi/operations/{runtime_operation_id} | Inspect operation and schemas |
| POST | /api/v1/ninjaone/openapi/operations/{runtime_operation_id}/review | Platform Owner creates a disabled read-only AdminTool binding |
| POST | /api/v1/ninjaone/openapi/operations/{runtime_operation_id}/revoke | Disable tool and remove its binding |

Migration 0006_ninjaone_openapi_catalog adds tenant catalogue snapshots, operation/field indexes and reviewed-binding records. Apply alembic upgrade head before importing a catalogue. Discovery does not bypass the ToolGateway or current authorization policy.
### Phase 16 CI verification

Phase 16 final implementation commit: [fcc6d55](https://github.com/amitdabhade43/Ent_Harness/commit/fcc6d553a052e8ee0a1843d2f5f7c3c9bb4386d1). [GitHub Actions run 53089479790](https://github.com/amitdabhade43/Ent_Harness/actions/runs/53089479790) passed: **92 backend tests**, **75% coverage**, Ruff, Alembic through `0006_ninjaone_openapi_catalog`, pip-audit with no known vulnerabilities, and the frontend production build.

## 8G. Phase 17 — Enterprise People and end-user Access workflows

Phase 17 adds tenant-scoped NinjaOne People resolution and a narrow end-user device-access workflow.

- People search reads all four supported inventories: end users, general users/console users, technicians and contacts. It requires complete result pagination and uses exact email, exact full-name or complete first/last-name token matching; fuzzy people matches are never selected for a write.
- Category/ID is the identity key. A matching numeric ID in a technician, console-user or contact record cannot be substituted for an end-user. The selected identity is bound to both its numeric end-user ID and exact email, and rechecked against the dedicated end-user details endpoint.
- Accessible-device reads are based on accessibleDeviceIds. assignedDeviceIds is reported separately and is never interpreted as accessible-device access. Device results retain the system/device name, DNS name, ID and organization ID where returned.
- The only new write is the fixed NinjaOne PATCH /v2/user/end-user/{id}/device-access, with addDeviceIds only. The request must reference the exact current OpenAPI operation definition and an integer-array request schema before an approval can be prepared.
- State changes require a signed-in technician browser session, enabled NinjaOne integration, technician-delegated OAuth, current access:grant policy, an exact action approval from a different approver, a matching action hash and idempotency key.
- Target user and every device are reread before approval and again before execution. Already-accessible IDs are removed from the grant. Cross-organization changes require explicit acknowledgement. One approval covers at most 100 device IDs, or the smaller current OpenAPI maxItems limit.
- The transport allows PATCH only for the exact end-user device-access path and body. Arbitrary PATCH/REST execution is not added. Submission acknowledgement is not completion; the coordinator performs an independent readback and only verifies success when every approved ID appears in accessibleDeviceIds.
- Failed or uncertain write outcomes must be reconciled from a fresh end-user readback; the workflow never asks the technician to retry automatically.

### Phase 17 APIs

| Method | Route | Purpose |
|---|---|---|
| GET | /api/v1/people/ninjaone/search?q={name-or-email} | Exact category-aware People search; incomplete inventories return no selectable matches |
| GET | /api/v1/people/ninjaone/end-users/{end_user_id}/accessible-devices | Read direct accessible devices and report assigned devices separately |
| POST | /api/v1/people/ninjaone/end-user-device-access/requests | Prepare a pending approval; no NinjaOne PATCH occurs |
| POST | /api/v1/people/ninjaone/end-user-device-access/execute | Revalidate and execute an approved exact action, then independently verify readback |

The new ninjaone.end_user.device_access.add tool is seeded disabled. It is fixed to risk=high, permission access:grant, end-user resource scope, never_retry idempotency and a mandatory readback verifier. Assign user:read, device:read and access:grant only to the required roles and exact user/device scopes; explicitly enable the tool only when the NinjaOne integration is delegated. No new database migration is required.
## 8H. Phase 18 — AG-UI task event stream and Execution Studio

Phase 18 adds an AG-UI 1.0-compatible event subset for real task lifecycle and an interactive technician Execution Studio.

- Event types include RUN_STARTED, RUN_FINISHED, RUN_ERROR, STEP_STARTED, STEP_FINISHED, TOOL_CALL_START, TOOL_CALL_END and namespaced CUSTOM events. Tool arguments, raw connector payloads and agent reasoning events are intentionally not emitted.
- Events are persisted in the application database with a task-local monotonic sequence, event ID, event type, run association and timestamp. This event store is operational UI state, not a replacement for governance audit or approval records.
- Every event stream is bound to tenant plus originating principal. Replays and SSE subscriptions enforce that owner; another tenant sees no task events and another principal in the same tenant receives 403.
- The SSE endpoint supports numeric Last-Event-ID / after_seq cursors, bounded pages, heartbeats, idle timeout and reconnect. The frontend uses fetch-based SSE to send the authenticated bearer token.
- The bounded supervisor now emits root run, specialist step, tool-call, evidence and per-tool performance events. Evidence is stored as owner-bound task workspace artifacts and rendered from a field allowlist (ID/name/DNS/status/organization/serial/OS fields). Rows and payloads are bounded; sensitive fields are redacted.
- People/Access prepare and execute APIs accept an optional task_id for UI correlation. Approval-required and execution events contain approval metadata and verification status only; task_id is excluded from the exact-action approval payload/hash.
- Execution Studio is available to technicians and Platform Owners. It starts a bounded plan through the queued 202 API, follows the event stream, supports replay, and renders specialist status, evidence tables, approvals and measured tool elapsed time.
- The existing synchronous specialist /run endpoint remains available. New POST /start uses FastAPI in-process background tasks; the task event history is persisted, but queued work itself is not a durable distributed job queue.

### Phase 18 APIs

| Method | Route | Purpose |
|---|---|---|
| POST | /api/v1/specialists/tasks/{task_id}/start | Queue a typed bounded specialist plan and return 202 |
| GET | /api/v1/agui/tasks/{task_id}/events?after_seq={sequence} | Replay persisted task events |
| GET | /api/v1/agui/tasks/{task_id}/stream?after_seq={sequence} | Subscribe to the bounded SSE event stream |
| POST | /api/v1/specialists/tasks/{task_id}/run | Existing synchronous specialist plan execution |

Migration 0007_agui_task_events creates task event sequence heads and event rows. Run alembic upgrade head. The protocol subset follows the AG-UI 1.0 event model, documented at https://github.com/ag-ui-protocol/ag-ui/blob/main/docs/spec/1.0/schema.mdx.
## 9. Local development

### Backend

Windows PowerShell:

    py -3.12 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install -e ".[dev,workflow,postgres-checkpoint]"
    Copy-Item .env.example .env

Linux/macOS:

    python3.12 -m venv .venv
    source .venv/bin/activate
    python -m pip install -e ".[dev,workflow,postgres-checkpoint]"
    cp .env.example .env

Configure DATABASE_URL, OIDC_ISSUER, OIDC_AUDIENCE and OIDC_JWKS_URI in the local .env. Do not commit .env or secret values.

Apply migrations:

    alembic upgrade head

Start the API:

    uvicorn harness.main:app --reload --app-dir src

Health checks:
- GET http://localhost:8000/health/live
- GET http://localhost:8000/health/ready

Interactive API documentation is available at /docs outside production.

### Frontend

    cd frontend
    npm install
    npm run dev

Open the Vite URL (normally http://localhost:5173). Paste a short-lived Platform Owner OIDC access token into the console. The API must be reachable from the browser; set VITE_API_BASE_URL at build/dev time if the API is on another origin, and configure the API CORS allowlist accordingly.

### Tests and quality

    python -m pip install -e ".[dev,workflow]"
    ruff check .
    pytest --cov=harness --cov-report=term-missing
    alembic upgrade head

Frontend production build:

    cd frontend
    npm run build

## 10. Data and migrations

- 0001_enterprise_governance: approvals, execution records, audit chain and compliance tables.
- 0002_admin_control_plane: tenant users, roles, permission assignments, resource scopes, tools, specialists, integrations, policies, model providers and settings.
- 0003_ninjaone_oauth: one-time technician OAuth state and encrypted per-browser-session delegated credentials.
- 0004_specialist_workspace: tenant-managed Markdown skills and version history, owner-bound task artifacts and structured continuation summaries.
- 0005_specialist_runtime: bounded specialist parent/child run records and lifecycle events.
- 0006_ninjaone_openapi_catalog: tenant-scoped NinjaOne OpenAPI snapshots, operation/field indexes and reviewed GET bindings.
- 0007_agui_task_events: per-task AG-UI event sequence heads and replayable event records, isolated from the audit chain.
- The first tenant admin API request seeds baseline local roles and disabled specialist profiles. Seeding is idempotent.
- create_schema() exists for tests/development only. Production and shared environments must use Alembic migrations.
- Administrative records are tenant-scoped. Production deployments must also enforce database-level access controls and backup/restore procedures.

## 11. CI status and release discipline

GitHub Actions runs backend installation, Ruff, pytest/coverage, Alembic migration validation, pip-audit and the frontend production build.

Phase 14 adds database migration 0004 after 0003; its CI result is recorded in docs/releases/phase-14.md. The Phase 9 baseline passed with 41 backend tests and 84% reported coverage. Phase 9A's verified run passed with 49 backend tests, 77% total coverage, Ruff lint, Alembic migration validation, pip-audit and the React/TypeScript production build. See the [Phase 9A GitHub Actions run](https://github.com/amitdabhade43/Ent_Harness/actions/runs/52943242372). The verified Phase 9A branch head for that run is `4a3d34eb15220ffe390bac142f9567e964506aa6`. Phase 11 passed with 65 backend tests, 74% total backend coverage, Ruff lint, Alembic migration validation through 0003_ninjaone_oauth, pip-audit and the React/TypeScript production build. See the [Phase 11 GitHub Actions run](https://github.com/amitdabhade43/Ent_Harness/actions/runs/52952892666) at commit `5904ba6a560c63c13cf8568ad0606d1d201bff0e`. Phase 10 passed with 60 backend tests, 76% total backend coverage, Ruff lint, Alembic migration validation, pip-audit and the React/TypeScript production build. See the [Phase 10 GitHub Actions run](https://github.com/amitdabhade43/Ent_Harness/actions/runs/52947341434) at commit `110424aeac514abf2e457f1443b95e6aadcf54ec`.

Branches are cumulative. Keep main unchanged until code review and explicit merge approval. Do not force-push phase history. A green CI run is necessary but does not prove production readiness.

## 12. Known gaps before production

- Full OIDC browser login (authorization code + PKCE), secure server-side session/revocation and user provisioning integration.
- The database-backed runtime loader and fresh-per-invocation ToolGateway checks are implemented. Production worker bootstrap must consistently construct every live ToolGateway through app.state.build_tool_gateway; connector instances still require explicit reviewed registration.
- LLM-generated task decomposition and autonomous conversation-to-specialist planning remain outstanding; Phase 15 accepts a validated plan and executes it deterministically. Deep Agent runners require explicit restricted injection. Phase 18 adds replayable AG-UI events, but /start uses FastAPI in-process BackgroundTasks rather than a durable distributed queue.
- Production secret-manager drivers are not included. The development credential resolver supports env:// references only; Vault/Azure/AWS resolver injection and production tenant-isolation testing remain outstanding.
- Live provider credentials and local Foundry Local/Ollama deployments have not been tested.
- Non-production NinjaOne OAuth consent, delegated token refresh, external API permissions, rate limits and live response shapes still require tenant acceptance testing.
- Key rotation/re-encryption, distributed token refresh coordination and production secret-manager adapters remain operational tasks.
- Complete integration validation against non-production Entra/Graph and ServiceNow tenants.
- Approval/execution atomicity or recoverable outbox behavior across approval consumption and execution-record creation.
- Independent WORM audit archive, signing keys, retention, legal hold and restricted database privileges.
- Full administration UX forms and lifecycle workflows beyond the generic API explorer.
- Durable distributed task/worker queue, final conversational agent UI, richer execution telemetry, rate limits, load testing, restore drills and incident runbooks.
- Threat model, penetration test, privacy review and organization-specific compliance mapping.

The harness is a governed development foundation—not an autonomous production IT operator or a compliance certification product.


### Phase 17 CI verification

Final implementation head: [fe123ec](https://github.com/amitdabhade43/Ent_Harness/commit/fe123ec71ac1b0469488120cdccda80a7ad501c6). [GitHub Actions run 53091237591](https://github.com/amitdabhade43/Ent_Harness/actions/runs/53091237591) passed both backend and frontend jobs: **105 backend tests**, **72% total coverage**, Ruff, Alembic through migration 0006, pip-audit with no known vulnerabilities, and the frontend production build.


### Phase 18 CI verification

Final implementation head: [a51c0df](https://github.com/amitdabhade43/Ent_Harness/commit/a51c0df78b71ba4d1aba633a22afe303e31f79a4). [GitHub Actions run 53093077110](https://github.com/amitdabhade43/Ent_Harness/actions/runs/53093077110) passed both backend and frontend jobs: **114 backend tests**, **72% total coverage**, Ruff, Alembic through migration 0007, pip-audit with no known vulnerabilities, and the React/TypeScript production build.


### Phase 19 implementation status

Phase 19 adds bounded sequential batch execution (up to ten devices), an independent exact-action approval and idempotency key per device, bounded NinjaOne parameter-string validation, persisted batch ownership, and conservative NinjaOne activity reconciliation. The activity reader is disabled until a Platform Owner enables the reviewed read tool and assigns its permission.

NinjaOne documents the script-run parameter as one string, not a generic typed name/value object. The harness preserves that exact string, enforces the documented forbidden characters and a 2,048-character application bound, and binds it to each approval; it does not invent name=value serialization. The public device-activity response exposes status/result metadata, not a standard script-output/exit-code field. Batch dispatch is synchronous, not a durable queue. Phase 19 CI and live-tenant validation remain pending; this branch is not production-ready.
