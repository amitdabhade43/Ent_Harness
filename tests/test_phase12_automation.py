from __future__ import annotations

import json

import httpx
from sqlalchemy import select
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from harness.approvals.service import ApprovalService, SQLAlchemyApprovalRepository
from harness.execution.coordinator import ExecutionCoordinator
from harness.execution.repository import IdempotencyConflict, SQLAlchemyExecutionRepository
from harness.execution.verification import VerificationRegistry
from harness.integrations.base import ConnectorExecutionContext, ConnectorRegistry
from harness.integrations.ninjaone.adapter import (
    NinjaOneConnector,
    NinjaOneSubmissionUnknown,
    normalize_run_as_options,
)
from harness.integrations.ninjaone.transport import NinjaOneHTTPError, NinjaOneHTTPTransport
from harness.persistence.models import AdminIntegrationRow, AuditEventRow, Base
from harness.security.authorization import AuthorizationGateway
from harness.security.models import AuthorizationPolicy, PrincipalContext
from harness.tools.contracts import ToolContract
from harness.tools.gateway import ToolGateway
from harness.tools.registry import ToolRegistry


def technician(session_id: str = "browser-session-a") -> PrincipalContext:
    return PrincipalContext(
        principal_id="tech-a",
        tenant_id="tenant-a",
        principal_type="technician",
        roles=("automation-operator",),
        session_id=session_id,
        authenticated=True,
    )


def approver() -> PrincipalContext:
    return PrincipalContext(
        principal_id="approver-a",
        tenant_id="tenant-a",
        principal_type="administrator",
        roles=("it-admin",),
        session_id="approver-session",
        authenticated=True,
    )


def script_contract() -> ToolContract:
    return ToolContract(
        tool_id="ninjaone.automation.script.run",
        version="1.0.0",
        description="Submit one reviewed NinjaOne library script.",
        integration_id="ninjaone",
        operation_id="automation.script.run",
        risk="high",
        permission="automation:script:run",
        input_schema={
            "type": "object",
            "required": ["device_id", "script_id", "run_as"],
            "properties": {
                "device_id": {"type": "integer", "minimum": 1},
                "script_id": {"type": "integer", "minimum": 1},
                "run_as": {"type": "string", "minLength": 1, "maxLength": 256},
            },
            "additionalProperties": False,
        },
        output_schema={
            "type": "object",
            "required": ["accepted", "http_status", "device_id"],
            "properties": {
                "accepted": {"type": "boolean", "const": True},
                "http_status": {"type": "integer", "minimum": 200, "maximum": 299},
                "device_id": {"type": "integer", "minimum": 1},
                "completion_confirmed": {"type": "boolean"},
            },
            "additionalProperties": True,
        },
        resource_scope_required=True,
        resource_ref_field="device_id",
        idempotency="never_retry",
        verification_tool_id=None,
        timeout_seconds=60,
        enabled=True,
    )


class AcceptedScriptConnector:
    connector_id = "ninjaone"

    def __init__(self) -> None:
        self.calls = 0

    async def health_check(self):
        return {"status": "ok"}

    async def invoke(self, operation_id, payload, context):
        self.calls += 1
        return {
            "accepted": True,
            "http_status": 204,
            "device_id": payload["device_id"],
            "completion_confirmed": False,
        }


