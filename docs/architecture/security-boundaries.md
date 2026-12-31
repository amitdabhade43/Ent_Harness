# Security Boundaries and Trust Model

## Trust boundaries

1. Browser/API caller → authenticated API: validate authentication, CSRF where cookie-based, request size, origin, and tenant context.
2. API → enterprise control plane: derive actor and tenant from trusted server-side identity/session; ignore model- or client-supplied identity claims.
3. Supervisor/specialist → tool gateway: treat all proposed tool calls and arguments as untrusted input.
4. Tool gateway → connector: validate schema, resolve grants, evaluate policy, enforce budgets, redact secrets, and record action identity.
5. Connector → vendor platform: use narrowly scoped credentials and retain external authorization enforcement.
6. Application → audit store: application roles may append but not rewrite or delete finalized evidence.
7. Administrator → control plane: privileged changes require step-up authentication and audited change records.

## Authorization decision inputs

- Authenticated principal and session state.
- Tenant and organizational context.
- Role/group and explicit grants.
- Specialist identity and delegated grant.
- Tool ID, version, operation, and risk classification.
- Resource identifier and server-resolved resource attributes.
- Environment, policy version, time window, and requested execution budget.
- External authorization context where available.

## Deny-by-default cases

Deny sensitive actions if principal/session is missing, tenant is ambiguous, resource scope cannot be established, policy evaluation fails, connector identity is unknown, credential scope is insufficient, approval is absent/expired/mismatched, or idempotency state is uncertain.

## Approval integrity

Canonicalize the full operation envelope before hashing. The approval envelope includes tenant, requesting principal, effective delegated identity, connector, operation, resource, normalized parameters, action hash, policy version, expiration, and required approver class. Execution re-computes and compares this envelope. A mismatch requires a new approval.

## Delegation

A delegated specialist receives an immutable, short-lived grant with the subset of tool and resource permissions authorized for the parent task. It cannot add tools, extend scope, change tenant, or mint approvals. Every invocation is re-authorized at runtime so revocation and policy changes take effect.

## Secret handling

Store only credential references in configuration and database. Resolve secrets in connector execution context. Never serialize secret material to task checkpoints, prompts, browser events, or ordinary logs. Rotate and revoke through the configured external secret manager.
