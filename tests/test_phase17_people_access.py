import time
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from harness.approvals.service import ApprovalNotFound, ApprovalService, SQLAlchemyApprovalRepository
from harness.execution.coordinator import ExecutionCoordinator
from harness.execution.repository import SQLAlchemyExecutionRepository
from harness.execution.verification import VerificationRegistry, VerificationResult
from harness.integrations.base import ConnectorExecutionContext
from harness.integrations.ninjaone.adapter import (
    DEVICE_ACCESS_TOOL_ID,
    NinjaOneConnector,
)
from harness.integrations.ninjaone.people_access import (
    AccessAlreadyGranted,
    CrossOrganizationAcknowledgementRequired,
    EndUserRequired,
    NinjaOneDeviceAccessVerifier,
    NinjaOnePeopleAccessService,
    PeopleInventoryIncomplete,
    PeopleOperationUnavailable,
    _extract_collection,
    _validate_access_patch_definition,
)
from harness.persistence.models import Base
from harness.security.models import (
    AuthorizationDecision,
    AuthorizationPolicy,
    PrincipalContext,
)
from harness.tools.contracts import ToolContract


def technician() -> PrincipalContext:
    return PrincipalContext(
        principal_id="tech-1",
        tenant_id="tenant-a",
        principal_type="technician",
        roles=("helpdesk",),
        session_id="browser-session-1",
        delegated_identity_id="ninjaone-user-1",
        authenticated=True,
    )


def approver() -> PrincipalContext:
    return PrincipalContext(
        principal_id="admin-1",
        tenant_id="tenant-a",
        principal_type="administrator",
        roles=("it-admin",),
        identity_provider_roles=("it-admin",),
        authenticated=True,
    )


