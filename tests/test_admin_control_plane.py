import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from harness.main import Settings, create_app
from harness.persistence.database import create_schema
from harness.security.models import PrincipalContext
from harness.security.oidc import AuthenticationError


class FakeAuthenticator:
    def __init__(self, principals):
        self.principals = principals

    async def authenticate(self, token):
        principal = self.principals.get(token)
        if principal is None:
            raise AuthenticationError("Bearer token validation failed.")
        return principal


def owner(tenant_id="tenant-a"):
    return PrincipalContext(
        principal_id="owner-1",
        tenant_id=tenant_id,
        principal_type="administrator",
        roles=("platform-owner",),
        session_id="owner-session",
        authenticated=True,
    )


def technician(tenant_id="tenant-a", principal_id="tech-1"):
    return PrincipalContext(
        principal_id=principal_id,
        tenant_id=tenant_id,
        principal_type="technician",
        roles=(),
        authenticated=True,
    )


@pytest.fixture
async def app_client():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    await create_schema(sessions)
    authenticator = FakeAuthenticator({
        "owner-a": owner("tenant-a"),
        "owner-b": owner("tenant-b"),
        "tech-a": technician(),
    })
    app = create_app(
        Settings(app_env="test"),
        oidc_authenticator=authenticator,
        session_factory=sessions,
    )
    with TestClient(app) as client:
        yield client, sessions
    await engine.dispose()


def headers(token="owner-a"):
    return {"Authorization": f"Bearer {token}"}


def test_platform_owner_sees_seeded_roles_and_specialists(app_client):
    client, _ = app_client

    roles = client.get("/api/v1/admin/roles", headers=headers())
    specialists = client.get("/api/v1/admin/specialists", headers=headers())
    permissions = client.get("/api/v1/admin/permissions", headers=headers())

    assert roles.status_code == 200
    assert {row["role_id"] for row in roles.json()} >= {
        "helpdesk", "it-admin", "security-admin", "compliance-admin"
    }
    assert specialists.status_code == 200
    assert {row["specialist_id"] for row in specialists.json()} == {
        "planner", "inventory", "people", "access",
        "policy", "automation", "ticketing", "knowledge",
    }
    assert all(row["enabled"] is False for row in specialists.json())
    assert any(item["permission_id"] == "device:read" for item in permissions.json())


def test_non_owner_and_missing_database_are_rejected(app_client):
    client, _ = app_client
    response = client.get("/api/v1/admin/users", headers=headers("tech-a"))
    assert response.status_code == 403

    no_database_app = create_app(
        Settings(app_env="test", database_url=""),
        oidc_authenticator=FakeAuthenticator({"owner-a": owner()}),
    )
    with TestClient(no_database_app) as no_db_client:
        unavailable = no_db_client.get("/api/v1/admin/users", headers=headers())
    assert unavailable.status_code == 503


def test_user_roles_permissions_scopes_and_effective_access(app_client):
    client, _ = app_client

    created = client.post(
        "/api/v1/admin/users",
        headers=headers(),
        json={
            "principal_id": "entra-subject-101",
            "display_name": "Helpdesk Technician",
            "email": "tech101@example.test",
            "status": "active",
        },
    )
    assert created.status_code == 201
    assert created.json()["status"] == "active"

    assigned = client.put(
        "/api/v1/admin/users/entra-subject-101/roles",
        headers=headers(),
        json={"role_ids": ["helpdesk"]},
    )
    assert assigned.status_code == 200

    grants = client.put(
        "/api/v1/admin/roles/helpdesk/permissions",
        headers=headers(),
        json={"permission_ids": ["device:read", "user:read"]},
    )
    assert grants.status_code == 200

    scopes = client.put(
        "/api/v1/admin/roles/helpdesk/resource-scopes",
        headers=headers(),
        json={"resource_refs": ["device-100", "device-101"]},
    )
    assert scopes.status_code == 200

    direct = client.put(
        "/api/v1/admin/users/entra-subject-101/permissions",
        headers=headers(),
        json={"grants": [{"permission_id": "device:write", "effect": "deny"}]},
    )
    assert direct.status_code == 200

    effective = client.get(
        "/api/v1/admin/access/effective/entra-subject-101",
        headers=headers(),
    )
    assert effective.status_code == 200
    body = effective.json()
    assert body["roles"] == ["helpdesk"]
    assert body["permissions"] == ["device:read", "user:read"]
    assert body["denied_permissions"] == ["device:write"]
    assert body["scoped_resources"] == ["device-100", "device-101"]


