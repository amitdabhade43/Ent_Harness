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

## Branch discipline

- Phase 0 starts from `main`; each subsequent branch starts from the immediately preceding phase branch.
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
