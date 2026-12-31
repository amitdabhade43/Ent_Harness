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
