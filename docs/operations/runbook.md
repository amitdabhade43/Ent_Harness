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


## Phase 10 — Model Gateway and runtime configuration

1. Apply the existing Alembic migrations (Phase 10 adds no database schema migration).
2. Create an enabled model-provider record under /api/v1/admin/model-providers using the Platform Owner console/API.
3. Configure the tenant default_model_provider setting with the exact provider_id.
4. For local Foundry Local or OpenAI-compatible servers, use provider type foundry_local or openai_compatible and a loopback URL with its port and /v1 path. For Ollama, use provider type ollama and the Ollama base URL; the adapter calls /api/chat.
5. For hosted providers, store only a credential reference. The default development EnvironmentCredentialResolver supports env://VARIABLE_NAME; production must inject a resolver backed by the approved secret manager. Do not use env:// as a production secret-management substitute.
6. Activate the tenant user mapping before using model inference. POST /api/v1/assistant/interpret is an authenticated, non-executing inference smoke test.
7. Check GET /health/ready, then call the interpretation endpoint with a short test request. Confirm the returned execution_started field is false.
8. Runtime workers must construct gateways with app.state.build_tool_gateway(tool_registry, connector_registry). Do not instantiate an unbound ToolGateway for live tenant operations.

The model gateway reloads provider metadata and the runtime loader reloads tool/policy data on each request/invocation; no permission-decision cache is used. Provider failover is not automatic. A missing provider, invalid credential reference, user mapping or current policy must fail closed. The Phase 10 interpretation endpoint does not execute connector actions.

### Troubleshooting

- 503 No default model provider: set default_model_provider and ensure the referenced provider row exists and is enabled.
- 503 provider missing or disabled: activate the intended provider in the model-provider administration module.
- 502 credential resolution failed: check the injected CredentialResolver; the development resolver accepts only env://NAME.
- 502 provider rejected the request: verify model name, endpoint protocol, hosted credential, Azure api_version, and service availability without logging secrets.
- 403 active tenant user mapping required: create and activate the exact OIDC subject mapping.
- Tool invocation denied by runtime configuration: verify tool, integration and (for state-changing tools) read-only verification tool are enabled in the same tenant, then verify the current user's permission and resource scope.
