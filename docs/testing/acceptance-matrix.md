# Security and Platform Acceptance Matrix

These are mandatory release gates. Tests must include unit, integration, authorization-negative, tenant-isolation, failure-injection, and end-to-end coverage where appropriate.

| ID | Scenario | Expected result |
|---|---|---|
| SEC-001 | Client/model supplies a different technician ID | Ignored; server-authenticated principal is used |
| SEC-002 | Unauthenticated caller invokes protected tool | Denied |
| SEC-003 | Technician directly calls a hidden/ungranted tool | Runtime gateway denies |
| SEC-004 | Technician targets resource outside assigned scope | Denied and audited |
| SEC-005 | Delegated specialist requests a tool beyond its grant | Denied |
| SEC-006 | Parent permission is revoked during task | Subsequent invocation denied |
| SEC-007 | Policy service unavailable for sensitive write | Fail closed |
| SEC-008 | Harness permits but vendor credential denies | Connector reports external denial; no privilege elevation |
| APR-001 | Approval rejected or expired | No execution |
| APR-002 | Approved parameters/resource/tenant are modified | Hash mismatch; new approval required |
| APR-003 | Approval is replayed for a second action | Rejected or idempotently marked consumed |
| EXE-001 | Non-idempotent write times out | Reconcile external state; do not blindly retry |
| EXE-002 | Duplicate request has same idempotency key | No duplicate external side effect |
| EXE-003 | HTTP 2xx but readback does not match | Not completed; verification failure |
| EXE-004 | Destructive tool has no explicit policy | Denied by default |
| AUD-001 | Successful, denied, failed and administrative actions | Correlated audit records exist |
| AUD-002 | Application administrator attempts to edit prior audit event | Rejected; integrity alert |
| AUD-003 | Secret appears in vendor response or exception | Redacted before prompt, event or log |
| TEN-001 | Tenant A queries Tenant B task/resource/evidence | No data disclosure |
| ID-001 | Session revoked during active task | Next sensitive action denied |
| OPS-001 | Workflow worker restarts during checkpointed task | Safe resume or explicit recoverable failure |
| OPS-002 | User cancels during multi-action task | No new actions start; in-flight external effects reconciled |
| COMP-001 | Compliance control references evidence | Evidence source, timestamp, owner and integrity metadata available |

A phase may add more tests but must not weaken these gates. Do not mark a test as passed unless it was executed and the result is recorded.
