# Phase 9 — Operational Readiness and Bounded Autonomy

## Included
- OIDC RS256 bearer-token verification using issuer, audience and HTTPS JWKS configuration.
- Required token claims (exp, iat, iss, aud, sub), tenant claim validation, role claim normalization, and service-principal classification.
- FastAPI dependencies for authenticated principal and Platform Owner role; initial protected whoami/capabilities endpoints.
- Security response headers and request ID response correlation.
- Alembic async migration environment and initial migration for approvals, execution, audit, and compliance tables.
- Non-root API container, local PostgreSQL/API compose setup with required external secrets, CI migration validation, dependency audit, and production operations documentation.

## Deliberate limitations
- This OIDC boundary validates access tokens; it does not implement authorization-code browser redirects, refresh-token storage, IdP provisioning, or server-side session revocation.
- Platform Owner API endpoints are diagnostic only. Full CRUD administration for users, roles, tools, integrations, policies, models, reports and compliance is still not complete.
- The React UI remains an administrative navigation shell and is not yet wired to these APIs.
- RBAC policy and tool/connector registry are not yet persisted or loaded by an authenticated admin service.
- Readiness remains process-level; PostgreSQL, queue, checkpoint, secret manager, vendor connector and audit archive probes remain outstanding.
- Audit hash chaining must be combined with independently controlled WORM storage, database privileges and signing before production compliance evidence.
- Live Entra/Graph and ServiceNow OAuth configuration and non-production tenant validation are required before enabling their tools.
- Bounded autonomy is limited to the policy/approval/execution service paths already implemented; no general autonomous remediation scheduler is enabled.

## Local verification
Backend: `python -m pip install -e ".[dev,workflow]" && ruff check . && pytest`.
Database: set `DATABASE_URL` and run `alembic upgrade head`.
Container: `docker compose config` then configure secrets before `docker compose up --build`.

## Exit gate
Do not claim production readiness until the production readiness checklist is complete, migrations pass against PostgreSQL, OIDC has been exercised with the organization's IdP, connector scopes and identities are verified in test tenants, immutable audit export is tested, and security/load/recovery reviews are signed off.
