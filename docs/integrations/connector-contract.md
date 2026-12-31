# Enterprise Connector Contract

## Purpose

A connector translates a stable harness operation into a vendor-specific API or protocol. It does not make enterprise authorization decisions and cannot bypass the shared tool gateway.

## Connector metadata

Every connector declares:
- Stable connector ID, vendor, product, version, tenant mapping, environment, lifecycle status, and owner.
- Authentication mode: application/M2M, delegated user, workload identity, certificate, or other documented method.
- Credential reference (never the secret value).
- Supported operations and schemas.
- Required permissions/scopes and any vendor-side role prerequisites.
- Data classification, rate limits, pagination, async-job behavior, timeout, retries, and idempotency.
- Risk rating, approval requirement, and resource-scope requirements.
- Health check and operation verification strategy.

## Operation contract

Each operation has a stable ID and version, description, input/output schema, read/write/destructive classification, required tool grant, resource selector, idempotency declaration, timeout/retry policy, redaction rules, and optional verification operation.

The gateway validates and authorizes before calling the connector. The connector receives an immutable execution context with tenant, actor/delegated identity, action ID, trace ID, policy/approval references, and a secret resolver—not arbitrary caller-provided authority.

## Required behavior

- Validate vendor responses and normalize errors.
- Preserve vendor request/operation IDs for audit correlation.
- Implement pagination and rate-limit handling.
- Never automatically retry a non-idempotent write unless a safe reconciliation strategy proves it did not occur.
- Distinguish authentication, authorization, validation, conflict, rate-limit, timeout, unavailable, and unknown-outcome failures.
- Redact tokens, passwords, secrets, personal data and vendor response fields not needed by the caller.
- Provide independent readback for state-changing operations where the vendor supports it.
- Emit structured lifecycle events without embedding secret values.

## Initial connector sequence

1. NinjaOne — migrate existing endpoint, inventory, access and approved script-library capabilities behind the shared contracts.
2. Microsoft Graph / Entra ID — users, groups, directory and Intune capabilities with distinct application and delegated authorization.
3. ITSM — choose the organization's primary platform (for example ServiceNow or Jira Service Management).
4. Endpoint/security and CMDB.
5. Cloud, network, SIEM, vulnerability, backup, HR, collaboration and DevOps according to demand.

Connector candidates are not considered implemented until authentication, scopes, operation schemas, policy mapping, error handling, verification, audit and tests are complete.
