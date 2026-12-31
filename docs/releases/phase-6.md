# Phase 6 — Approval, Execution and Verification

## Included
- SQLAlchemy async persistence models for approval and execution records.
- Durable approval envelopes bound to tenant, requester, delegated identity, action ID, tool operation, resource, canonical parameter hash, policy version, approver roles and expiry.
- Separation-of-duties enforcement and approver-role checks.
- Atomic one-time approval consumption.
- Tenant-scoped idempotency records that return cached completed results and reject changed parameters or unresolved previous executions.
- ToolGateway approval handoff used only by the internal ExecutionCoordinator.
- Independent verifier registry; all non-read operations require a verifier before connector invocation.
- SQLAlchemy async session factory; SQLite is used only for repository tests, PostgreSQL/asyncpg for deployments.

## Failure behavior
An execution left in `running`, `unknown`, or `verification_failed` is not blindly retried. It requires reconciliation against the vendor's external state. An HTTP success that fails independent verification is not reported as completed.

## Deliberate limitations
- Database migrations and production secret-store integration still need implementation.
- Approval API routes and GenUI cards arrive with later administration/API phases.
- Verification handlers must be implemented per state-changing integration operation.
- The repository uses transactional row locking and unique constraints; production PostgreSQL concurrency/load tests are still required.

## Local verification
`python -m pip install -e ".[dev,workflow]" && pytest`

## Exit gate
Rejection, self-approval, expiry, altered action, replay, idempotency, no-verifier, and failed-readback tests must pass. A write may only be completed after a successful verifier result.