@pytest.mark.asyncio
async def test_approved_submission_is_idempotent_and_never_claims_completion():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    contract = script_contract()
    tools = ToolRegistry()
    tools.register(contract)
    connector = AcceptedScriptConnector()
    connectors = ConnectorRegistry()
    connectors.register(connector)
    gateway = ToolGateway(tools, connectors, AuthorizationGateway())
    approval_repository = SQLAlchemyApprovalRepository(sessions)
    approvals = ApprovalService(approval_repository)
    executions = SQLAlchemyExecutionRepository(sessions)
    coordinator = ExecutionCoordinator(
        gateway=gateway,
        approvals=approvals,
        executions=executions,
        verifiers=VerificationRegistry(),
    )
    owner = technician()
    payload = {"device_id": 101, "script_id": 202, "run_as": "SYSTEM"}
    action_id = "aa000000-0000-4000-8000-000000000001"
    idempotency_key = "bb000000-0000-4000-8000-000000000001"
    policy = AuthorizationPolicy(
        version="policy-12",
        role_permissions={"automation-operator": ("automation:script:run",)},
        resource_scopes_by_role={"automation-operator": ("101",)},
        # The execution coordinator still requires this exact approval even if policy
        # has not configured a blanket approval rule for the high-risk operation.
    )
    pending = await approvals.create(
        requester=owner,
        contract=contract,
        payload=payload,
        action_id=action_id,
        policy_version=policy.version,
        action_summary="Submit approved library script to device 101.",
        required_approver_roles=("it-admin",),
    )
    approved = await approvals.decide(
        approval_id=pending.approval_id,
        approver=approver(),
        decision="approved",
    )
    assert approved.status == "approved"

    result = await coordinator.execute_submission(
        principal=owner,
        policy=policy,
        payload=payload,
        trace_id="trace-script-1",
        action_id=action_id,
        idempotency_key=idempotency_key,
        approval_id=pending.approval_id,
    )
    assert result["result"]["accepted"] is True
    assert result["submission"]["status"] == "accepted"
    assert result["submission"]["completion_confirmed"] is False
    assert "not available from this acknowledgement" in result["submission"]["message"]
    saved = await executions.lookup(owner.tenant_id, idempotency_key)
    assert saved is not None and saved.status == "accepted"
    async with sessions() as session:
        event_types = (await session.scalars(select(AuditEventRow.event_type))).all()
    assert {
        "automation.approval.created",
        "automation.approval.approved",
        "automation.approval.consumed",
        "automation.script.submitted",
    }.issubset(set(event_types))

    replay = await coordinator.execute_submission(
        principal=owner,
        policy=policy,
        payload=payload,
        trace_id="trace-script-1",
        action_id=action_id,
        idempotency_key=idempotency_key,
        approval_id=pending.approval_id,
    )
    assert replay == result
    assert connector.calls == 1

    changed_session = technician("browser-session-b")
    with pytest.raises(IdempotencyConflict):
        await coordinator.execute_submission(
            principal=changed_session,
            policy=policy,
            payload=payload,
            trace_id="trace-script-2",
            action_id=action_id,
            idempotency_key=idempotency_key,
            approval_id=pending.approval_id,
        )
    assert connector.calls == 1
    await engine.dispose()


class RecordingTransport:
    def __init__(self, options):
        self.options = options
        self.calls = []

    async def health_check(self):
        return {"status": "ok"}

    async def request(self, method, path, payload, context):
        self.calls.append((method, path, payload))
        if path.endswith("/scripting/options"):
            return self.options
        if path == "/v2/automation/scripts":
            return {"items": [{
                "id": 202,
                "name": "Approved Library Script",
                "scriptParameters": [],
                "scriptVariables": [],
            }]}
        if path.endswith("/activities"):
            return {"lastNodeActivityId": 50, "activities": []}
        return {
            "accepted": True,
            "http_status": 204,
            "device_id": 101,
            "completion_confirmed": False,
        }


