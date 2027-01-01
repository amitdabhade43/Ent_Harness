from __future__ import annotations

import base64
import hashlib
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from harness.admin.service import AdminControlPlane
from harness.integrations.base import ConnectorExecutionContext
from harness.integrations.ninjaone.adapter import (
    NINJAONE_DEFAULT_TOOL_CATALOG,
    NinjaOneConnector,
)
from harness.integrations.ninjaone.oauth import (
    NinjaOneAccessTokenProvider,
    NinjaOneOAuthError,
    NinjaOneOAuthService,
    NinjaOneTokenVault,
)
from harness.integrations.ninjaone.transport import NinjaOneHTTPError, NinjaOneHTTPTransport
from harness.persistence.database import create_schema, create_session_factory, dispose_session_factory
from harness.persistence.models import (
    AdminIntegrationRow,
    AdminToolRow,
    AdminUserRow,
    NinjaOneOAuthCredentialRow,
    NinjaOneOAuthStateRow,
)
from harness.runtime.configuration import DatabaseRuntimeConfigurationLoader
from harness.security.models import PrincipalContext


class FakeCredentialResolver:
    async def resolve(self, credential_ref, *, tenant_id):
        assert credential_ref == "env://NINJAONE_CLIENT_SECRET"
        assert tenant_id == "tenant-a"
        return "test-ninjaone-client-secret"


def make_principal(session_id="browser-session-1"):
    return PrincipalContext(
        principal_id="technician-1",
        tenant_id="tenant-a",
        principal_type="technician",
        roles=("helpdesk",),
        session_id=session_id,
        authenticated=True,
    )


async def seed_integration(factory, *, auth_mode="delegated", base_url="https://eu.ninjarmm.com"):
    async with factory() as session, session.begin():
        session.add(AdminUserRow(
            tenant_id="tenant-a",
            principal_id="technician-1",
            display_name="Technician",
            email="technician@example.test",
            status="active",
            created_by="platform-owner",
            created_at_epoch=1,
            updated_at_epoch=1,
        ))
        session.add(AdminIntegrationRow(
            tenant_id="tenant-a",
            integration_id="ninjaone",
            display_name="NinjaOne",
            vendor="NinjaOne",
            product="RMM",
            base_url=base_url,
            auth_mode=auth_mode,
            credential_ref="env://NINJAONE_CLIENT_SECRET",
            config_json={
                "client_id": "ninjaone-client-id",
                "redirect_uri": "http://localhost:8080/api/v1/integrations/ninjaone/oauth/callback",
                "scopes": ["monitoring", "management"],
            },
            enabled=True,
            created_by="platform-owner",
            created_at_epoch=1,
            updated_at_epoch=1,
        ))


def make_context(*, session_id="browser-session-1", integration_id="ninjaone"):
    return ConnectorExecutionContext(
        principal=make_principal(session_id),
        trace_id="trace-1",
        action_id="action-1",
        integration_id=integration_id,
    )


