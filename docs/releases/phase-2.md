# Phase 2 — Identity, RBAC and Policy Core

## Included
- Immutable authenticated-principal, tool-request, policy, authorization-decision and effective-access models.
- Framework-independent authorization gateway.
- Tenant matching, explicit-deny precedence, role/direct permissions, exact resource scopes and risk/permission-based approval outcomes.
- Unit tests for allow, deny, tenant mismatch, scope mismatch, explicit deny, approval-required, and effective-access explanation.

## Deliberate limitations
- This phase accepts a trusted `PrincipalContext`; it does not validate OIDC/SAML tokens, establish sessions, or provide a login endpoint.
- Policy is supplied as an immutable snapshot; persistence, policy authoring UI, approval workflow and database-backed grants are implemented in subsequent phases.
- An `ALLOW` decision is not itself execution permission; the future tool gateway must invoke this service immediately before every connector call.

## Local verification
`python -m pip install -e ".[dev]" && pytest`

## Exit gate
All authorization-negative tests pass, and API/model/agent inputs cannot construct a trusted principal. Integrate authentication before exposing protected API operations.