@pytest.mark.asyncio
async def test_adapter_reloads_device_options_and_posts_only_exact_script_envelope():
    options = {
        "scripts": [
            {"type": "SCRIPT", "id": 202, "name": "Approved Library Script"},
            {"type": "ACTION", "id": 303, "name": "Built-in action"},
        ],
        "credentials": {
            "roles": ["SYSTEM", "CURRENT_LOGGED_ON_USER"],
            "credentials": [{"uid": "credential-44", "name": "Preferred Windows Local Admin"}],
        },
    }
    transport = RecordingTransport(options)
    connector = NinjaOneConnector(transport)
    context = ConnectorExecutionContext(
        principal=technician(),
        trace_id="trace-script",
        action_id="action-script",
        integration_id="ninjaone",
    )
    result = await connector.invoke(
        "automation.script.run",
        {"device_id": 101, "script_id": 202, "run_as": "SYSTEM"},
        context,
    )
    assert result["accepted"] is True
    assert transport.calls == [
        ("GET", "/v2/device/101/scripting/options", {}),
        ("GET", "/v2/automation/scripts", {}),
        ("GET", "/v2/device/101/activities", {"pageSize": 200}),
        ("POST", "/v2/device/101/script/run", {
            "type": "SCRIPT", "id": 202, "runAs": "SYSTEM",
        }),
    ]
    assert result["activity_tracking"]["activity_cursor"] == 50
    assert result["activity_tracking"]["script_name"] == "Approved Library Script"
    labels = normalize_run_as_options(options)
    assert {"value": "credential-44", "label": "Preferred Windows Local Admin"} in labels


class FailingSubmissionTransport(RecordingTransport):
    async def request(self, method, path, payload, context):
        if method == "POST":
            self.calls.append((method, path, payload))
            raise TimeoutError("simulated lost response")
        return await super().request(method, path, payload, context)


class ParameterRecordingTransport(RecordingTransport):
    async def request(self, method, path, payload, context):
        if path == "/v2/automation/scripts":
            return {"items": [{
                "id": 202,
                "name": "Approved Library Script",
                "scriptParameters": ["saved preset one"],
                "scriptVariables": [],
            }]}
        return await super().request(method, path, payload, context)


@pytest.mark.asyncio
async def test_adapter_sends_a_bounded_ninjaone_parameter_string_without_rewriting_it():
    options = {
        "scripts": [{"type": "SCRIPT", "id": 202, "name": "Approved Library Script"}],
        "credentials": {"roles": ["SYSTEM"], "credentials": []},
    }
    transport = ParameterRecordingTransport(options)
    connector = NinjaOneConnector(transport)
    context = ConnectorExecutionContext(
        principal=technician(),
        trace_id="trace-parameters",
        action_id="action-parameters",
        integration_id="ninjaone",
    )
    supplied = '"Peter Smith" Pa5sW0rd'
    result = await connector.invoke(
        "automation.script.run",
        {
            "device_id": 101,
            "script_id": 202,
            "run_as": "SYSTEM",
            "parameters": supplied,
        },
        context,
    )
    assert result["activity_tracking"]["parameters_supplied"] is True
    assert transport.calls[-1] == (
        "POST",
        "/v2/device/101/script/run",
        {
            "type": "SCRIPT",
            "id": 202,
            "runAs": "SYSTEM",
            "parameters": supplied,
        },
    )


@pytest.mark.asyncio
async def test_unknown_script_post_retains_activity_cursor_for_later_reconciliation():
    options = {
        "scripts": [{"type": "SCRIPT", "id": 202, "name": "Approved Library Script"}],
        "credentials": {"roles": ["SYSTEM"], "credentials": []},
    }
    transport = FailingSubmissionTransport(options)
    connector = NinjaOneConnector(transport)
    context = ConnectorExecutionContext(
        principal=technician(),
        trace_id="trace-unknown",
        action_id="action-unknown",
        integration_id="ninjaone",
    )
    with pytest.raises(NinjaOneSubmissionUnknown) as raised:
        await connector.invoke(
            "automation.script.run",
            {"device_id": 101, "script_id": 202, "run_as": "SYSTEM"},
            context,
        )
    assert raised.value.activity_tracking["activity_cursor"] == 50
    assert raised.value.activity_tracking["script_name"] == "Approved Library Script"


