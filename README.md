# Enterprise IT Harness

A vendor-neutral, policy-controlled IT operations platform. The harness coordinates bounded specialists and enterprise integrations while keeping identity, authorization, approvals, execution, verification, administration, and audit under deterministic control.

## Architecture principles

- The model interprets requests and proposes work; it does not establish identity or grant permissions.
- The enterprise control plane is authoritative for identity context, RBAC, resource scope, policy decisions, approvals, and audit.
- LangGraph coordinates durable workflows. Deep Agents are used selectively for complex tasks and never become an authorization boundary.
- Every tool call passes through the shared authorization gateway, regardless of whether it originates in a graph node, a delegated agent, MCP, an API, or the user interface.
- Sensitive writes require policy evaluation and, when configured, approval bound to the exact action and parameters.
- External state is read back and verified before an operation is reported as successful.
- Integration credentials are held by a secrets manager and exposed to connectors only through scoped references.
- Administration, configuration changes, approvals, denials, execution, and verification are auditable.

## Initial implementation

The work is organized as cumulative phase branches. Each phase branch starts from the previous phase branch:

1. [Phase 0 — Architecture and contracts](docs/architecture/enterprise-harness.md)
2. Phase 1 — Platform foundation and administration shell
3. Phase 2 — Identity, RBAC and policy engine
4. Phase 3 — LangGraph supervisor and workflow engine
5. Phase 4 — Tool registry and integration framework
6. Phase 5 — Specialists and selective Deep Agents
7. Phase 6 — Approval, execution and verification
8. Phase 7 — Audit, reporting and compliance
9. Phase 8 — Enterprise integration expansion
10. Phase 9 — Operational readiness and bounded autonomy

See [the roadmap](docs/architecture/phase-roadmap.md) and [the acceptance matrix](docs/testing/acceptance-matrix.md).

## Status

The default `main` branch is the clean repository starting point. Implementation work is delivered through phase-specific branches and should be reviewed and merged in order. A phase is not considered production-ready merely because its branch exists; its exit criteria and tests must pass.
