# Production Readiness Checklist

A phase branch is not production-ready until its environment-specific controls are configured and verified.

## Identity and access
- [ ] Configure OIDC issuer, API audience and HTTPS JWKS endpoint from the organization's identity provider.
- [ ] Assign the `platform-owner` application role only to approved administrator accounts.
- [ ] Validate issuer, audience, signature, exp, iat, tenant and subject using real test tokens.
- [ ] Configure short-lived access tokens and provider-side session revocation/conditional access.
- [ ] Decide how role/group changes propagate and how long cached tokens remain valid.
- [ ] Configure step-up authentication for privileged and break-glass actions.
- [ ] Keep service-principal identities distinct from delegated technician identities.

## Database and recovery
- [ ] Use PostgreSQL with TLS and private network access.
- [ ] Run Alembic migrations as a deployment job, not automatically at API startup.
- [ ] Give application roles only required SELECT/INSERT/UPDATE permissions; isolate audit insertion permissions.
- [ ] Configure backups, point-in-time recovery, encryption, retention and quarterly restore tests.
- [ ] Test concurrent approval consumption and idempotency under PostgreSQL.
- [ ] Configure database pool sizes, timeouts, and connection health checks.

## Secrets and integrations
- [ ] Connect an enterprise secret manager and configure secret references per tenant/integration.
- [ ] Rotate credentials and validate expiry alerts.
- [ ] Use separate app registrations/service principals per environment.
- [ ] Grant least-privilege vendor API scopes; record delegated versus application identity.
- [ ] Test each connector in a non-production tenant.
- [ ] Confirm vendor-side audit logs and harness audit correlation are enabled.
- [ ] Do not enable connector operations until schemas, policy, risk, approval and verification are reviewed.

## Audit and compliance
- [ ] Export audit events to independently controlled immutable/WORM storage.
- [ ] Configure signing keys or external signatures for audit checkpoints.
- [ ] Restrict audit table update/delete rights and DBA access.
- [ ] Alert on hash-chain verification failures, gaps, retention changes and export failures.
- [ ] Set data classification, retention, legal hold and data residency policies.
- [ ] Review compliance mappings with control owners; do not equate evidence generation with certification.

## Runtime and network
- [ ] Terminate TLS at a trusted ingress; validate forwarded headers only from trusted proxies.
- [ ] Configure rate limiting, request size limits, WAF, IP allowlists and egress controls at the gateway.
- [ ] Keep API, database, workers and connector egress in segregated network zones.
- [ ] Configure task concurrency, model budgets, tool-call budgets and timeouts.
- [ ] Use persistent LangGraph checkpoints and separate authoritative task/approval/audit records.
- [ ] Add queue workers and dead-letter handling before event-driven production workloads.
- [ ] Configure OpenTelemetry traces, metrics, structured logs and alert thresholds.
- [ ] Run load, soak, dependency failure, timeout, cancellation and disaster-recovery tests.

## Deployment and change management
- [ ] Pin dependency lock files and container image digests.
- [ ] Scan dependencies, container images and source code in CI.
- [ ] Sign and attest build artifacts; protect release branches and require reviews.
- [ ] Deploy with non-root container identity and read-only filesystem where possible.
- [ ] Store environment configuration outside the repository.
- [ ] Document rollback and forward-only migration strategy.
- [ ] Complete threat model, penetration test, privacy review and operational sign-off.

## Explicit implementation limitations in this repository
- Admin CRUD APIs and complete Admin UI data binding remain incomplete.
- RBAC persistence and policy administration are not yet connected to the API.
- OIDC currently validates signed bearer tokens, but does not implement browser login redirects, refresh-token storage, server-side session revocation, or a user/role provisioning UI.
- Secret-manager drivers and live OAuth token acquisition are interfaces/configuration tasks, not included credentials.
- Production immutable WORM evidence storage/signing is not connected.
- Microsoft Graph and ServiceNow connectors are adapters and mock-tested only; real tenant validation is required.
