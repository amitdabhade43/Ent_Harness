# Enterprise IT Harness

A vendor-neutral, policy-controlled enterprise IT operations platform. The harness coordinates bounded specialists and enterprise integrations while keeping identity, authorization, approvals, execution, verification, administration and audit under deterministic control.

The first implementation integration is NinjaOne. Microsoft Graph and ServiceNow adapter foundations are also present. The platform is designed to expand through shared connector and tool contracts rather than vendor-specific logic inside specialists.

> **Current development branch:** phase-9a-persistence-backed-admin-control-plane  
> **Default branch:** main (kept unchanged; phase branches have not been merged)  
> **Maturity:** development foundation; not yet production-ready.

## 1. Core design principles

- The model interprets intent, prepares plans and summarizes evidence. It does not establish identity, create permissions, approve actions or directly execute arbitrary commands.
- The authenticated identity-provider token is the source of principal and tenant context. Client/model-supplied identity fields are not trusted.
- The enterprise control plane owns RBAC, resource scope, risk classification, policy evaluation, approval requirements and audit.
- LangGraph coordinates workflows. Deep Agents are optional, selectively used specialist runtimes—not an authorization boundary or a second enterprise state manager.
- Every integration operation must pass through the shared ToolGateway and be checked again at execution time.
- Sensitive writes require policy evaluation and, when configured, approval bound to the exact action, target and normalized parameters.
- State-changing operations require independent external readback before being reported as completed.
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
| Execution outcome | Execution record plus verified external readback |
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
- **Model providers:** record provider type, endpoint, model name, non-secret settings and optional credential reference.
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
- Tool visibility is not an authorization boundary. The live runtime must load persisted policy and re-check it through AuthorizationGateway for every tool call.
- Destructive operations remain denied by default. High/destructive operations require approval according to policy.
- State-changing tools must declare a verification tool before they can be enabled in the admin catalogue.
- Credential values, API keys and tokens are rejected from integration/model configuration. Only supported reference URIs are stored.

See the security boundaries document, acceptance matrix and production checklist.

## 7. Integrations

| Connector | Current state | Important limitation |
|---|---|---|
| NinjaOne | Adapter boundary and operation-binding contract | Live transport, reviewed operation bindings, technician/M2M credential resolution and tenant validation still required |
| Microsoft Graph | Fixed-origin v1.0 read adapter for users, groups and Intune managed devices | Requires tenant-consented Graph permissions, applicable Intune licensing and real token-provider configuration |
| ServiceNow | Fixed incident-table list/get/create/update adapter | Needs instance credentials, vendor ACL validation, tool registration, approvals and readback verification |
| Additional systems | Connector contract available | Each system requires reviewed schemas, scopes, risk, audit and integration tests |

Registering integration metadata does not automatically connect a vendor API. The admin catalogue is persistent configuration; loading it into live connector instances and safely reloading runtime configuration is still required before live operation.

## 8. Technology

- **Backend:** Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy async, PostgreSQL/asyncpg.
- **Workflow:** LangGraph; optional PostgreSQL checkpointer.
- **Complex specialist runtime:** optional Deep Agents, selectively enabled.
- **Frontend:** React 18, TypeScript, Vite.
- **Integration:** REST/OpenAPI, MCP-ready tool contract boundary, httpx transport, OIDC/JWKS.
- **Migrations:** Alembic.
- **Quality:** pytest, pytest-asyncio, Ruff, coverage and pip-audit in GitHub Actions.
- **Deployment foundation:** non-root Python container and Docker Compose PostgreSQL/API services.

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
- The first tenant admin API request seeds baseline local roles and disabled specialist profiles. Seeding is idempotent.
- create_schema() exists for tests/development only. Production and shared environments must use Alembic migrations.
- Administrative records are tenant-scoped. Production deployments must also enforce database-level access controls and backup/restore procedures.

## 11. CI status and release discipline

GitHub Actions runs backend installation, Ruff, pytest/coverage, Alembic migration validation, pip-audit and the frontend production build.

The Phase 9 baseline passed with 41 backend tests and 84% reported coverage. Phase 9A's verified run passed with 49 backend tests, 77% total coverage, Ruff lint, Alembic migration validation, pip-audit and the React/TypeScript production build. See the [Phase 9A GitHub Actions run](https://github.com/amitdabhade43/Ent_Harness/actions/runs/52943242372). The verified Phase 9A branch head for that run is `4a3d34eb15220ffe390bac142f9567e964506aa6`.

Branches are cumulative. Keep main unchanged until code review and explicit merge approval. Do not force-push phase history. A green CI run is necessary but does not prove production readiness.

## 12. Known gaps before production

- Full OIDC browser login (authorization code + PKCE), secure server-side session/revocation and user provisioning integration.
- Database policy resolver wired into every live LangGraph/ToolGateway invocation, with immediate re-check after permission changes.
- Persistent tool/specialist/integration catalogue loaded into the running runtime, with safe configuration reload and cache invalidation.
- Secret-manager drivers, vendor OAuth implementations and tenant-specific credential isolation.
- Complete integration validation against non-production NinjaOne, Entra/Graph and ServiceNow tenants.
- Approval/execution atomicity or recoverable outbox behavior across approval consumption and execution-record creation.
- Independent WORM audit archive, signing keys, retention, legal hold and restricted database privileges.
- Full administration UX forms and lifecycle workflows beyond the generic API explorer.
- Task persistence, worker/queue runtime, event streaming/AG-UI, operational telemetry, rate limits, load testing, restore drills and incident runbooks.
- Threat model, penetration test, privacy review and organization-specific compliance mapping.

The harness is a governed development foundation—not an autonomous production IT operator or a compliance certification product.