@pytest.mark.asyncio
async def test_technician_oauth_uses_pkce_one_time_state_and_encrypted_session_tokens():
    factory = create_session_factory("sqlite+aiosqlite:///:memory:")
    await create_schema(factory)
    await seed_integration(factory)
    vault = NinjaOneTokenVault(Fernet.generate_key().decode("ascii"))
    observed = {}

    async def token_handler(request: httpx.Request):
        observed["path"] = request.url.path
        observed["form"] = parse_qs(request.content.decode())
        return httpx.Response(
            200,
            json={
                "access_token": "technician-access-token",
                "refresh_token": "technician-refresh-token",
                "expires_in": 3600,
                "scope": "monitoring management",
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(token_handler))
    service = NinjaOneOAuthService(
        factory,
        credentials=FakeCredentialResolver(),
        vault=vault,
        client=client,
    )

    start = await service.start_authorization(
        principal=make_principal(),
        integration_id="ninjaone",
    )
    authorization_query = parse_qs(urlparse(start["authorization_url"]).query)
    assert urlparse(start["authorization_url"]).path == "/ws/oauth/authorize"
    assert authorization_query["response_type"] == ["code"]
    assert authorization_query["code_challenge_method"] == ["S256"]
    assert authorization_query["scope"] == ["monitoring management"]
    state_hash = hashlib.sha256(start["state"].encode()).hexdigest()

    result = await service.complete_authorization(code="one-time-code", state=start["state"])
    assert result["connected"] is True
    assert result["integration_id"] == "ninjaone"
    assert "principal_id" not in result
    assert observed["path"] == "/ws/oauth/token"
    assert observed["form"]["grant_type"] == ["authorization_code"]
    assert observed["form"]["client_secret"] == ["test-ninjaone-client-secret"]
    verifier = observed["form"]["code_verifier"][0]
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).decode("ascii").rstrip("=")
    assert challenge == authorization_query["code_challenge"][0]

    async with factory() as session:
        state_row = await session.get(NinjaOneOAuthStateRow, state_hash)
        credential = await session.get(NinjaOneOAuthCredentialRow, {
            "tenant_id": "tenant-a",
            "principal_id": "technician-1",
            "session_id": "browser-session-1",
            "integration_id": "ninjaone",
        })
    assert state_row.consumed_at_epoch is not None
    assert credential is not None
    assert credential.access_token_ciphertext != "technician-access-token"
    assert vault.decrypt(credential.access_token_ciphertext) == "technician-access-token"
    assert credential.refresh_token_ciphertext != "technician-refresh-token"
    assert vault.decrypt(credential.refresh_token_ciphertext) == "technician-refresh-token"

    async def should_not_refresh(request: httpx.Request):
        pytest.fail("A valid technician access token should be reused until expiry.")

    token_client = httpx.AsyncClient(transport=httpx.MockTransport(should_not_refresh))
    provider = NinjaOneAccessTokenProvider(
        factory,
        credentials=FakeCredentialResolver(),
        vault=vault,
        client=token_client,
    )
    assert await provider.get_access_token(
        integration_id="ninjaone",
        context=make_context(),
    ) == "technician-access-token"

    with pytest.raises(NinjaOneOAuthError):
        await provider.get_access_token(
            integration_id="ninjaone",
            context=make_context(session_id="another-browser-session"),
        )

    with pytest.raises(NinjaOneOAuthError):
        await service.complete_authorization(code="replayed-code", state=start["state"])

    await provider.close()
    await service.close()
    await dispose_session_factory(factory)


