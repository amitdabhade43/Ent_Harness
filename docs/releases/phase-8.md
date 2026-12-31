# Phase 8 — Enterprise Integration Expansion

## Included
- Fixed-origin HTTPS REST transport with injected access-token provider; bearer token is never tool input.
- Microsoft Graph v1.0 allowlisted read operations for users, groups and Intune managed devices.
- ServiceNow Incident Table API allowlist for list/get/create/update; no delete or caller-selected table/path.
- Safe path escaping, bounded list limits, ServiceNow field allowlist, sanitized HTTP failures and explicit 429 handling.
- MockTransport tests for URL pinning, operation allowlists, identity context, payload allowlisting and safe errors.

## External authorization requirements
Graph endpoints require tenant consent and the correct least-privilege application or delegated permission. Intune managedDevice reads require the applicable Intune licensing and permission. The external token identity remains distinct from the harness principal and must be recorded by the token provider/execution context.
ServiceNow operations require the calling ServiceNow user to hold adequate roles and table/field ACL access. Harness authorization never overrides vendor-side denials.

## Deliberate limitations
- No real tenant credentials or live API calls are configured.
- Access-token providers, OAuth flows, secure secret manager implementations and connector admin APIs remain deployment tasks.
- ServiceNow writes are adapter capabilities only; they must be registered as separate tools with approval and verification before availability.
- Microsoft Graph write operations are not enabled in this phase.
- Further connector families (Intune writes, Defender, CrowdStrike, ServiceNow changes/requests, AWS/Azure, SIEM, network, backups, HR, collaboration) remain separate reviewed additions.

## Local verification
`python -m pip install -e ".[dev,workflow]" && pytest`

## Exit gate
Mocked connector tests pass; external credential mode, permission scopes, tenant isolation, approval, and readback are validated against a non-production test tenant before enabling real integrations.
