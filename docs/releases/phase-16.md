# Phase 16 — Dynamic NinjaOne OpenAPI discovery

**Branch:** phase-16-dynamic-ninjaone-openapi-discovery  
**Base:** Phase 15 final documentation head c62ba638e0f998b9b366d1eb5c449714303a0201  
**Scope:** Tenant-versioned OpenAPI discovery, operation/field search, schema inspection, explicit review and tightly constrained GET execution.

## Delivered

- Added bounded OpenAPI 3.0/3.1 parsing with local JSON Pointer expansion, external/unresolved reference rejection, recursive-reference handling and nullable normalization.
- Added tenant-scoped immutable catalogue snapshots and SHA-256 digests, normalized operation records, searchable nested parameter/request/response/component fields, and paginated operation/field search.
- Added Platform Owner catalogue import, inspect, review and revoke APIs.
- Only bodyless, non-deprecated GET operations on fixed /v2/ paths with supported scalar path/query parameters and non-destructive semantics are review candidates.
- Review creates or updates a disabled NinjaOne AdminTool with risk=read using the audited admin control plane. It does not create permissions, resource grants or enablement.
- Added exact catalogue version/hash binding. A new import disables old reviewed tools and invalidates bindings; re-review is required and updates only the matching disabled tool.
- Added a dynamic NinjaOne connector that validates the current binding, catalogue, tool/integration status, permission, input schema and resource scope, then forwards GET only through the existing fixed-origin transport.
- Added reviewed query-name allowlists, scalar query validation and URL-encoded path values.
- Added migration 0006_ninjaone_openapi_catalog and focused parser/search/review/re-review/tenant-isolation/transport tests.

## APIs

- POST /api/v1/ninjaone/openapi/catalog/import
- GET /api/v1/ninjaone/openapi/catalog
- GET /api/v1/ninjaone/openapi/operations
- GET /api/v1/ninjaone/openapi/fields
- GET /api/v1/ninjaone/openapi/operations/{runtime_operation_id}
- POST /api/v1/ninjaone/openapi/operations/{runtime_operation_id}/review
- POST /api/v1/ninjaone/openapi/operations/{runtime_operation_id}/revoke

## Safety boundaries

- Imported OpenAPI server URLs/base URLs are ignored; the fixed NinjaOne transport host allowlist remains authoritative.
- Discovery never creates an enabled tool or a permission grant.
- Execution is GET-only and requires a reviewed, current catalogue hash/version.
- POST, PUT, PATCH, DELETE, request bodies, unsupported parameter shapes and destructive/action-oriented operations remain discovery-only.
- Current ToolGateway policy, permissions, resource scope and integration enablement continue to apply.
- Catalogue refresh disables old reviewed tools and invalidates bindings; explicit re-review is mandatory.

## Validation

CI pending. Record the exact Actions run, test count, coverage, migration, dependency-audit and frontend results after the final branch head completes CI.