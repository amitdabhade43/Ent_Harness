import time

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from harness.approvals.service import (
    ApprovalMismatch,
    ApprovalNotAuthorized,
    ApprovalService,
    SQLAlchemyApprovalRepository,
)
from harness.execution.coordinator import ExecutionCoordinator
from harness.execution.repository import IdempotencyConflict, SQLAlchemyExecutionRepository
from harness.execution.verification import VerificationRegistry, VerificationResult
from harness.integrations.base import ConnectorExecutionContext, ConnectorRegistry
from harness.persistence.models import Base
from harness.security.authorization import AuthorizationGateway
from harness.security.models import AuthorizationPolicy, PrincipalContext
from harness.tools.contracts import ToolContract
from harness.tools.gateway import ToolGateway
from harness.tools.registry import ToolRegistry


class FakeConnector:
    connector_id = "test-connector"

    def __init__(self):
        self.calls = 0

    async def health_check(self):
        return {"status": "ok"}

    async def invoke(self, operation_id, payload, context: ConnectorExecutionContext):
        self.calls += 1
        return {"device_id": payload["device_id"], "state": "enabled"}


class GoodVerifier:
    async def verify(self, *, payload, operation_result):
        return VerificationResult(
            verified=True,
            summary="Readback matched.",
            evidence={"state": operation_result["state"]},
        )


@pytest.fixture
async def services():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    approvals = ApprovalService(SQLAlchemyApprovalRepository(sessions))
    executions = SQLAlchemyExecutionRepository(sessions)
    tools = ToolRegistry()
    contract = ToolContract(
        tool_id="test.device.enable",
        version="1",
        description="Enable device",
        integration_id="test-connector",
        operation_id="device.enable",
        risk="high",
        permission="device:write",
        input_schema={
            "type": "object",
            "required": ["device_id"],
            "properties": {
                "device_id": {"type": "string"},
                "operation_note": {"type": "string"},
            },
            "additionalProperties": False,
        },
        output_schema={
            "type": "object",
            "required": ["device_id", "state"],
            "properties": {
                "device_id": {"type": "string"},
                "state": {"type": "string"},
            },
            "additionalProperties": False,
        },
        resource_scope_required=True,
        resource_ref_field="device_id",
        enabled=True,
    )
    tools.register(contract)
    connector = FakeConnector()
    connectors = ConnectorRegistry()
    connectors.register(connector)
    gateway = ToolGateway(tools, connectors, AuthorizationGateway())
    verifiers = VerificationRegistry()
    verifiers.register(contract.tool_id, GoodVerifier())
    coordinator = ExecutionCoordinator(
        gateway=gateway,
        approvals=approvals,
        executions=executions,
        verifiers=verifiers,
    )
    yield approvals, coordinator, connector, contract
    await engine.dispose()


def requester():
    return PrincipalContext(
        principal_id="tech-1",
        tenant_id="tenant-a",
        principal_type="technician",
        roles=("helpdesk",),
        authenticated=True,
    )


def approver():
    return PrincipalContext(
        principal_id="admin-1",
        tenant_id="tenant-a",
        principal_type="administrator",
        roles=("it-approver",),
        authenticated=True,
    )


def policy():
    return AuthorizationPolicy(
        version="policy-v1",
        role_permissions={"helpdesk": ("device:write",)},
        resource_scopes_by_role={"helpdesk": ("device-1",)},
        approval_required_risks=("high", "destructive"),
    )


async def create_and_approve(approvals, contract, owner, payload, action_id):
    now = int(time.time())
    pending = await approvals.create(
        requester=owner,
        contract=contract,
        payload=payload,
        action_id=action_id,
        policy_version="policy-v1",
        action_summary="Enable device",
        required_approver_roles=("it-approver",),
        now_epoch=now,
    )
    approved = await approvals.decide(
        approval_id=pending.approval_id,
        approver=approver(),
        decision="approved",
        now_epoch=now + 1,
    )
    assert approved.status == "approved"
    return pending


@pytest.mark.asyncio
async def test_self_approval_is_rejected_then_exact_action_executes(services):
    approvals, coordinator, connector, contract = services
    owner = requester()
    now = int(time.time())
    pending = await approvals.create(
        requester=owner,
        contract=contract,
        payload={"device_id": "device-1"},
        action_id="action-1",
        policy_version="policy-v1",
        action_summary="Enable device",
        required_approver_roles=("it-approver",),
        now_epoch=now,
    )
    with pytest.raises(ApprovalNotAuthorized):
        await approvals.decide(
            approval_id=pending.approval_id,
            approver=owner,
            decision="approved",
            now_epoch=now + 1,
        )
    await approvals.decide(
        approval_id=pending.approval_id,
        approver=approver(),
        decision="approved",
        now_epoch=now + 1,
    )
    result = await coordinator.execute(
        principal=owner,
        policy=policy(),
        tool_id=contract.tool_id,
        payload={"device_id": "device-1"},
        trace_id="trace-1",
        action_id="action-1",
        idempotency_key="idem-1",
        approval_id=pending.approval_id,
    )
    assert result["verification"]["verified"] is True
    assert connector.calls == 1


@pytest.mark.asyncio
async def test_approval_parameter_mismatch_cannot_execute(services):
    approvals, coordinator, connector, contract = services
    owner = requester()
    original = {"device_id": "device-1", "operation_note": "initial"}
    pending = await create_and_approve(approvals, contract, owner, original, "action-2")
    with pytest.raises(ApprovalMismatch):
        await coordinator.execute(
            principal=owner,
            policy=policy(),
            tool_id=contract.tool_id,
            payload={"device_id": "device-1", "operation_note": "changed"},
            trace_id="trace-1",
            action_id="action-2",
            idempotency_key="idem-2",
            approval_id=pending.approval_id,
        )
    assert connector.calls == 0


@pytest.mark.asyncio
async def test_duplicate_idempotency_key_returns_cached_success(services):
    approvals, coordinator, connector, contract = services
    owner = requester()
    pending = await create_and_approve(
        approvals, contract, owner, {"device_id": "device-1"}, "action-3"
    )
    kwargs = {
        "principal": owner,
        "policy": policy(),
        "tool_id": contract.tool_id,
        "payload": {"device_id": "device-1"},
        "trace_id": "trace-1",
        "action_id": "action-3",
        "idempotency_key": "idem-3",
        "approval_id": pending.approval_id,
    }
    first = await coordinator.execute(**kwargs)
    second = await coordinator.execute(**kwargs)
    assert first == second
    assert connector.calls == 1


@pytest.mark.asyncio
async def test_idempotency_key_cannot_be_reused_for_changed_action(services):
    approvals, coordinator, connector, contract = services
    owner = requester()
    original = {"device_id": "device-1", "operation_note": "initial"}
    pending = await create_and_approve(
        approvals, contract, owner, original, "action-4"
    )
    kwargs = {
        "principal": owner,
        "policy": policy(),
        "tool_id": contract.tool_id,
        "payload": original,
        "trace_id": "trace-1",
        "action_id": "action-4",
        "idempotency_key": "idem-4",
        "approval_id": pending.approval_id,
    }
    await coordinator.execute(**kwargs)
    with pytest.raises(IdempotencyConflict):
        await coordinator.execute(**{**kwargs, "payload": {
            "device_id": "device-1", "operation_note": "changed"
        }})
    assert connector.calls == 1