@pytest.mark.asyncio
async def test_adapter_rejects_action_items_and_unknown_run_as_without_post():
    options = {
        "scripts": [{"type": "ACTION", "id": 202, "name": "Built-in action"}],
        "credentials": {"roles": ["SYSTEM"], "credentials": []},
    }
    transport = RecordingTransport(options)
    connector = NinjaOneConnector(transport)
    context = ConnectorExecutionContext(
        principal=technician(),
        trace_id="trace-script",
        action_id="action-script",
        integration_id="ninjaone",
    )
    with pytest.raises(ValueError, match="available NinjaOne library script"):
        await connector.invoke(
            "automation.script.run",
            {"device_id": 101, "script_id": 202, "run_as": "SYSTEM"},
            context,
        )
    assert len(transport.calls) == 1
    options["scripts"] = [{"type": "SCRIPT", "id": 202, "name": "Script"}]
    transport.calls.clear()
    with pytest.raises(ValueError, match="run-as value is not available"):
        await connector.invoke(
            "automation.script.run",
            {"device_id": 101, "script_id": 202, "run_as": "ROOT"},
            context,
        )
    assert len(transport.calls) == 1


class FakeTokenProvider:
    def __init__(self):
        self.calls = 0

    async def get_access_token(self, *, integration_id, context):
        self.calls += 1
        return "delegated-access-token"


async def seed_ninjaone(sessions, auth_mode: str):
    async with sessions() as session, session.begin():
        session.add(AdminIntegrationRow(
            tenant_id="tenant-a",
            integration_id="ninjaone",
            display_name="NinjaOne",
            vendor="NinjaOne",
            product="RMM",
            base_url="https://eu.ninjarmm.com",
            auth_mode=auth_mode,
            credential_ref="env://NINJAONE_CLIENT_SECRET",
            config_json={
                "client_id": "ninja-client",
                "redirect_uri": "https://harness.example.test/api/v1/integrations/ninjaone/oauth/callback",
                "scopes": ["monitoring", "management"],
            },
            enabled=True,
            created_by="platform-owner",
            created_at_epoch=1,
            updated_at_epoch=1,
        ))


@pytest.mark.asyncio
async def test_transport_allows_only_delegated_device_script_post_and_reports_accepted():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    await seed_ninjaone(sessions, "delegated")
    token_provider = FakeTokenProvider()
    observed = {}

    async def handler(request: httpx.Request):
        observed["method"] = request.method
        observed["path"] = request.url.path
        observed["payload"] = json.loads(request.content.decode())
        observed["authorization"] = request.headers.get("Authorization")
        return httpx.Response(204)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    transport = NinjaOneHTTPTransport(sessions, token_provider, client=client)
    context = ConnectorExecutionContext(
        principal=technician(),
        trace_id="trace-transport",
        action_id="action-transport",
        integration_id="ninjaone",
    )
    result = await transport.request(
        "POST",
        "/v2/device/101/script/run",
        {"type": "SCRIPT", "id": 202, "runAs": "SYSTEM"},
        context,
    )
    assert result == {
        "accepted": True,
        "http_status": 204,
        "device_id": 101,
        "completion_confirmed": False,
    }
    assert observed == {
        "method": "POST",
        "path": "/v2/device/101/script/run",
        "payload": {"type": "SCRIPT", "id": 202, "runAs": "SYSTEM"},
        "authorization": "Bearer delegated-access-token",
    }
    await client.aclose()
    await engine.dispose()


@pytest.mark.asyncio
async def test_transport_denies_m2m_script_run_and_arbitrary_post_path():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    await seed_ninjaone(sessions, "application")
    token_provider = FakeTokenProvider()
    client = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request: httpx.Response(204)
    ))
    transport = NinjaOneHTTPTransport(sessions, token_provider, client=client)
    context = ConnectorExecutionContext(
        principal=technician(),
        trace_id="trace-transport",
        action_id="action-transport",
        integration_id="ninjaone",
    )
    with pytest.raises(NinjaOneHTTPError, match="delegated OAuth"):
        await transport.request(
            "POST",
            "/v2/device/101/script/run",
            {"type": "SCRIPT", "id": 202, "runAs": "SYSTEM"},
            context,
        )
    assert token_provider.calls == 0
    with pytest.raises(NinjaOneHTTPError, match="path is not permitted"):
        await transport.request(
            "POST", "/v2/organizations", {}, context
        )
    await client.aclose()
    await engine.dispose()