def test_reserved_platform_owner_and_unknown_permissions_are_rejected(app_client):
    client, _ = app_client
    client.post(
        "/api/v1/admin/users",
        headers=headers(),
        json={
            "principal_id": "user-102",
            "display_name": "User 102",
            "email": "user102@example.test",
            "status": "active",
        },
    )
    reserved = client.put(
        "/api/v1/admin/users/user-102/roles",
        headers=headers(),
        json={"role_ids": ["platform-owner"]},
    )
    assert reserved.status_code == 422

    unknown = client.put(
        "/api/v1/admin/roles/helpdesk/permissions",
        headers=headers(),
        json={"permission_ids": ["wildcard:*"]},
    )
    assert unknown.status_code == 422


def test_tenant_isolation_and_local_user_deactivation(app_client):
    client, _ = app_client
    client.post(
        "/api/v1/admin/users",
        headers=headers(),
        json={
            "principal_id": "same-subject",
            "display_name": "Tenant A User",
            "email": "same-a@example.test",
            "status": "active",
        },
    )
    client.post(
        "/api/v1/admin/users",
        headers=headers("owner-b"),
        json={
            "principal_id": "same-subject",
            "display_name": "Tenant B User",
            "email": "same-b@example.test",
            "status": "active",
        },
    )
    tenant_a = client.get("/api/v1/admin/users", headers=headers()).json()
    tenant_b = client.get("/api/v1/admin/users", headers=headers("owner-b")).json()
    assert [row["email"] for row in tenant_a] == ["same-a@example.test"]
    assert [row["email"] for row in tenant_b] == ["same-b@example.test"]

    disabled = client.patch(
        "/api/v1/admin/users/same-subject",
        headers=headers(),
        json={"status": "disabled"},
    )
    assert disabled.status_code == 200

    # Even a correctly signed OIDC token is rejected after the local tenant mapping is disabled.
    disabled_identity = FakeAuthenticator({
        "disabled-user": technician(principal_id="same-subject")
    })
    disabled_app = create_app(
        Settings(app_env="test"),
        oidc_authenticator=disabled_identity,
        session_factory=app_client[1],
    )
    with TestClient(disabled_app) as disabled_client:
        response = disabled_client.get(
            "/api/v1/admin/whoami",
            headers=headers("disabled-user"),
        )
    assert response.status_code == 403


def test_integration_tool_specialist_model_and_settings_admin(app_client):
    client, _ = app_client

    integration = client.post(
        "/api/v1/admin/integrations",
        headers=headers(),
        json={
            "integration_id": "ninjaone",
            "display_name": "NinjaOne EU",
            "vendor": "NinjaOne",
            "product": "RMM",
            "base_url": "https://eu.ninjarmm.com",
            "auth_mode": "application",
            "credential_ref": "vault://enterprise/ninjaone/m2m",
            "config_json": {"region": "eu", "client_id": "ninjaone-test-client", "scopes": ["monitoring"]},
            "enabled": True,
        },
    )
    assert integration.status_code == 201
    assert integration.json()["credential_ref_configured"] is True
    assert "vault://enterprise" not in integration.text

    secret_rejected = client.post(
        "/api/v1/admin/integrations",
        headers=headers(),
        json={
            "integration_id": "unsafe",
            "display_name": "Unsafe",
            "vendor": "Example",
            "product": "API",
            "base_url": "https://api.example.test",
            "auth_mode": "application",
            "credential_ref": "vault://example/credential",
            "config_json": {"api_key": "do-not-store"},
            "enabled": False,
        },
    )
    assert secret_rejected.status_code == 422

    tool = client.post(
        "/api/v1/admin/tools",
        headers=headers(),
        json={
            "tool_id": "ninjaone.device.read",
            "version": "1",
            "description": "Read a device",
            "integration_id": "ninjaone",
            "operation_id": "device.read",
            "risk": "read",
            "permission": "device:read",
            "input_schema": {
                "type": "object",
                "required": ["device_id"],
                "properties": {"device_id": {"type": "string"}},
                "additionalProperties": False,
            },
            "output_schema": {
                "type": "object",
                "required": ["device_id"],
                "properties": {"device_id": {"type": "string"}},
            },
            "resource_scope_required": True,
            "resource_ref_field": "device_id",
            "idempotency": "safe",
            "timeout_seconds": 30,
            "enabled": True,
        },
    )
    assert tool.status_code == 201

    specialist = client.put(
        "/api/v1/admin/specialists/inventory",
        headers=headers(),
        json={
            "specialist_id": "inventory",
            "display_name": "Inventory",
            "responsibility": "Read device and asset inventory.",
            "execution_mode": "deterministic",
            "allowed_tool_ids": ["ninjaone.device.read"],
            "can_delegate": False,
            "max_delegation_depth": 0,
            "max_tool_calls": 30,
            "max_model_calls": 0,
            "enabled": True,
        },
    )
    assert specialist.status_code == 200
    assert specialist.json()["enabled"] is True

    model = client.put(
        "/api/v1/admin/model-providers/local-ollama",
        headers=headers(),
        json={
            "provider_id": "local-ollama",
            "display_name": "Local Ollama",
            "provider_type": "ollama",
            "base_url": "http://localhost:11434",
            "model_name": "qwen-local",
            "settings_json": {"temperature": 0.1},
            "enabled": True,
        },
    )
    assert model.status_code == 200
    assert model.json()["credential_ref_configured"] is False

    setting = client.put(
        "/api/v1/admin/settings/workflow.max_tool_calls",
        headers=headers(),
        json={"value": 45},
    )
    assert setting.status_code == 200
    assert setting.json()["value"] == 45

    forbidden_setting = client.put(
        "/api/v1/admin/settings/provider.api_key",
        headers=headers(),
        json={"value": "secret"},
    )
    assert forbidden_setting.status_code == 422


