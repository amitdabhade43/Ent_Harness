import httpx
import pytest

from harness.inference.gateway import DatabaseModelGateway, ModelProviderNotConfigured
from harness.persistence.database import create_schema, create_session_factory, dispose_session_factory
from harness.persistence.models import AdminModelProviderRow, AdminSettingRow, AdminUserRow
from harness.security.models import PrincipalContext


def principal(tenant_id="tenant-a"):
    return PrincipalContext(
        principal_id="tech-1",
        tenant_id=tenant_id,
        principal_type="technician",
        roles=("helpdesk",),
        authenticated=True,
    )


@pytest.mark.asyncio
async def test_database_model_gateway_uses_tenant_default_provider_and_current_config():
    factory = create_session_factory("sqlite+aiosqlite:///:memory:")
    await create_schema(factory)
    async with factory() as session, session.begin():
        session.add(AdminUserRow(
            tenant_id="tenant-a", principal_id="tech-1",
            display_name="Technician", email="tech@example.test", status="active",
            created_by="owner", created_at_epoch=1, updated_at_epoch=1,
        ))
        session.add(AdminModelProviderRow(
            tenant_id="tenant-a",
            provider_id="local-qwen",
            display_name="Local Qwen",
            provider_type="foundry_local",
            base_url="http://localhost:5273/v1",
            model_name="qwen-local",
            credential_ref=None,
            settings_json={"temperature": 0.2},
            enabled=True,
            updated_by="owner",
            updated_at_epoch=1,
        ))
        session.add(AdminSettingRow(
            tenant_id="tenant-a",
            setting_key="default_model_provider",
            value_json="local-qwen",
            updated_by="owner",
            updated_at_epoch=1,
        ))

    async def handler(request):
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Ready."}}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    gateway = DatabaseModelGateway(factory, client=client)
    from harness.inference.models import ChatMessage

    result = await gateway.complete(
        principal=principal(),
        messages=[ChatMessage(role="user", content="Say ready.")],
    )
    assert result.provider_id == "local-qwen"
    assert result.content == "Ready."

    with pytest.raises(ModelProviderNotConfigured):
        await gateway.complete(
            principal=principal("tenant-b"),
            messages=[ChatMessage(role="user", content="Should not resolve tenant A.")],
        )

    await client.aclose()
    await dispose_session_factory(factory)


@pytest.mark.asyncio
async def test_database_model_gateway_refuses_disabled_provider():
    factory = create_session_factory("sqlite+aiosqlite:///:memory:")
    await create_schema(factory)
    async with factory() as session, session.begin():
        session.add(AdminUserRow(
            tenant_id="tenant-a", principal_id="tech-1",
            display_name="Technician", email="tech@example.test", status="active",
            created_by="owner", created_at_epoch=1, updated_at_epoch=1,
        ))
        session.add(AdminModelProviderRow(
            tenant_id="tenant-a",
            provider_id="local-qwen",
            display_name="Local Qwen",
            provider_type="ollama",
            base_url="http://localhost:11434",
            model_name="qwen3",
            credential_ref=None,
            settings_json={},
            enabled=False,
            updated_by="owner",
            updated_at_epoch=1,
        ))
        session.add(AdminSettingRow(
            tenant_id="tenant-a",
            setting_key="default_model_provider",
            value_json="local-qwen",
            updated_by="owner",
            updated_at_epoch=1,
        ))

    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))
    gateway = DatabaseModelGateway(factory, client=client)
    from harness.inference.models import ChatMessage

    with pytest.raises(ModelProviderNotConfigured):
        await gateway.complete(
            principal=principal(),
            messages=[ChatMessage(role="user", content="Hello.")],
        )

    await client.aclose()
    await dispose_session_factory(factory)
