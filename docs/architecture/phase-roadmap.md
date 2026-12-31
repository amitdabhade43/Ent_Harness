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
