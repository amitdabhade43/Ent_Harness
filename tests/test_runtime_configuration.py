import pytest

from harness.integrations.base import ConnectorRegistry
from harness.persistence.database import create_schema, create_session_factory, dispose_session_factory
from harness.persistence.models import (
    AdminIntegrationRow,
    AdminResourceScopeRow,
    AdminRolePermissionRow,
    AdminRoleRow,
    AdminToolRow,
    AdminUserRoleRow,
    AdminUserRow,
)
from harness.runtime.configuration import DatabaseRuntimeConfigurationLoader, RuntimeConfigurationError
from harness.security.authorization import AuthorizationGateway
from harness.security.models import AuthorizationPolicy, PrincipalContext
from harness.tools.gateway import ToolAccessDenied, ToolGateway
from harness.tools.registry import ToolRegistry


class FakeConnector:
    connector_id = "test-integration"

    def __init__(self):
        self.calls = 0

    async def health_check(self):
        return {"ok": True}

    async def invoke(self, operation_id, payload, context):
        self.calls += 1
        return {"asset_id": payload["asset_id"], "state": "online"}


def principal(tenant_id="tenant-a"):
    return PrincipalContext(
        principal_id="tech-1",
        tenant_id=tenant_id,
        principal_type="technician",
        roles=("helpdesk",),
        authenticated=True,
    )


async def seed_runtime_database(factory):
    async with factory() as session, session.begin():
        session.add_all([
            AdminUserRow(
                tenant_id="tenant-a", principal_id="tech-1",
                display_name="Technician", email="tech@example.test", status="active",
                created_by="owner", created_at_epoch=1, updated_at_epoch=1,
            ),
            AdminRoleRow(
                tenant_id="tenant-a", role_id="helpdesk", display_name="Helpdesk",
                description="", enabled=True, is_system=True, created_by="owner",
                created_at_epoch=1, updated_at_epoch=1,
            ),
            AdminUserRoleRow(
                tenant_id="tenant-a", principal_id="tech-1", role_id="helpdesk",
                assigned_by="owner", assigned_at_epoch=1,
            ),
            AdminRolePermissionRow(
                tenant_id="tenant-a", role_id="helpdesk", permission_id="device:read",
                granted_by="owner", granted_at_epoch=1,
            ),
            AdminResourceScopeRow(
                scope_id="scope-1", tenant_id="tenant-a", subject_type="role",
                subject_id="helpdesk", resource_ref="asset-1", created_by="owner",
                created_at_epoch=1,
            ),
            AdminIntegrationRow(
                tenant_id="tenant-a", integration_id="test-integration",
                display_name="Test Connector", vendor="test", product="asset",
                base_url="https://api.example.test", auth_mode="none",
                credential_ref=None, config_json={}, enabled=True, created_by="owner",
                created_at_epoch=1, updated_at_epoch=1,
            ),
            AdminToolRow(
                tenant_id="tenant-a", tool_id="test.asset.read", version="1",
                description="Read asset", integration_id="test-integration",
                operation_id="asset.read", risk="read", permission="device:read",
                input_schema={
                    "type": "object", "required": ["asset_id"],
                    "properties": {"asset_id": {"type": "string"}},
                    "additionalProperties": False,
                },
                output_schema={"type": "object"},
                resource_scope_required=True, resource_ref_field="asset_id",
                idempotency="safe", verification_tool_id=None, timeout_seconds=10,
                enabled=True, created_by="owner", created_at_epoch=1, updated_at_epoch=1,
            ),
        ])


@pytest.mark.asyncio
async def test_gateway_reloads_database_policy_on_every_tool_call():
    factory = create_session_factory("sqlite+aiosqlite:///:memory:")
    await create_schema(factory)
    await seed_runtime_database(factory)
    loader = DatabaseRuntimeConfigurationLoader(factory)
    connectors = ConnectorRegistry()
    connector = FakeConnector()
    connectors.register(connector)
    gateway = ToolGateway(
        ToolRegistry(), connectors, AuthorizationGateway(), runtime_configuration=loader
    )
    stale_broad_policy = AuthorizationPolicy(
        version="caller-stale-policy",
        role_permissions={"helpdesk": ("device:read",)},
        resource_scopes_by_role={"helpdesk": ("asset-1",)},
    )

    first = await gateway.invoke(
        principal=principal(),
        policy=stale_broad_policy,
        tool_id="test.asset.read",
        payload={"asset_id": "asset-1"},
        trace_id="trace-1",
        action_id="action-1",
    )
    assert first["result"]["state"] == "online"
    assert connector.calls == 1

    async with factory() as session, session.begin():
        grant = await session.get(AdminRolePermissionRow, {
            "tenant_id": "tenant-a",
            "role_id": "helpdesk",
            "permission_id": "device:read",
        })
        await session.delete(grant)

    # The same caller-supplied stale policy cannot restore a revoked database grant.
    with pytest.raises(ToolAccessDenied):
        await gateway.invoke(
            principal=principal(),
            policy=stale_broad_policy,
            tool_id="test.asset.read",
            payload={"asset_id": "asset-1"},
            trace_id="trace-2",
            action_id="action-2",
        )
    assert connector.calls == 1
    await dispose_session_factory(factory)


@pytest.mark.asyncio
async def test_disabled_tool_or_integration_is_denied_before_connector_call():
    factory = create_session_factory("sqlite+aiosqlite:///:memory:")
    await create_schema(factory)
    await seed_runtime_database(factory)
    loader = DatabaseRuntimeConfigurationLoader(factory)
    connectors = ConnectorRegistry()
    connector = FakeConnector()
    connectors.register(connector)
    gateway = ToolGateway(
        ToolRegistry(), connectors, AuthorizationGateway(), runtime_configuration=loader
    )

    async with factory() as session, session.begin():
        integration = await session.get(AdminIntegrationRow, {
            "tenant_id": "tenant-a",
            "integration_id": "test-integration",
        })
        integration.enabled = False

    with pytest.raises(ToolAccessDenied):
        await gateway.invoke(
            principal=principal(),
            tool_id="test.asset.read",
            payload={"asset_id": "asset-1"},
            trace_id="trace-1",
            action_id="action-1",
        )
    assert connector.calls == 0
    await dispose_session_factory(factory)


@pytest.mark.asyncio
async def test_missing_or_inactive_tenant_user_mapping_fails_closed():
    factory = create_session_factory("sqlite+aiosqlite:///:memory:")
    await create_schema(factory)
    await seed_runtime_database(factory)
    loader = DatabaseRuntimeConfigurationLoader(factory)

    with pytest.raises(RuntimeConfigurationError):
        await loader.resolve_authorization_policy(principal("tenant-b"))

    async with factory() as session, session.begin():
        user = await session.get(AdminUserRow, {
            "tenant_id": "tenant-a",
            "principal_id": "tech-1",
        })
        user.status = "disabled"

    with pytest.raises(RuntimeConfigurationError):
        await loader.resolve_authorization_policy(principal())
    await dispose_session_factory(factory)
