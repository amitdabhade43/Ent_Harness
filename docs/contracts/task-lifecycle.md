# Task Lifecycle Contract

## Status values

- `RECEIVED`: accepted by the API.
- `AUTHENTICATING`: principal/session context is being established.
- `UNDERSTANDING`: intent and referenced entities are being resolved.
- `NEEDS_INPUT`: a required identity, resource, or parameter is ambiguous or missing.
- `PLANNING`: a bounded plan is being created.
- `AUTHORIZING`: actions are being checked by the enterprise control plane.
- `AWAITING_APPROVAL`: one or more exact action envelopes require approval.
- `EXECUTING`: approved/allowed operations are running.
- `VERIFYING`: external state is being read back.
- `COMPLETED`: all required outcomes are verified.
- `PARTIAL`: some outcomes succeeded while one or more did not.
- `FAILED`: the task failed without a verified successful outcome.
- `CANCELLED`: execution was safely cancelled.

## Transition invariants

- A task cannot execute before authentication and authorization.
- `NEEDS_INPUT` does not auto-resume until the missing information is supplied and revalidated.
- `AWAITING_APPROVAL` resumes only after the approval service confirms an unexpired approval matching the canonical action hash and current policy constraints.
- Policy and resource authorization are rechecked immediately before execution.
- A timeout after a write enters an unknown/reconciliation path; it is not treated as a definite failure or retried blindly.
- `COMPLETED` requires verification evidence for every required external effect.
- `PARTIAL` includes per-action outcomes and unresolved work.
- Cancellation stops future actions; already-submitted external operations are reconciled.

## Task identifiers

Use opaque task IDs, action IDs, trace IDs, and tenant IDs. User-facing display names are not identifiers. A task stores timestamps, current status, requester, channel, tenant, plan summary, actions, approvals, execution records, verification results, and final outcome.
