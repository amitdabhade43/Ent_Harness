# Phase 4 — Tool Registry and Integration Framework

## Included
- Versioned Pydantic tool contracts and an in-process registry.
- Connector protocol and connector registry.
- Shared ToolGateway validates JSON Schema input/output and calls the Phase 2 authorization gateway before any connector invocation.
- Approval-required and denied outcomes stop execution before the connector is called.
- NinjaOne adapter boundary requiring reviewed operation bindings and an injected transport; no vendor endpoint paths or secrets are hardcoded.

## Deliberate limitations
- Registry and connector registrations are in-memory; persistent admin management arrives in later phases.
- The transport implementation, credential resolver, rate limiting, idempotent write handling and audit persistence are not included yet.
- NinjaOne operations are not enabled by default. Operation bindings must be sourced from reviewed API metadata and tested against the tenant.
- No generic arbitrary HTTP/MCP call is exposed to agents.

## Local verification
`python -m pip install -e ".[dev,workflow]" && pytest`

## Exit gate
Tool schema, deny, resource-scope, approval-required and connector contract tests pass. No connector call is possible without a successful gateway authorization decision.
