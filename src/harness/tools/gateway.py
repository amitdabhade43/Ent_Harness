"""Runtime tool gateway: schema validation and authorization before connector invocation."""

from typing import Any, Protocol

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

from harness.integrations.base import ConnectorExecutionContext, ConnectorRegistry
from harness.security.authorization import AuthorizationGateway
from harness.security.models import (
    AuthorizationDecision,
    AuthorizationPolicy,
    PrincipalContext,
    ToolAuthorizationRequest,
)
from harness.tools.contracts import ToolContract
from harness.tools.registry import ToolRegistry


class ToolInvocationError(RuntimeError):
    pass


class ToolAccessDenied(ToolInvocationError):
    pass


class ToolApprovalRequired(ToolInvocationError):
    pass


class ToolInputInvalid(ToolInvocationError):
    pass


class ToolOutputInvalid(ToolInvocationError):
    pass


class RuntimeConfigurationSource(Protocol):
    async def resolve_principal(self, principal: PrincipalContext) -> PrincipalContext: ...

    async def resolve_authorization_policy(self, principal: PrincipalContext) -> AuthorizationPolicy: ...

    async def resolve_tool_contract(
        self, principal: PrincipalContext, tool_id: str
    ) -> ToolContract: ...


class ToolGateway:
    """The only supported path from an agent/runtime to a connector tool."""

    def __init__(
        self,
        tools: ToolRegistry,
        connectors: ConnectorRegistry,
        authorization: AuthorizationGateway,
        *,
        runtime_configuration: RuntimeConfigurationSource | None = None,
    ) -> None:
        self._tools = tools
        self._connectors = connectors
        self._authorization = authorization
        self._runtime_configuration = runtime_configuration

    @property
    def runtime_bound(self) -> bool:
        return self._runtime_configuration is not None

    def evaluate(
        self,
        *,
        principal: PrincipalContext,
        policy: AuthorizationPolicy,
        tool_id: str,
        payload: dict[str, Any],
    ) -> tuple[ToolContract, AuthorizationDecision]:
        """Validate a call with an explicitly supplied trusted policy snapshot."""

        contract = self._tools.get(tool_id)
        return self._evaluate_contract(
            contract=contract, principal=principal, policy=policy, payload=payload
        )

    def _evaluate_contract(
        self,
        *,
        contract: ToolContract,
        principal: PrincipalContext,
        policy: AuthorizationPolicy,
        payload: dict[str, Any],
    ) -> tuple[ToolContract, AuthorizationDecision]:
        if not contract.enabled:
            raise ToolAccessDenied("Tool is disabled by platform administration.")
        try:
            Draft202012Validator.check_schema(contract.input_schema)
            Draft202012Validator(contract.input_schema).validate(payload)
        except (SchemaError, ValidationError) as exc:
            raise ToolInputInvalid("Tool input does not match the registered schema.") from exc

        resource_ref = None
        if contract.resource_ref_field:
            value = payload.get(contract.resource_ref_field)
            if isinstance(value, str):
                resource_ref = value or None
            elif isinstance(value, int) and not isinstance(value, bool):
                resource_ref = str(value)
            else:
                resource_ref = None
        decision = self._authorization.authorize(
            principal,
            ToolAuthorizationRequest(
                tool_id=contract.tool_id,
                permission=contract.permission,
                tenant_id=principal.tenant_id,
                risk=contract.risk,
                resource_ref=resource_ref,
                resource_scope_required=contract.resource_scope_required,
            ),
            policy,
        )
        return contract, decision

    async def invoke(
        self,
        *,
        principal: PrincipalContext,
        policy: AuthorizationPolicy | None = None,
        tool_id: str,
        payload: dict[str, Any],
        trace_id: str,
        action_id: str,
        approval_verified: bool = False,
    ) -> dict[str, Any]:
        # approval_verified is an internal service flag. It must never be exposed as a
        # user/model tool argument; only the ExecutionCoordinator sets it after consuming
        # an exact-action approval record.
        if self._runtime_configuration is not None:
            try:
                # Fresh tenant-scoped reads on every invocation make revocations,
                # policy activation and tool/integration disablement effective immediately.
                current_principal = await self._runtime_configuration.resolve_principal(principal)
                contract = await self._runtime_configuration.resolve_tool_contract(current_principal, tool_id)
                current_policy = await self._runtime_configuration.resolve_authorization_policy(current_principal)
            except Exception as exc:
                raise ToolAccessDenied(
                    "Current tenant runtime configuration could not be verified; execution was stopped."
                ) from exc
        else:
            contract = self._tools.get(tool_id)
            current_policy = policy
            current_principal = principal
            if current_policy is None:
                raise ToolAccessDenied("A trusted authorization policy is required.")

        contract, decision = self._evaluate_contract(
            contract=contract,
            principal=current_principal,
            policy=current_policy,
            payload=payload,
        )
        if decision.effect == "DENY":
            raise ToolAccessDenied(f"{decision.reason_code}: {decision.reason}")
        if decision.effect == "REQUIRE_APPROVAL" and not approval_verified:
            raise ToolApprovalRequired(f"{decision.reason_code}: approval must be completed first.")

        connector = self._connectors.get(contract.integration_id)
        context = ConnectorExecutionContext(
            principal=current_principal,
            trace_id=trace_id,
            action_id=action_id,
            integration_id=contract.integration_id,
        )
        result = await connector.invoke(contract.operation_id, payload, context)
        try:
            Draft202012Validator.check_schema(contract.output_schema)
            Draft202012Validator(contract.output_schema).validate(result)
        except (SchemaError, ValidationError) as exc:
            raise ToolOutputInvalid("Connector result does not match the registered output schema.") from exc
        return {
            "tool_id": contract.tool_id,
            "integration_id": contract.integration_id,
            "operation_id": contract.operation_id,
            "action_id": action_id,
            "policy_version": decision.policy_version,
            "result": result,
        }
