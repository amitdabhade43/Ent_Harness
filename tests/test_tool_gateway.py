import pytest

from harness.integrations.base import ConnectorExecutionContext, ConnectorRegistry
from harness.security.authorization import AuthorizationGateway
from harness.security.models import AuthorizationPolicy, PrincipalContext
from harness.tools.contracts import ToolContract
from harness.tools.gateway import (
    ToolAccessDenied,
    ToolApprovalRequired,
    ToolGateway,
    ToolInputInvalid,
)
from harness.tools.registry import ToolRegistry


class FakeConnector:
    connector_id = "test-connector"

    def __init__(self):
        self.calls = 0

    async def health_check(self):
        return {"status": "ok"}

    async def invoke(self, operation_id, payload, context: ConnectorExecutionContext):
        self.calls += 1
        return {"device_id": payload["device_id"], "state": "online"}


def setup_gateway(risk="read", enabled=True):
    tool = ToolContract(
        tool_id="test.device.read",
        version="1",
        description="Read a test device",
        integration_id="test-connector",
        operation_id="device.read",
        risk=risk,
        permission="device:read",
        input_schema={"type": "object", "required": ["device_id"], "properties": {"device_id": {"type": "string"}}},
        output_schema={"type": "object", "required": ["device_id", "state"], "properties": {"device_id": {"type": "string"}, "state": {"type": "string"}}},
        resource_scope_required=True,
        resource_ref_field="device_id",
        enabled=enabled,
    )
    tools = ToolRegistry()
    tools.register(tool)
    connector = FakeConnector()
    connectors = ConnectorRegistry()
    connectors.register(connector)
    return ToolGateway(tools, connectors, AuthorizationGateway()), connector


def identity():
    return PrincipalContext(
        principal_id="tech-1", tenant_id="tenant-a", principal_type="technician",
        roles=("helpdesk",), authenticated=True,
    )


def policy():
    return AuthorizationPolicy(
        version="policy-1",
        role_permissions={"helpdesk": ("device:read",)},
        resource_scopes_by_role={"helpdesk": ("device-1",)},
    )


@pytest.mark.asyncio
async def test_gateway_validates_authorizes_and_invokes() -> None:
    gateway, connector = setup_gateway()
    result = await gateway.invoke(
        principal=identity(), policy=policy(), tool_id="test.device.read",
        payload={"device_id": "device-1"}, trace_id="trace-1", action_id="action-1",
    )
    assert result["result"]["state"] == "online"
    assert connector.calls == 1


@pytest.mark.asyncio
async def test_gateway_denies_out_of_scope_before_connector_call() -> None:
    gateway, connector = setup_gateway()
    with pytest.raises(ToolAccessDenied):
        await gateway.invoke(
            principal=identity(), policy=policy(), tool_id="test.device.read",
            payload={"device_id": "device-2"}, trace_id="trace-1", action_id="action-2",
        )
    assert connector.calls == 0


@pytest.mark.asyncio
async def test_gateway_never_executes_when_approval_is_required() -> None:
    gateway, connector = setup_gateway(risk="high")
    with pytest.raises(ToolApprovalRequired):
        await gateway.invoke(
            principal=identity(), policy=policy(), tool_id="test.device.read",
            payload={"device_id": "device-1"}, trace_id="trace-1", action_id="action-3",
        )
    assert connector.calls == 0


@pytest.mark.asyncio
async def test_gateway_rejects_invalid_input_before_authorization_or_execution() -> None:
    gateway, connector = setup_gateway()
    with pytest.raises(ToolInputInvalid):
        await gateway.invoke(
            principal=identity(), policy=policy(), tool_id="test.device.read",
            payload={"wrong": "device-1"}, trace_id="trace-1", action_id="action-4",
        )
    assert connector.calls == 0
