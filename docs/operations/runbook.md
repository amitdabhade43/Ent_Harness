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


## Phase 11 — NinjaOne connector, technician OAuth and MCP

### NinjaOne integration setup

1. Apply migration 0003_ninjaone_oauth with alembic upgrade head.
2. Generate a Fernet key and set NINJAONE_TOKEN_ENCRYPTION_KEY in the secret store or local .env. Keep it stable and backed up.
3. Set NINJAONE_CLIENT_SECRET in the process environment or local .env for the development env:// resolver. Production must inject a secret-manager-backed CredentialResolver.
4. Create the NinjaOne integration using integration_id=ninjaone, vendor NinjaOne, the correct tenant base URL (https://eu.ninjarmm.com, https://app.ninjarmm.com or https://oc.ninjarmm.com), auth_mode=application or delegated, credential_ref=env://NINJAONE_CLIENT_SECRET, and config_json.client_id plus documented scopes.
5. For delegated, register the exact callback URI under /api/v1/integrations/ninjaone/oauth/callback. Production must use HTTPS. The IdP token must contain sid, and the tenant user mapping must be active.
6. The integration creation seeds five NinjaOne tool records disabled. Enable only the read operations needed and grant their permissions. Assign exact device IDs as resource scopes for device detail and scripting-options tools.
7. Test one read operation via the application or MCP and confirm the connector uses the intended identity. A green harness authorization decision does not override NinjaOne's API permission checks.

M2M uses client credentials and caches the access token in process memory for the tenant/integration/config. Technician delegated OAuth uses authorization code + PKCE S256 and stores encrypted access/refresh token ciphertext per tenant/principal/OIDC sid/integration. A different technician or browser session cannot reuse the credential. The callback consumes state before exchanging the code; if the exchange fails, start a new sign-in rather than replaying the state.

### Enable MCP

1. Install python -m pip install -e ".[dev,workflow,mcp]".
2. Set MCP_ENABLED=true, MCP_RESOURCE_URL and explicit MCP_ALLOWED_HOSTS. For a local-only setup use http://localhost:8000/mcp and localhost:8000. Configure MCP_ALLOWED_ORIGINS only for approved browser client origins.
3. Restart the API and verify the Streamable HTTP MCP endpoint at /mcp. MCP uses the same OIDC issuer/audience/JWKS as FastAPI.
4. Verify that only the expected five read-only NinjaOne tools are listed. Listing does not enable a tool: every call still uses ToolGateway and database policy.
5. Test an ungranted tool, an out-of-scope device, disabled integration and disabled tool; each must fail before the NinjaOne connector is invoked.

### Troubleshooting

- OAuth authorize returns an active-user error: provision and activate the exact OIDC subject in the tenant directory.
- Delegated sign-in refuses a missing session ID: verify the IdP token includes sid; do not replace it with a client-supplied value.
- OAuth callback reports invalid/consumed state: start a new authorization; the state cannot be replayed.
- Token encryption not configured or decrypt fails: verify the same Fernet key is configured on every worker that shares the database. Do not rotate it without a re-encryption plan.
- MCP returns 421 Misdirected Request: add the exact public host (and required host:* entry) to MCP_ALLOWED_HOSTS, then restart.
- MCP returns 401: verify bearer token signature, issuer, audience and JWKS configuration against the harness OIDC settings.
- MCP lists a tool but invocation is denied: enable the tool and integration, then inspect the technician's permission grant and exact device resource scope.
- NinjaOne returns 403: the vendor-side API application/technician does not have the necessary NinjaOne permissions. Harness RBAC cannot elevate the external identity.
- Script execution is not available: this branch deliberately exposes only script metadata and scripting options; approved execution belongs to Phase 12.