@pytest.mark.asyncio
async def test_m2m_token_is_separate_from_technician_tokens_and_cached_per_config():
    factory = create_session_factory("sqlite+aiosqlite:///:memory:")
    await create_schema(factory)
    await seed_integration(factory, auth_mode="application")
    calls = []

    async def handler(request: httpx.Request):
        form = parse_qs(request.content.decode())
        calls.append(form)
        return httpx.Response(
            200,
            json={"access_token": "application-token", "expires_in": 3600},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = NinjaOneAccessTokenProvider(
        factory,
        credentials=FakeCredentialResolver(),
        vault=NinjaOneTokenVault(None),
        client=client,
    )
    assert await provider.get_access_token(
        integration_id="ninjaone",
        context=make_context(),
    ) == "application-token"
    assert await provider.get_access_token(
        integration_id="ninjaone",
        context=make_context(session_id="browser-session-2"),
    ) == "application-token"
    assert len(calls) == 1
    assert calls[0]["grant_type"] == ["client_credentials"]
    assert calls[0]["scope"] == ["monitoring management"]
    await provider.close()
    await dispose_session_factory(factory)


@pytest.mark.asyncio
async def test_ninjaone_connector_uses_fixed_read_paths_and_tenant_transport():
    factory = create_session_factory("sqlite+aiosqlite:///:memory:")
    await create_schema(factory)
    await seed_integration(factory, auth_mode="application")
    observed = {}

    async def handler(request: httpx.Request):
        observed["path"] = request.url.path
        observed["params"] = dict(request.url.params)
        observed["authorization"] = request.headers["Authorization"]
        return httpx.Response(200, json=[{"id": 123, "systemName": "VM-68B761"}])

    class FakeAccessTokens:
        async def get_access_token(self, *, integration_id, context):
            assert integration_id == "ninjaone"
            assert context.principal.tenant_id == "tenant-a"
            return "test-bearer-token"

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    transport = NinjaOneHTTPTransport(factory, FakeAccessTokens(), client=client)
    connector = NinjaOneConnector(transport)

    result = await connector.invoke(
        "devices.list",
        {"page_size": 25},
        make_context(),
    )
    assert result["items"] == [{"id": 123, "systemName": "VM-68B761"}]
    assert observed["path"] == "/v2/devices"
    assert observed["params"]["pageSize"] == "25"
    assert observed["authorization"] == "Bearer test-bearer-token"

    with pytest.raises(LookupError):
        await connector.invoke("arbitrary.http", {}, make_context())
    with pytest.raises(NinjaOneHTTPError):
        await transport.request("POST", "/v2/device/123/script/run", {}, make_context())
    with pytest.raises(NinjaOneHTTPError):
        await transport.request("GET", "//evil.example/v2/devices", {}, make_context())

    await client.aclose()
    await dispose_session_factory(factory)


@pytest.mark.asyncio
async def test_ninjaone_integration_creation_seeds_disabled_reviewed_read_tool_catalog_and_audit():
    factory = create_session_factory("sqlite+aiosqlite:///:memory:")
    await create_schema(factory)
    owner = PrincipalContext(
        principal_id="platform-owner",
        tenant_id="tenant-a",
        principal_type="administrator",
        roles=("platform-owner",),
        authenticated=True,
    )
    service = AdminControlPlane(factory, owner)
    result = await service.create_integration({
        "integration_id": "ninjaone",
        "display_name": "NinjaOne",
        "vendor": "NinjaOne",
        "product": "RMM",
        "base_url": "https://eu.ninjarmm.com",
        "auth_mode": "application",
        "credential_ref": "env://NINJAONE_CLIENT_SECRET",
        "config_json": {
            "client_id": "ninjaone-client-id",
            "scopes": ["monitoring"],
        },
        "enabled": False,
    })
    assert result["integration_id"] == "ninjaone"

    async with factory() as session:
        tools = (await session.scalars(select(AdminToolRow).where(
            AdminToolRow.tenant_id == "tenant-a"
        ))).all()
    assert {row.tool_id for row in tools} == {
        item["tool_id"] for item in NINJAONE_DEFAULT_TOOL_CATALOG
    }
    assert all(not row.enabled for row in tools)
    script_tool = next(row for row in tools if row.tool_id == "ninjaone.automation.script.run")
    access_tool = next(row for row in tools if row.tool_id == "ninjaone.end_user.device_access.add")
    read_tools = [
        row for row in tools
        if row.tool_id not in {script_tool.tool_id, access_tool.tool_id}
    ]
    assert len(read_tools) == 6
    assert all(row.risk == "read" for row in read_tools)
    activity_tool = next(row for row in read_tools if row.tool_id == "ninjaone.device.activities")
    assert activity_tool.permission == "automation:activity:read"
    assert activity_tool.enabled is False
    assert activity_tool.resource_scope_required is True
    assert activity_tool.resource_ref_field == "device_id"
    assert access_tool.risk == "high"
    assert access_tool.permission == "access:grant"
    assert access_tool.enabled is False
    assert access_tool.resource_scope_required is True
    assert access_tool.resource_ref_field == "end_user_id"
    assert access_tool.idempotency == "never_retry"
    assert script_tool.operation_id == "automation.script.run"
    assert "parameters" in script_tool.input_schema["properties"]
    assert script_tool.risk == "high"
    assert script_tool.permission == "automation:script:run"
    assert script_tool.verification_tool_id is None
    assert script_tool.idempotency == "never_retry"
    # MCP continues to expose only the five read-only tools in Phase 11.

    await dispose_session_factory(factory)


@pytest.mark.asyncio
async def test_mcp_server_registers_only_read_ninjaone_tools_and_uses_harness_auth():
    pytest.importorskip("mcp")
    from harness.integrations.ninjaone.mcp_server import build_ninjaone_mcp_server

    factory = create_session_factory("sqlite+aiosqlite:///:memory:")
    await create_schema(factory)

    class FakeOIDC:
        _issuer = "https://identity.example.test/tenant"

        async def authenticate(self, token):
            raise ValueError("No token")

    server, server_app, close_resources = build_ninjaone_mcp_server(
        sessions=factory,
        runtime_configuration=DatabaseRuntimeConfigurationLoader(factory),
        oidc_authenticator=FakeOIDC(),
        credential_resolver=FakeCredentialResolver(),
        token_encryption_key=Fernet.generate_key().decode("ascii"),
        resource_server_url="https://mcp.example.test/mcp",
        allowed_hosts=["mcp.example.test", "mcp.example.test:*"],
    )
    tools = await server.list_tools()
    names = {item.name for item in tools}
    assert names == {
        "ninjaone_list_devices",
        "ninjaone_get_device",
        "ninjaone_list_organizations",
        "ninjaone_list_automation_scripts",
        "ninjaone_get_device_scripting_options",
    }
    assert server_app is not None
    await close_resources()
    await dispose_session_factory(factory)
