# Phase 19 — Automation lifecycle and verification

## Implemented on this branch

- Added bounded validation for NinjaOne's script-run parameter string. The exact caller string is preserved and bound to each device-specific approval; the harness does not invent typed name/value serialization.
- Re-fetches the Automation Library list and device-specific scripting-options for each target before preparing approvals and again before execution.
- Batch requests are limited to ten unique devices and one library script ID. Each target retains its own server-issued run-as option and receives a distinct exact-action approval, action ID and idempotency key.
- Batch and item records persist tenant and owner identity. The batch table stores only the SHA-256 parameter-string hash, not the parameter string itself.
- Batch execution is sequential. Each item rechecks the saved approval and current runtime policy before submission.
- Captures a pre-submit device-activity cursor and timestamp. An ambiguous POST outcome retains this evidence and is marked unknown rather than being automatically retried.
- Reconciliation uses NinjaOne device activities and advances status only for one unique, new, post-submit `SCRIPTING` activity matching the exact device and script name.
- The technician workspace shows per-device approval, submission and reconciliation states. The activity-read tool remains disabled by default and requires `automation:activity:read`.

## Security boundaries

- Only one available Automation Library `SCRIPT` ID is submitted. Built-in `ACTION` entries and script source are not accepted.
- Every target has its own approval and idempotency identity. An approval for one device never authorizes another.
- The full parameter string is included in the human-readable approval summary and its hash is bound to the exact action. The batch table stores only the hash.
- Parameter strings are bounded to 2,048 characters and reject control characters plus NinjaOne's documented forbidden characters: `& | ; $ > < !`.
- Do not place passwords, tokens or other secrets in the parameter string. Use the approved NinjaOne credential/run-as mechanism for execution identity.
- An uncertain POST outcome is not retried automatically. The technician must reconcile against the captured activity cursor.
- Only one unique activity match can advance a run to a terminal state. A submission acknowledgement alone never means completed.

## Verified vendor/API limits

The public NinjaOne `POST /v2/device/{id}/script/run` schema defines `parameters` as a string. The public `GET /v2/automation/scripts` response exposes `scriptParameters` as string entries and `scriptVariables` as metadata, but does not define a generic typed name/value-to-POST serialization contract. This implementation therefore accepts one exact string; it does not synthesize `Name=Value` pairs or claim to validate custom parameter names/types. A tenant-managed typed contract or a confirmed vendor serialization convention remains follow-up work.

The public `GET /v2/device/{id}/activities` response exposes device activity identifiers, timestamps, device IDs, activity types, statuses, results and source/subject labels. It does not define standard script stdout or a numeric process exit-code field. The API/UI therefore report `stdout_available: false` and `exit_code: null`.

References:
- [NinjaOne run script endpoint](https://app.ninjarmm.com/apidocs-beta/core-resources/operations/runScriptOnDevice)
- [NinjaOne Automation Library list](https://app.ninjarmm.com/apidocs-beta/core-resources/operations/getAutomationScripts)
- [NinjaOne device activities](https://app.ninjarmm.com/apidocs-beta/core-resources/operations/getDeviceActivities)
- [NinjaOne automation parameters](https://www.ninjaone.com/docs/endpoint-management/scripting-and-automation/automation-parameters/)

## Remaining acceptance gates

- Run the full backend and frontend CI suite on this commit and fix verified failures.
- Confirm the actual activity record and correlation behavior against a non-production NinjaOne tenant; correlation intentionally fails closed if vendor data differs.
- Enable and grant the read-only activity tool only after an administrator has reviewed it.
- Add a durable worker/queue for long-running batch dispatch before production use.
- Add a versioned tenant parameter-contract registry only after the exact vendor format is established and tested.

## Validation status

No live NinjaOne script was submitted during repository implementation. CI status is pending until GitHub Actions completes for the Phase 19 implementation commit. This branch is not production-ready.
