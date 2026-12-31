# Operations Runbook

## Local startup

1. Create a Python 3.11+ virtual environment.
2. Install `python -m pip install -e ".[dev,workflow,postgres-checkpoint]"`.
3. Copy `.env.example` to a local environment file and configure a test OIDC issuer/audience/JWKS URI.
4. Start PostgreSQL and set `DATABASE_URL`.
5. Apply `alembic upgrade head`.
6. Start the API: `uvicorn harness.main:app --reload --app-dir src`.
7. Open the React administration shell separately from `frontend/`.

Do not expose the API to a network until identity and trusted proxy configuration have been reviewed.

## Database changes

- Generate candidate migrations with `alembic revision --autogenerate -m "description"`.
- Review every generated revision manually; autogeneration is not a correctness guarantee.
- Test upgrade and downgrade against a disposable database.
- Apply migrations in a controlled deployment job with a database migration identity.
- Back up the database before destructive schema operations.

## Health endpoints

- `GET /health/live` checks that the API process responds.
- `GET /health/ready` is currently a process-level readiness response; it does not probe PostgreSQL, queue or connectors.
- Authenticated Platform Owner endpoints: `GET /api/v1/admin/whoami` and `GET /api/v1/admin/capabilities`.

## Incident response

- On suspected credential exposure, revoke/rotate at the vendor and secret manager, disable the connector, and preserve audit evidence.
- On audit chain mismatch, stop compliance export, isolate the audit store, preserve database snapshots and external WORM copies, and investigate.
- On unknown write outcome, do not retry blindly. Reconcile the vendor resource state using a read-only operation and the recorded external request ID.
- On OIDC key rotation or outage, confirm JWKS endpoint reachability and key ID; do not bypass signature or issuer validation.


## Phase 9A — administration control plane

- Apply migration 0002_admin_control_plane after the Phase 9 baseline migration.
- Configure OIDC issuer, audience and JWKS URI from the organization's identity provider.
- Assign the platform-owner role through verified IdP claims to the initial Platform Owner.
- The first tenant admin API call seeds baseline tenant roles and disabled specialist profiles.
- Create tenant user mappings with the exact OIDC subject identifier. New mappings default to pending; explicitly activate them after confirming the identity.
- Local roles cannot assign platform-owner. A disabled or pending local mapping is denied even if the token is otherwise valid.
- Enabled local roles are merged into the server-side principal on authenticated requests.
- All admin routes are under /api/v1/admin. The tenant is obtained from the validated token and is never supplied by the caller.
- Admin mutations and their audit events are committed in the same database transaction.

The React console currently uses a pasted, short-lived access token held in page memory. Do not use this interaction pattern as a production sign-in flow. A browser authorization-code/PKCE implementation and server-side session lifecycle are outstanding.
