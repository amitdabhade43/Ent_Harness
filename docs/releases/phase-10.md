# Phase 10 — Model Runtime and Persisted Policy Wiring

## Scope delivered

- Provider-neutral ChatMessage, ModelProviderConfig and ModelCompletion contracts.
- HTTP inference adapters for Foundry Local/OpenAI-compatible endpoints, Ollama, OpenAI, Azure OpenAI and Anthropic.
- Tenant-aware DatabaseModelGateway that resolves the enabled provider from the tenant default_model_provider setting for every call.
- Credential resolver protocol and development env://NAME resolver. Hosted secret-manager schemes require an injected implementation.
- Authenticated POST /api/v1/assistant/interpret endpoint that validates constrained JSON and never executes tools or dispatches a specialist.
- DatabaseRuntimeConfigurationLoader for active tenant policy, tool contract and linked integration checks, enabled specialist views and sanitized runtime snapshots.
- ToolGateway can use the database runtime resolver, reloads tool/integration state and policy for every invocation, and ignores caller-supplied policy snapshots in this mode.
- FastAPI app exposes the runtime loader, ToolGateway factory and Model Gateway when a database is configured.
- No database schema migration is required.

## Security behavior

- Model provider selection is tenant-scoped and server-side.
- Provider endpoints allow HTTPS or explicit loopback/local HTTP only; credentials cannot be embedded in endpoint URLs.
- Provider exceptions do not include provider response bodies or resolved secrets.
- Active tenant user mapping is required for model inference.
- Runtime policy and tool/integration configuration is not cached. Database or policy errors fail closed before connector invocation.
- State-changing tools require an enabled read-only verification tool at runtime.
- The model interpretation endpoint does not invoke tools, approve changes or claim that execution occurred.

## Verification

Automated tests were added for provider request/response protocols, hosted/local credential behavior, provider selection/tenant isolation, active user requirements, policy revocation, stale policy rejection and tool/integration disablement.

Verified on December 31, 2026, at commit 110424aeac514abf2e457f1443b95e6aadcf54ec:

- 60 backend tests passed.
- 76% total backend coverage reported.
- Ruff lint passed.
- Alembic migration validation passed (migrations 0001 and 0002; Phase 10 adds no schema migration).
- pip-audit passed.
- React/TypeScript production build passed.

[View the successful GitHub Actions run](https://github.com/amitdabhade43/Ent_Harness/actions/runs/52947341434).

## Deliberate limitations

- No automatic provider failover, model health routing or per-specialist model assignment.
- No streaming response API or provider SDK-specific tool-calling layer.
- The assistant endpoint is intent interpretation only, not the final multi-turn agent UI.
- Runtime connector instances remain fixed reviewed process registrations. Admin integration metadata does not create arbitrary HTTP adapters.
- Production Vault/Azure Key Vault/AWS Secrets Manager drivers are not shipped; inject an approved CredentialResolver.
- Full supervisor-to-specialist execution, task/worker persistence, MCP transport, technician delegated OAuth, live NinjaOne operation bindings, approved script execution and GenUI/AG-UI remain later work.
- Live credentials and external provider/NinjaOne tenants were not used in automated tests.

## Local checks

    ruff check .
    pytest --cov=harness --cov-report=term-missing
    alembic upgrade head
    cd frontend && npm run build
