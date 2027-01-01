"""Policy-controlled, idempotent execution coordinator."""

import inspect
from typing import Any

from harness.approvals.service import ApprovalService, compute_action_hash
from harness.execution.repository import (
    ExecutionAlreadyStarted,
    IdempotencyConflict,
    SQLAlchemyExecutionRepository,
)
from harness.execution.verification import VerificationFailed, VerificationRegistry
from harness.security.models import AuthorizationPolicy, PrincipalContext
from harness.tools.gateway import (
    ToolAccessDenied,
    ToolApprovalRequired,
    ToolGateway,
)


class ExecutionCoordinator:
    def __init__(
        self,
        *,
        gateway: ToolGateway,
        approvals: ApprovalService,
        executions: SQLAlchemyExecutionRepository,
        verifiers: VerificationRegistry,
    ) -> None:
        self._gateway = gateway
        self._approvals = approvals
        self._executions = executions
        self._verifiers = verifiers

    async def execute_submission(
        self,
        *,
        principal: PrincipalContext,
        policy: AuthorizationPolicy | None,
        payload: dict[str, Any],
        trace_id: str,
        action_id: str,
        idempotency_key: str,
        approval_id: str,
    ) -> dict[str, Any]:
        """Execute only the pre-approved, technician-delegated NinjaOne script submission."""

        if (
            principal.principal_type != "technician"
            or not principal.session_id
            or set(payload) - {"device_id", "script_id", "run_as", "parameters"}
            or not {"device_id", "script_id", "run_as"}.issubset(payload)
            or ("parameters" in payload and not isinstance(payload["parameters"], str))
            or not idempotency_key
            or not approval_id
        ):
            raise ToolAccessDenied("A technician session, exact script envelope, idempotency key and approval are required.")
        if self._gateway.runtime_bound:
            resolved, current_policy, contract, decision = await self._gateway.evaluate_runtime(
                principal=principal,
                tool_id="ninjaone.automation.script.run",
                payload=payload,
            )
        else:
            if policy is None:
                raise ToolAccessDenied("A trusted authorization policy is required.")
            contract, decision = self._gateway.evaluate(
                principal=principal, policy=policy,
                tool_id="ninjaone.automation.script.run", payload=payload,
            )
            resolved, current_policy = principal, policy
        if (
            contract.integration_id != "ninjaone"
            or contract.operation_id != "automation.script.run"
            or contract.risk != "high"
            or contract.permission != "automation:script:run"
            or not contract.resource_scope_required
            or contract.resource_ref_field != "device_id"
            or contract.idempotency != "never_retry"
            or contract.verification_tool_id is not None
        ):
            raise ToolAccessDenied("The registered NinjaOne script-submission contract is not the approved fixed operation.")
        if decision.effect == "DENY":
            raise ToolAccessDenied(f"{decision.reason_code}: {decision.reason}")
        action_hash = compute_action_hash(
            principal=resolved, contract=contract, payload=payload,
            action_id=action_id, policy_version=decision.policy_version,
        )
        existing = await self._executions.lookup(resolved.tenant_id, idempotency_key)
        if existing:
            if existing.action_hash != action_hash:
                raise IdempotencyConflict("Idempotency key is already bound to a different action envelope.")
            if existing.status == "accepted":
                return existing.result or {}
            raise ExecutionAlreadyStarted(
                f"Previous submission is {existing.status}; do not retry it automatically."
            )
        await self._approvals.consume(
            approval_id=approval_id,
            requester=resolved,
            contract=contract,
            payload=payload,
            action_id=action_id,
            policy_version=decision.policy_version,
        )
        execution = await self._executions.start(
            tenant_id=resolved.tenant_id,
            idempotency_key=idempotency_key,
            action_id=action_id,
            action_hash=action_hash,
            tool_id=contract.tool_id,
        )
        try:
            outcome = await self._gateway.invoke(
                principal=resolved, policy=current_policy,
                tool_id=contract.tool_id, payload=payload,
                trace_id=trace_id, action_id=action_id, approval_verified=True,
            )
            submission = outcome.get("result", {})
            if not isinstance(submission, dict) or submission.get("accepted") is not True:
                raise RuntimeError("NinjaOne did not acknowledge script submission.")
            outcome["execution"] = {
                "execution_id": execution.execution_id,
                "status": "accepted",
            }
            outcome["submission"] = {
                "status": "accepted",
                "completion_confirmed": False,
                "output_available": False,
                "exit_code": None,
                "message": "Execution completion is not available from this acknowledgement and requires independent NinjaOne activity readback. Stdout and a numeric exit code are not exposed by the documented activity response.",
            }
            await self._executions.complete(
                execution_id=execution.execution_id,
                result=outcome,
                external_reference=None,
                status="accepted",
                audit_principal=resolved,
            )
            return outcome
        except Exception as exc:
            activity_tracking = getattr(exc, "activity_tracking", None)
            unknown_result = None
            if isinstance(activity_tracking, dict):
                unknown_result = {
                    "result": {"activity_tracking": activity_tracking},
                    "execution": {"execution_id": execution.execution_id, "status": "unknown"},
                    "submission": {
                        "status": "unknown",
                        "completion_confirmed": False,
                        "output_available": False,
                        "exit_code": None,
                        "message": "The submission outcome is unknown. Reconcile the captured NinjaOne activity cursor before taking further action.",
                    },
                }
            await self._executions.mark_unknown(
                execution_id=execution.execution_id,
                reason=f"{type(exc).__name__}: {exc}",
                status="unknown",
                result=unknown_result,
                audit_principal=resolved,
            )
            if unknown_result is not None:
                return unknown_result
            raise

    async def execute(
        self,
        *,
        principal: PrincipalContext,
        policy: AuthorizationPolicy | None,
        tool_id: str,
        payload: dict[str, Any],
        trace_id: str,
        action_id: str,
        idempotency_key: str,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        if not idempotency_key:
            raise ValueError("An idempotency key is required for every execution.")
        if self._gateway.runtime_bound:
            try:
                resolved, current_policy, contract, decision = await self._gateway.evaluate_runtime(
                    principal=principal, tool_id=tool_id, payload=payload,
                )
            except Exception as exc:
                raise ToolAccessDenied("Current tenant identity, tool configuration or policy could not be verified.") from exc
        else:
            if policy is None:
                raise ToolAccessDenied("A trusted authorization policy is required.")
            resolved, current_policy = principal, policy
            contract, decision = self._gateway.evaluate(
                principal=resolved, policy=current_policy, tool_id=tool_id, payload=payload
            )
        if decision.effect == "DENY":
            raise ToolAccessDenied(f"{decision.reason_code}: {decision.reason}")
        if contract.risk != "read":
            # Require an independent verifier before executing a state-changing operation.
            self._verifiers.get(contract.tool_id)

        action_hash = compute_action_hash(
            principal=resolved, contract=contract, payload=payload,
            action_id=action_id, policy_version=decision.policy_version,
        )

        existing = await self._executions.lookup(resolved.tenant_id, idempotency_key)
        if existing:
            if existing.action_hash != action_hash:
                raise IdempotencyConflict(
                    "Idempotency key is already bound to a different action envelope."
                )
            if existing.status == "completed":
                return existing.result or {}
            raise ExecutionAlreadyStarted(
                f"Previous execution is {existing.status}; reconcile it before retrying."
            )

        approval_verified = False
        if decision.effect == "REQUIRE_APPROVAL":
            if not approval_id:
                raise ToolApprovalRequired("An approval record ID is required before execution.")
            await self._approvals.consume(
                approval_id=approval_id,
                requester=resolved,
                contract=contract,
                payload=payload,
                action_id=action_id,
                policy_version=decision.policy_version,
            )
            approval_verified = True
        elif approval_id:
            raise ToolApprovalRequired("An approval was supplied for an operation that does not require it.")

        execution = await self._executions.start(
            tenant_id=resolved.tenant_id,
            idempotency_key=idempotency_key,
            action_id=action_id,
            action_hash=action_hash,
            tool_id=contract.tool_id,
        )
        try:
            outcome = await self._gateway.invoke(
                principal=resolved, policy=current_policy, tool_id=tool_id, payload=payload,
                trace_id=trace_id, action_id=action_id, approval_verified=approval_verified,
            )
            if contract.risk != "read":
                verifier = self._verifiers.get(contract.tool_id)
                verifier_parameters = inspect.signature(verifier.verify).parameters
                verifier_kwargs = {
                    "payload": payload,
                    "operation_result": outcome["result"],
                }
                if "principal" in verifier_parameters:
                    verifier_kwargs["principal"] = resolved
                verification = await verifier.verify(**verifier_kwargs)
                if not verification.verified:
                    await self._executions.mark_unknown(
                        execution_id=execution.execution_id,
                        reason=f"Verification failed: {verification.summary}",
                        status="verification_failed",
                    )
                    raise VerificationFailed(verification.summary)
                outcome["verification"] = {
                    "verified": True,
                    "summary": verification.summary,
                    "evidence": verification.evidence,
                }
            external_reference = outcome["result"].get("external_reference")
            await self._executions.complete(
                execution_id=execution.execution_id,
                result=outcome,
                external_reference=external_reference if isinstance(external_reference, str) else None,
                audit_principal=resolved,
            )
            return outcome
        except Exception as exc:
            await self._executions.mark_unknown(
                execution_id=execution.execution_id,
                reason=f"{type(exc).__name__}: {exc}",
                audit_principal=resolved,
            )
            raise