def test_policy_activation_and_audit_are_transactional(app_client):
    client, _ = app_client
    client.post(
        "/api/v1/admin/users",
        headers=headers(),
        json={
            "principal_id": "policy-user",
            "display_name": "Policy User",
            "email": "policy-user@example.test",
            "status": "active",
        },
    )
    client.put(
        "/api/v1/admin/users/policy-user/roles",
        headers=headers(),
        json={"role_ids": ["helpdesk"]},
    )
    client.put(
        "/api/v1/admin/roles/helpdesk/permissions",
        headers=headers(),
        json={"permission_ids": ["device:read", "device:write"]},
    )

    policy = client.post(
        "/api/v1/admin/policies",
        headers=headers(),
        json={
            "policy_id": "baseline-security",
            "display_name": "Baseline Security",
            "description": "Require approval for device writes.",
            "definition": {
                "denied_permissions_by_role": {"helpdesk": ["device:write"]},
                "approval_required_permissions": ["device:write"],
                "approval_required_risks": ["high", "destructive"],
            },
        },
    )
    assert policy.status_code == 201
    assert policy.json()["status"] == "draft"

    activated = client.post(
        "/api/v1/admin/policies/baseline-security/activate",
        headers=headers(),
    )
    assert activated.status_code == 200
    assert activated.json()["status"] == "active"

    effective = client.get(
        "/api/v1/admin/access/effective/policy-user",
        headers=headers(),
    )
    assert effective.status_code == 200
    assert effective.json()["policy_version"] == "baseline-security:1"
    assert "device:write" in effective.json()["denied_permissions"]

    audit = client.get("/api/v1/admin/audit/events", headers=headers())
    verified = client.get("/api/v1/admin/audit/verify", headers=headers())
    assert audit.status_code == 200
    assert len(audit.json()) >= 5
    assert verified.status_code == 200
    assert verified.json()["valid"] is True


def test_script_run_tool_requires_delegated_integration(app_client):
    client, _ = app_client
    integration = client.post(
        "/api/v1/admin/integrations",
        headers=headers(),
        json={
            "integration_id": "ninjaone",
            "display_name": "NinjaOne M2M",
            "vendor": "NinjaOne",
            "product": "RMM",
            "base_url": "https://eu.ninjarmm.com",
            "auth_mode": "application",
            "credential_ref": "vault://enterprise/ninjaone/client-secret",
            "config_json": {"client_id": "client-id", "scopes": ["monitoring"]},
            "enabled": True,
        },
    )
    assert integration.status_code == 201
    tools = client.get("/api/v1/admin/tools", headers=headers()).json()
    run_tool = next(item for item in tools if item["tool_id"] == "ninjaone.automation.script.run")
    assert run_tool["enabled"] is False
    assert run_tool["risk"] == "high"

    m2m_enable = client.patch(
        "/api/v1/admin/tools/ninjaone.automation.script.run",
        headers=headers(),
        json={"enabled": True},
    )
    assert m2m_enable.status_code == 422

    delegated = client.patch(
        "/api/v1/admin/integrations/ninjaone",
        headers=headers(),
        json={
            "auth_mode": "delegated",
            "config_json": {
                "client_id": "client-id",
                "scopes": ["monitoring", "management"],
                "redirect_uri": "https://harness.example.test/api/v1/integrations/ninjaone/oauth/callback",
            },
        },
    )
    assert delegated.status_code == 200
    enabled = client.patch(
        "/api/v1/admin/tools/ninjaone.automation.script.run",
        headers=headers(),
        json={"enabled": True},
    )
    assert enabled.status_code == 200
    assert enabled.json()["enabled"] is True


def test_tool_activation_requires_integration_and_verification_metadata(app_client):
    client, _ = app_client
    response = client.post(
        "/api/v1/admin/tools",
        headers=headers(),
        json={
            "tool_id": "test.device.change",
            "version": "1",
            "description": "Change a device",
            "integration_id": "missing",
            "operation_id": "device.change",
            "risk": "high",
            "permission": "device:write",
            "input_schema": {"type": "object"},
            "output_schema": {"type": "object"},
            "enabled": True,
        },
    )
    assert response.status_code == 422
