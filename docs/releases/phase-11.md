# Phase 11 — NinjaOne APIs, MCP and Technician OAuth

## Scope delivered

- Fixed-origin NinjaOne REST transport for approved tenant hostnames.
- Five static, reviewed read-only API operations: device list/detail, organization list, automation-library script list and per-device scripting options.
- Strict GET-only transport, fixed /v2/ paths, validated query parameters, numeric device IDs and sanitized HTTP errors.
- NinjaOne integration validation and seeding of five disabled-by-default tool catalogue entries. Admin must explicitly enable the integration and each tool.
- M2M client-credentials flow with per-tenant/integration/config in-process token cache.
- Per-browser-session technician authorization-code OAuth with PKCE S256, hashed one-time state, active local user rechecks, encrypted access/refresh token persistence and refresh-token support.
- Technician credentials keyed by tenant, principal, OIDC sid and integration ID; different sessions cannot reuse them.
- OAuth connection and revocation audit events appended in the same transaction as the credential change.
- Protected MCP SDK v2 Streamable HTTP server, reusing the harness OIDC verifier and database-bound ToolGateway.
- Five read-only MCP tools registered; every tool invocation reloads current principal, policy, tool and integration state.

## Security behavior

- NinjaOne origins are pinned to HTTPS app.ninjarmm.com, eu.ninjarmm.com or oc.ninjarmm.com.
- No caller/model-selected path, host, HTTP verb, bearer token or arbitrary operation.
- M2M application tokens and technician-delegated tokens use separate token flows.
- Technician OAuth requires an active tenant user mapping and OIDC sid; there is no account-wide fallback.
- OAuth state is hashed, expiring, one-use, session-bound and combined with PKCE S256.
- Access and refresh tokens and the pending code verifier are encrypted at rest with a deployment-supplied Fernet key. API responses and audit records do not contain token values.
- MCP bearer tokens are verified by the existing OIDC authenticator and then the principal/policy is re-resolved by ToolGateway.
- Device detail and scripting-options operations require exact device resource scope.
- All registered tools are disabled by default.

## Verification

Automated tests cover PKCE and one-use state, encrypted token persistence, per-session delegated isolation, M2M caching, fixed read operations, GET-only transport, tool catalogue seeding/audit, and MCP tool registration.

Verified on December 31, 2026, at commit 5904ba6a560c63c13cf8568ad0606d1d201bff0e:

- 65 backend tests passed.
- 74% total backend coverage reported.
- Ruff lint passed.
- Alembic migration validation passed through 0003_ninjaone_oauth.
- pip-audit passed with no known vulnerabilities.
- React/TypeScript production build passed.

[View the successful GitHub Actions run](https://github.com/amitdabhade43/Ent_Harness/actions/runs/52952892666).

## Deliberate limitations

- Live calls/consent against a non-production NinjaOne tenant were not performed by CI.
- Token encryption key rotation/re-encryption is not automated.
- Cross-worker refresh coordination beyond database row serialization has not been validated under production PostgreSQL concurrency.
- Production secret-manager resolver drivers are not shipped; inject the deployment CredentialResolver.
- MCP is optional, disabled by default and requires explicit host allowlists in non-local deployments.
- No NinjaOne writes, script execution, run-as action execution, delete, arbitrary MCP tools or general HTTP tools are enabled. Phase 12 covers approved automation execution and GenUI/AG-UI.
- Full supervisor-to-specialist execution remains separate from this connector phase.

## Local checks

    ruff check .
    pytest --cov=harness --cov-report=term-missing
    alembic upgrade head
    cd frontend && npm run build
