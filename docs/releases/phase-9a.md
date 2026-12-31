# Phase 9A — Persistence-Backed Platform Owner Control Plane

## Included

- Tenant-scoped SQLAlchemy records and Alembic migration 0002_admin_control_plane for user mappings, roles, role/user permission grants, exact resource scopes, tools, specialists, integrations, immutable policy definitions, model provider metadata and allowlisted platform settings.
- Platform Owner CRUD/list APIs under /api/v1/admin.
- Idempotent tenant bootstrap of six baseline local roles and eight disabled specialist profiles.
- Local identity mapping with pending/active/disabled lifecycle. Existing pending/disabled mappings are denied on authenticated requests.
- Enabled local role assignments are merged into the validated server-side principal. Disabled local roles do not contribute effective permissions.
- Reserved platform-owner, system and service-principal role IDs cannot be assigned through local role management.
- Permission grants are checked against a fixed catalogue; direct user denies override grants.
- Exact resource-scope management for users and roles.
- Tool JSON Schema validation; enabled tools require an enabled integration, and enabled state-changing tools must declare a verifier identifier.
- Specialist tool allowlists must reference registered enabled tools. Model/tool budgets and delegation limits are bounded.
- Integration and model provider metadata store credential references only. Secret-like configuration fields are rejected.
- Immutable policy creation and tenant policy activation; activation archives the previously active policy.
- Safe settings keys and value types are allowlisted.
- Admin mutations append a sanitized audit event inside the same database transaction.
- React API explorer validates a Platform Owner bearer token and supports GET/POST/PUT/PATCH requests. Token stays in page memory and is not persisted in browser storage.

## Security boundaries

- Platform Owner bootstrap remains an identity-provider role; local user/role APIs cannot self-promote a user into Platform Owner.
- The authenticated principal's tenant claim determines the data scope. Admin request payloads do not accept a tenant override.
- Local user status is enforced on authenticated API requests when a database is configured.
- The API never accepts bearer tokens, client secrets or passwords inside integration/model configuration. Configure a secret-manager URI instead.
- Admin writes and corresponding audit records commit together.
- The existing audit hash chain is tamper-evident, but external WORM export and signing are still required for production evidence.

## Runtime integration limitations

- Persisted tool/specialist/integration catalogue records are not automatically hot-loaded into the in-memory ToolRegistry/ConnectorRegistry. A runtime loader, cache invalidation strategy and safe activation workflow remain to be implemented.
- The current ToolGateway still needs an application-level resolver that loads the active tenant AuthorizationPolicy before every invocation.
- Model provider metadata is stored but does not yet initialize or dynamically switch the active LLM provider.
- The React console currently accepts a pasted access token. OIDC browser login (authorization code + PKCE), refresh/session management and logout are not yet implemented.
- Full management forms are not yet built; the console currently provides a guarded API explorer with JSON request bodies.
- User provisioning is an identity mapping workflow, not a replacement for the organization's IdP lifecycle.

## Local verification

    python -m pip install -e ".[dev,workflow]"
    ruff check .
    pytest --cov=harness --cov-report=term-missing
    alembic upgrade head

Frontend:

    cd frontend
    npm install
    npm run build

## CI verification

Verified on December 31, 2026, at branch head `4a3d34eb15220ffe390bac142f9567e964506aa6`:

- 49 backend tests passed.
- 77% total backend coverage reported.
- Ruff lint passed.
- Alembic migration validation passed, including migration `0002_admin_control_plane`.
- pip-audit passed.
- React/TypeScript production build passed.

[View the successful GitHub Actions run](https://github.com/amitdabhade43/Ent_Harness/actions/runs/52943242372).

## Remaining production acceptance

The green CI run verifies the repository build and automated tests. Before production, perform a non-production IdP test, PostgreSQL concurrency test for audit sequencing, and a security review of local role propagation and admin route access. Complete the production-readiness checklist, including secret manager integration, WORM audit export, browser OIDC login, runtime catalogue loading and live connector validation.
