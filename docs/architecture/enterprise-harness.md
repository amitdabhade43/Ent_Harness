# Enterprise IT Harness — Architecture Baseline

## 1. Purpose and scope

Build a vendor-neutral enterprise IT operations harness. It will start with NinjaOne as the first endpoint/RMM connector, then add Microsoft Graph/Entra ID, ITSM, endpoint security, cloud, CMDB, network, monitoring, backup, HR, collaboration, and DevOps integrations through a shared connector contract.

The harness is not an unrestricted autonomous shell agent. It is a governed workflow platform. Models may interpret intent, propose plans, summarize evidence, and help specialists reason. Deterministic services retain authority over who is acting, what may be done, which resource may be targeted, whether approval is required, what is executed, and how success is verified.

## 2. Logical architecture

1. **Experience layer:** technician workspace, GenUI, administration console, reporting, API, and later collaboration clients.
2. **Identity/session layer:** SSO/OIDC, authenticated subject, session, tenant, group/role claims, delegated identity, and session revocation.
3. **Enterprise control plane:** RBAC/ABAC, tenant isolation, resource scope, tool grants, risk classification, policy evaluation, approval policy, budgets, and authorization gateway.
4. **Workflow runtime:** LangGraph supervisor, explicit task lifecycle, routing, checkpoints, streaming, retries, timeouts, cancellation, and recovery.
5. **Bounded specialists:** Planner, Inventory, People, Access, Policy, Automation, Ticketing, and Knowledge. Common operations remain deterministic/lightweight. Deep Agents are optional for complex investigation, automation planning, or knowledge research.
6. **Tool gateway and registry:** typed contracts, schema validation, authorization, connector selection, invocation, output normalization, redaction, and event emission.
7. **Integration adapters:** REST/OpenAPI, MCP, native vendor adapters, webhooks, SCIM, and approved data-source adapters.
8. **Execution and verification:** durable approval, idempotency, controlled execution, external readback, reconciliation, and compensation where safe.
9. **Governance plane:** append-only audit, integrity protection, evidence retention, reporting, compliance mappings, observability, and administrative change history.

## 3. Authority and state ownership

No framework checkpoint or agent memory is the authoritative source for enterprise security state.

| State | Authoritative owner |
|---|---|
| Technician identity and session | Identity/session service |
| Role and permission assignments | Enterprise access-control store |
| Resource scope and policy version | Policy service |
| Approval decision | Approval service and durable database |
| Task status and business outcome | Enterprise task service |
| Workflow graph checkpoint | LangGraph checkpointer |
| Agent scratch context | Specialist/Deep Agent working context |
| Integration credential | External secrets manager |
| External operation result | Connector execution record plus verified readback |
| Audit evidence | Append-only audit/evidence subsystem |

LangGraph checkpoints are for workflow continuation, not approval records or business audit. Deep Agent memory and files are working context, not permission grants or identity evidence.

## 4. Request and execution lifecycle

`RECEIVED → AUTHENTICATING → UNDERSTANDING → PLANNING → AUTHORIZING → AWAITING_APPROVAL (when required) → EXECUTING → VERIFYING → COMPLETED | FAILED | PARTIAL | CANCELLED`

A task may move to `NEEDS_INPUT` when identity/resource ambiguity or missing required information prevents safe continuation. It must not guess a person, device, tenant, or privileged target.

Every external action has a unique action ID and records the requesting subject, effective delegated identity, tenant, specialist, tool/version, resource, normalized parameters, policy decision, approval reference, connector reference, execution outcome, and verification evidence.

## 5. Security invariants

- Identity is derived from the authenticated server-side session/token, never trusted from model-generated arguments or an untrusted client field.
- Tenant and resource scope are checked on every operation.
- Tool visibility is a convenience; the runtime authorization gateway is mandatory.
- Delegated agents receive explicit least-privilege grants and cannot elevate themselves.
- Harness authorization and vendor/API authorization are intersected; neither can grant what the other denies.
- M2M/service-principal authority is distinct from delegated technician authority and is recorded as such.
- Unknown identity, unavailable policy, invalid scope, expired approval, or uncertain authorization fails closed for sensitive operations.
- DELETE/destructive operations are denied by default and require explicit policy.
- POST/PUT/PATCH or other writes are risk-classified; sensitive writes require durable approval according to policy.
- No LLM-generated PowerShell, shell, or arbitrary code execution. Automation must invoke approved, registered operations or approved vendor script-library items through a constrained connector.
- Approval is bound to a canonical action payload hash, resource, tenant, actor, policy version, expiry, and approver. Any material mutation invalidates it.
- HTTP success alone is not success; verification must establish the expected external state.
- Credentials and sensitive outputs are never placed in prompts, ordinary logs, or unredacted audit payloads.

## 6. Technology baseline

- Backend: Python, FastAPI, Pydantic.
- Workflow: LangGraph as the primary workflow supervisor.
- Complex agent harness: Deep Agents selectively, behind the same enterprise tool gateway.
- Frontend: TypeScript and React; AG-UI-compatible event stream for activity and GenUI.
- Data: PostgreSQL for enterprise records; Redis only when queue, cache, rate coordination, or ephemeral coordination is justified.
- Secrets: enterprise secret manager (Vault, Azure Key Vault, AWS Secrets Manager, or equivalent).
- Telemetry: OpenTelemetry-compatible traces, metrics, and logs.
- Integrations: OpenAPI/REST, MCP, native adapters, webhooks, OIDC/SAML, SCIM where supported.
- Deployment: modular application first; split services only when isolation, scaling, or operations justify it.

## 7. Integration contract

All integrations implement the shared connector contract defined in `docs/integrations/connector-contract.md`. Each operation declares schema, risk, capabilities, required grants, idempotency behavior, timeouts/retry rules, and verification strategy.

Connector credentials are referenced by ID, not copied into tool arguments. Adapters must normalize errors, rate limits, pagination, asynchronous jobs, and external request IDs.

## 8. Administration and ownership

The Platform Owner administration surface must manage and inspect organization/tenant settings, users/sessions, roles, effective permissions, specialists, tool catalog, connector lifecycle, credential references, models/providers, policies, approvals, task history, budgets, feature flags, audit retention, compliance control mappings, reports, and platform health.

Platform Owner actions are themselves audited. Secret values remain hidden. Historical audit events are not editable by application administrators. Critical changes to audit protection and other break-glass settings require a separately controlled workflow.

## 9. Multi-tenant and data handling

Every tenant-owned record carries a tenant identifier and is filtered/authorized server-side. Database constraints and repository-level tenant scoping complement application checks. Cross-tenant administration is explicit, narrowly scoped, and audited. Data classification, retention, residency, and redaction rules are configurable per organization and subject to legal review.

## 10. Non-goals

- Replacing an organization's identity provider, ITSM, RMM, SIEM, or cloud control plane.
- Giving a model independent authority to grant access or approve an action.
- Exposing unrestricted host shell or browser automation to specialists.
- Claiming certification or compliance solely because the harness produces reports.