def access_contract() -> ToolContract:
    return ToolContract(
        tool_id=DEVICE_ACCESS_TOOL_ID,
        version="1.0.0",
        description="Grant approved end-user device access.",
        integration_id="ninjaone",
        operation_id="end_user.device_access.add",
        risk="high",
        permission="access:grant",
        input_schema={
            "type": "object",
            "required": [
                "end_user_id", "end_user_email", "add_device_ids",
                "acknowledge_cross_organization",
            ],
            "properties": {
                "end_user_id": {"type": "integer", "minimum": 1},
                "end_user_email": {"type": "string", "format": "email"},
                "add_device_ids": {
                    "type": "array", "minItems": 1, "maxItems": 100,
                    "uniqueItems": True, "items": {"type": "integer", "minimum": 1},
                },
                "acknowledge_cross_organization": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        output_schema={
            "type": "object",
            "required": ["accepted", "http_status", "end_user_id", "added_device_ids"],
            "properties": {
                "accepted": {"type": "boolean", "const": True},
                "http_status": {"type": "integer"},
                "end_user_id": {"type": "integer"},
                "added_device_ids": {"type": "array", "items": {"type": "integer"}},
            },
            "additionalProperties": True,
        },
        resource_scope_required=True,
        resource_ref_field="end_user_id",
        idempotency="never_retry",
        verification_tool_id="ninjaone.end_user.device_access.readback",
        timeout_seconds=60,
        enabled=True,
    )


def allowed_policy() -> AuthorizationPolicy:
    return AuthorizationPolicy(
        version="policy-17",
        role_permissions={"helpdesk": ("user:read", "device:read", "access:grant")},
        resource_scopes_by_role={"helpdesk": ("10", "5", "6")},
        approval_required_permissions=("access:grant",),
        approval_required_risks=("high", "destructive"),
    )


class FakePeopleService(NinjaOnePeopleAccessService):
    def __init__(self, *, inventories=None, users=None, devices=None, complete=True):
        self._gateway = None
        self._sessions = None
        self.inventories = inventories or {}
        self.users = users or {}
        self.devices = devices or {}
        self.complete = complete
        self.read_calls = []

    async def _read_collection(self, *, principal, path, query_values=None):
        self.read_calls.append((path, dict(query_values or {})))
        value = self.inventories.get(path, [])
        if isinstance(value, tuple):
            rows, complete, note = value
            return list(rows), complete, note
        return list(value), self.complete, None if self.complete else "fixture is incomplete"

    async def _operation(self, tenant_id, method, path):
        assert tenant_id == "tenant-a"
        assert method == "PATCH"
        assert path == "/v2/user/end-user/{id}/device-access"
        return SimpleNamespace(
            method="PATCH",
            path=path,
            deprecated=False,
            parameters_json=[{"in": "path", "name": "id", "required": True}],
            request_body_schema_json={
                "type": "object",
                "required": ["addDeviceIds"],
                "properties": {
                    "addDeviceIds": {
                        "type": "array", "maxItems": 100,
                        "items": {"type": "integer", "minimum": 1},
                    },
                },
                "additionalProperties": False,
            },
        )

    async def _read_path(self, *, principal, path, path_values=None, query_values=None):
        self.read_calls.append((path, dict(path_values or {})))
        if path == "/v2/user/end-user/{id}":
            identifier = int(path_values["id"])
            result = self.users.get(identifier)
            if result is None:
                return {"id": identifier}
            return dict(result)
        if path == "/v2/device/{id}":
            identifier = int(path_values["id"])
            result = self.devices.get(identifier)
            if result is None:
                return {"id": identifier}
            return dict(result)
        raise AssertionError(f"Unexpected fixture path: {path}")

    async def _reviewed_access_contract(self, *, principal, payload):
        assert payload["end_user_id"] > 0
        assert payload["end_user_email"]
        return (
            principal,
            allowed_policy(),
            access_contract(),
            AuthorizationDecision(
                effect="REQUIRE_APPROVAL",
                reason_code="APPROVAL_REQUIRED",
                reason="Exact-action approver required.",
                policy_version="policy-17",
                required_permission="access:grant",
                resource_ref=str(payload["end_user_id"]),
                approval_required=True,
            ),
        )


@pytest.fixture
async def sessions():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


def sample_person_rows():
    return {
        "/v2/user/end-users": [
            {
                "id": 10, "firstName": "Rene", "lastName": "Morris",
                "email": "rene.morris@example.com", "organizationId": 2,
            },
        ],
        "/v2/users": [
            {
                "id": 10, "firstName": "Rene", "lastName": "Morris",
                "email": "rene.morris@example.com", "userType": "END_USER",
                "organizationId": 2,
            },
            {
                "id": 10, "firstName": "Rene", "lastName": "Morris",
                "email": "rene.technician@example.com", "userType": "TECHNICIAN",
                "organizationId": 2,
            },
            {
                "id": 20, "firstName": "Rene", "lastName": "Other",
                "email": "rene.console@example.com", "userType": "CONSOLE_USER",
                "organizationId": 2,
            },
        ],
        "/v2/user/technicians": [
            {
                "id": 10, "firstName": "Rene", "lastName": "Morris",
                "email": "rene.technician@example.com",
            },
        ],
        "/v2/contacts": [
            {
                "id": 30, "firstName": "Rene", "lastName": "Contact",
                "email": "rene.contact@example.com",
            },
        ],
    }


def sample_end_user(accessible=(4,), assigned=(90,)):
    return {
        "id": 10,
        "firstName": "Rene",
        "lastName": "Morris",
        "email": "rene.morris@example.com",
        "organizationId": 2,
        "accessibleDeviceIds": list(accessible),
        "assignedDeviceIds": list(assigned),
    }


def sample_devices():
    return {
        4: {
            "id": 4, "systemName": "VM-ALREADY",
            "dnsName": "vm-already.corp.example", "organizationId": 2,
        },
        5: {
            "id": 5, "systemName": "VM-NEW",
            "dnsName": "vm-new.corp.example", "organizationId": 2,
        },
        6: {
            "id": 6, "systemName": "VM-CROSS",
            "dnsName": "vm-cross.corp.example", "organizationId": 3,
        },
    }


@pytest.mark.asyncio
async def test_people_search_keeps_record_categories_distinct_and_reports_ambiguity():
    service = FakePeopleService(inventories=sample_person_rows())
    result = await service.search_people(principal=technician(), query="Rene")
    assert result["complete"] is True
    assert result["ambiguous"] is True
    assert result["total_matches"] == 4
    assert {item["category"] for item in result["matches"]} == {
        "end_user", "technician", "console_user", "contact",
    }
    assert len([item for item in result["matches"] if item["id"] == 10]) == 2
    # Fuzzy spelling is intentionally not used for people records.
    no_match = await service.search_people(principal=technician(), query="Renee")
    assert no_match["total_matches"] == 0


@pytest.mark.asyncio
async def test_incomplete_people_inventory_returns_no_selectable_identity():
    inventories = sample_person_rows()
    inventories["/v2/contacts"] = (inventories["/v2/contacts"], False, "rate limit interrupted pagination")
    service = FakePeopleService(inventories=inventories)
    result = await service.search_people(principal=technician(), query="Rene")
    assert result["complete"] is False
    assert result["matches"] == []
    assert result["warnings"] == ["rate limit interrupted pagination"]


@pytest.mark.asyncio
async def test_end_user_email_binding_prevents_same_numeric_id_category_collision():
    service = FakePeopleService(
        users={10: sample_end_user()},
        devices=sample_devices(),
    )
    with pytest.raises(EndUserRequired):
        await service.get_end_user(
            principal=technician(),
            end_user_id=10,
            expected_email="rene.technician@example.com",
        )


@pytest.mark.asyncio
async def test_accessible_device_list_does_not_confuse_assigned_with_accessible():
    service = FakePeopleService(
        users={10: sample_end_user(accessible=(4,), assigned=(90, 91))},
        devices=sample_devices(),
    )
    result = await service.accessible_devices(principal=technician(), end_user_id=10)
    assert result["accessible_device_ids"] == [4]
    assert result["accessible_count"] == 1
    assert result["assigned_device_ids"] == [90, 91]
    assert result["assigned_count"] == 2
    assert result["devices"][0]["name"] == "VM-ALREADY"
    assert result["devices"][0]["dns_name"] == "vm-already.corp.example"
    assert result["complete"] is True


@pytest.mark.asyncio
async def test_access_prepare_creates_exact_pending_approval_without_submitting(sessions):
    approvals = ApprovalService(SQLAlchemyApprovalRepository(sessions))
    service = FakePeopleService(
        users={10: sample_end_user(accessible=(4,))},
        devices=sample_devices(),
    )
    result = await service.prepare_device_access_request(
        principal=technician(),
        end_user_id=10,
        end_user_email="rene.morris@example.com",
        device_ids=[4, 5],
        acknowledge_cross_organization=False,
        approvals=approvals,
    )
    envelope = await approvals._repository.get(result["approval_id"])
    assert result["submission_performed"] is False
    assert result["approval_required"] is True
    assert envelope.status == "pending"
    assert envelope.resource_ref == "10"
    assert envelope.tool_id == DEVICE_ACCESS_TOOL_ID
    assert envelope.operation_id == "end_user.device_access.add"
    assert "VM-NEW (ID 5, DNS vm-new.corp.example, org 2)" in envelope.action_summary
    assert "Already accessible and omitted: 4" in envelope.action_summary
    assert result["requested_device_ids"] == [4, 5]
    assert result["already_accessible_device_ids"] == [4]
    assert [item["id"] for item in result["devices_to_add"]] == [5]
    assert not any(path.endswith("/device-access") for path, _ in service.read_calls)


@pytest.mark.asyncio
async def test_cross_organization_request_requires_explicit_ack_before_approval(sessions):
    approvals = ApprovalService(SQLAlchemyApprovalRepository(sessions))
    service = FakePeopleService(
        users={10: sample_end_user()},
        devices=sample_devices(),
    )
    with pytest.raises(CrossOrganizationAcknowledgementRequired):
        await service.prepare_device_access_request(
            principal=technician(),
            end_user_id=10,
            end_user_email="rene.morris@example.com",
            device_ids=[6],
            acknowledge_cross_organization=False,
            approvals=approvals,
        )
    with pytest.raises(ApprovalNotFound):
        await approvals._repository.get("00000000-0000-0000-0000-000000000000")

    result = await service.prepare_device_access_request(
        principal=technician(),
        end_user_id=10,
        end_user_email="rene.morris@example.com",
        device_ids=[6],
        acknowledge_cross_organization=True,
        approvals=approvals,
    )
    envelope = await approvals._repository.get(result["approval_id"])
    assert envelope.status == "pending"
    assert "Cross-organization acknowledgement supplied" in envelope.action_summary


@pytest.mark.asyncio
async def test_already_accessible_targets_do_not_create_approval(sessions):
    approvals = ApprovalService(SQLAlchemyApprovalRepository(sessions))
    service = FakePeopleService(
        users={10: sample_end_user(accessible=(4,))},
        devices=sample_devices(),
    )
    with pytest.raises(AccessAlreadyGranted) as exc:
        await service.prepare_device_access_request(
            principal=technician(),
            end_user_id=10,
            end_user_email="rene.morris@example.com",
            device_ids=[4],
            acknowledge_cross_organization=False,
            approvals=approvals,
        )
    assert exc.value.device_ids == [4]


@pytest.mark.asyncio
async def test_readback_verifies_accessible_device_ids_not_assigned_device_ids():
    service = FakePeopleService(
        users={10: sample_end_user(accessible=(4, 5), assigned=(5, 90))},
        devices=sample_devices(),
    )
    payload = {
        "end_user_id": 10,
        "end_user_email": "rene.morris@example.com",
        "add_device_ids": [5],
        "acknowledge_cross_organization": False,
    }
    evidence = await service.verify_device_access(principal=technician(), payload=payload)
    assert evidence["verified"] is True
    assert evidence["evidence"]["accessible_device_ids"] == [4, 5]

    assigned_only = FakePeopleService(
        users={10: sample_end_user(accessible=(4,), assigned=(5,))},
        devices=sample_devices(),
    )
    evidence = await assigned_only.verify_device_access(
        principal=technician(), payload=payload,
    )
    assert evidence["verified"] is False
    assert evidence["evidence"]["missing_device_ids"] == [5]


@pytest.mark.asyncio
async def test_end_user_device_access_connector_uses_only_fixed_patch_path_and_body():
    class FakeTransport:
        def __init__(self):
            self.calls = []

        async def request(self, method, path, payload, context):
            self.calls.append((method, path, payload, context))
            return {
                "accepted": True, "http_status": 204, "end_user_id": 10,
                "added_device_ids": payload["addDeviceIds"],
                "completion_confirmed": False,
            }

    transport = FakeTransport()
    connector = NinjaOneConnector(transport)
    context = ConnectorExecutionContext(
        principal=technician(), trace_id="trace-1",
        action_id="action-1", integration_id="ninjaone",
    )
    result = await connector.invoke(
        "end_user.device_access.add",
        {
            "end_user_id": 10,
            "end_user_email": "rene.morris@example.com",
            "add_device_ids": [5],
            "acknowledge_cross_organization": False,
        },
        context,
    )
    assert result["accepted"] is True
    method, path, payload, _ = transport.calls[0]
    assert method == "PATCH"
    assert path == "/v2/user/end-user/10/device-access"
    assert payload == {"addDeviceIds": [5]}
    assert "end_user_email" not in payload


@pytest.mark.asyncio
async def test_execution_coordinator_uses_current_runtime_policy_and_principal_aware_readback(sessions):
    class RuntimeGateway:
        runtime_bound = True

        async def evaluate_runtime(self, *, principal, tool_id, payload):
            return (
                principal,
                allowed_policy(),
                access_contract(),
                AuthorizationDecision(
                    effect="REQUIRE_APPROVAL",
                    reason_code="APPROVAL_REQUIRED",
                    reason="Approval required.",
                    policy_version="policy-17",
                    required_permission="access:grant",
                    resource_ref=str(payload["end_user_id"]),
                    approval_required=True,
                ),
            )

        async def invoke(self, *, principal, policy, tool_id, payload, trace_id, action_id, approval_verified=False):
            assert approval_verified is True
            assert policy.version == "policy-17"
            return {
                "tool_id": tool_id,
                "result": {
                    "accepted": True, "http_status": 204,
                    "end_user_id": payload["end_user_id"],
                    "added_device_ids": payload["add_device_ids"],
                    "completion_confirmed": False,
                },
            }

    class PrincipalAwareVerifier:
        async def verify(self, *, payload, operation_result, principal):
            assert principal.principal_id == "tech-1"
            assert principal.session_id == "browser-session-1"
            return VerificationResult(
                verified=True,
                summary="Independent accessibleDeviceIds readback matched.",
                evidence={"end_user_id": payload["end_user_id"], "device_ids": payload["add_device_ids"]},
            )

    approvals = ApprovalService(SQLAlchemyApprovalRepository(sessions))
    executions = SQLAlchemyExecutionRepository(sessions)
    registry = VerificationRegistry()
    registry.register(DEVICE_ACCESS_TOOL_ID, PrincipalAwareVerifier())
    coordinator = ExecutionCoordinator(
        gateway=RuntimeGateway(), approvals=approvals,
        executions=executions, verifiers=registry,
    )
    owner = technician()
    payload = {
        "end_user_id": 10,
        "end_user_email": "rene.morris@example.com",
        "add_device_ids": [5],
        "acknowledge_cross_organization": False,
    }
    now = int(time.time())
    pending = await approvals.create(
        requester=owner,
        contract=access_contract(),
        payload=payload,
        action_id="access-action-1",
        policy_version="policy-17",
        action_summary="Add one device to end-user access.",
        required_approver_roles=("it-admin",),
        now_epoch=now,
    )
    await approvals.decide(
        approval_id=pending.approval_id,
        approver=approver(),
        decision="approved",
        now_epoch=now + 1,
    )
    result = await coordinator.execute(
        principal=owner,
        policy=None,
        tool_id=DEVICE_ACCESS_TOOL_ID,
        payload=payload,
        trace_id="trace-2",
        action_id="access-action-1",
        idempotency_key="access-idempotency-1",
        approval_id=pending.approval_id,
    )
    assert result["verification"]["verified"] is True
    assert result["verification"]["evidence"]["device_ids"] == [5]



def test_access_patch_catalogue_contract_must_match_exact_documented_shape():
    operation = SimpleNamespace(
        method="PATCH",
        path="/v2/user/end-user/{id}/device-access",
        deprecated=False,
        parameters_json=[{
            "in": "path", "name": "id", "required": True,
        }],
        request_body_schema_json={
            "type": "object",
            "required": ["addDeviceIds"],
            "properties": {
                "addDeviceIds": {
                    "type": "array",
                    "items": {"type": "integer", "minimum": 1},
                    "maxItems": 100,
                },
            },
            "additionalProperties": False,
        },
    )
    assert _validate_access_patch_definition(operation) == 100

    smaller_limit = SimpleNamespace(
        method="PATCH",
        path="/v2/user/end-user/{id}/device-access",
        deprecated=False,
        parameters_json=[{"in": "path", "name": "id", "required": True}],
        request_body_schema_json={
            "type": "object",
            "required": ["addDeviceIds"],
            "properties": {
                "addDeviceIds": {
                    "type": "array", "maxItems": 25,
                    "items": {"type": "integer"},
                },
            },
        },
    )
    assert _validate_access_patch_definition(smaller_limit) == 25

    bad = SimpleNamespace(
        method="PATCH",
        path="/v2/user/end-user/{id}/device-access",
        deprecated=False,
        parameters_json=[{"in": "path", "name": "id", "required": True}],
        request_body_schema_json={
            "type": "object",
            "required": ["addDeviceIds"],
            "properties": {
                "addDeviceIds": {
                    "type": "array",
                    "items": {"type": "string"},
                },
            },
        },
    )
    with pytest.raises(PeopleOperationUnavailable, match="addDeviceIds integer array"):
        _validate_access_patch_definition(bad)


@pytest.mark.asyncio
async def test_device_access_verifier_uses_authenticated_principal_for_independent_readback():
    service = FakePeopleService(
        users={10: sample_end_user(accessible=(4, 5), assigned=(90,))},
        devices=sample_devices(),
    )
    verifier = NinjaOneDeviceAccessVerifier(service)
    result = await verifier.verify(
        payload={
            "end_user_id": 10,
            "end_user_email": "rene.morris@example.com",
            "add_device_ids": [5],
            "acknowledge_cross_organization": False,
        },
        operation_result={"accepted": True, "completion_confirmed": False},
        principal=technician(),
    )
    assert result.verified is True
    assert result.evidence["accessible_device_ids"] == [4, 5]



def test_people_collection_requires_supported_response_shape():
    with pytest.raises(PeopleInventoryIncomplete):
        _extract_collection({"unexpected": [{"id": 1}]})
