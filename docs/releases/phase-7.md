# Phase 7 — Audit, Reporting and Compliance

## Included
- Per-tenant append-only audit event records and sequence/hash-chain heads.
- Recursive credential-field redaction before audit data is persisted.
- Chain verification, event listing, and JSON evidence export.
- Tenant-scoped operational reporting by event type and outcome.
- Admin-governed compliance control registry and tenant-specific assessments linked to actual audit event IDs.
- A compliant assessment cannot be recorded without evidence, and evidence IDs must belong to the assessing tenant.

## Integrity and retention boundary
The hash chain detects modification, deletion, or reordering within the stored event sequence. It does not, by itself, make a database immutable: a database owner able to rewrite both the events and chain head could recompute hashes. Production deployment must use separate write-only application DB credentials, restricted DBA access, integrity monitoring, backup, and export/replication to independent WORM or equivalent immutable storage. A signing-key-backed event signature and external evidence sink remain deployment hardening tasks.

## Deliberate limitations
- Reporting/compliance service layer is implemented; authenticated admin HTTP routes and dashboard data binding depend on identity/session endpoints and the remaining admin-console work.
- Framework control IDs are not pre-seeded; administrators must register a reviewed control catalogue rather than rely on unvalidated mappings.
- Database schema creation is available for development/tests; Alembic migrations and production retention jobs remain operational-readiness work.

## Local verification
`python -m pip install -e ".[dev,workflow]" && pytest`

## Exit gate
Redaction, chain-verification, tampering detection, tenant-scoped reporting and evidence-linked assessment tests pass. Production must demonstrate independent immutable evidence retention before compliance claims.
