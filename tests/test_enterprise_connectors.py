import httpx
import pytest

from harness.integrations.base import ConnectorExecutionContext
from harness.integrations.http import FixedOriginRESTTransport
from harness.integrations.microsoft_graph.adapter import MicrosoftGraphConnector
from harness.integrations.servicenow.adapter import ServiceNowConnector
from harness.security.models import PrincipalContext


class FakeTokens:
    async def get_access_token(self, *, credential_ref, audience, context):
        assert credential_ref == "secret://tenant-a/graph"
        assert context.principal.tenant_id == "tenant-a"
        return "test-token"


def make_context():
    return ConnectorExecutionContext(
        principal=PrincipalContext(
            principal_id="tech-1", tenant_id="tenant-a", principal_type="technician",
            roles=("helpdesk",), authenticated=True,
        ),
        trace_id="trace-1", action_id="action-1",
    )


@pytest.mark.asyncio
async def test_graph_device_get_uses_fixed_allowlisted_endpoint_and_escaped_id():
    observed = {}

    async def handler(request: httpx.Request):
        observed["url"] = str(request.url)
        observed["auth"] = request.headers["Authorization"]
        return httpx.Response(200, json={"id": "device/1", "deviceName": "LAPTOP-1"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    transport = FixedOriginRESTTransport(
        base_url="https://graph.microsoft.com", audience="https://graph.microsoft.com",
        credential_ref="secret://tenant-a/graph", token_provider=FakeTokens(), client=client,
    )
    connector = MicrosoftGraphConnector(transport)
    result = await connector.invoke(
        "managed_device.get", {"managed_device_id": "device/1"}, make_context()
    )
    assert result["deviceName"] == "LAPTOP-1"
    assert observed["url"].endswith("/v1.0/deviceManagement/managedDevices/device%2F1")
    assert observed["auth"] == "Bearer test-token"
    await client.aclose()


@pytest.mark.asyncio
async def test_graph_refuses_unlisted_operation():
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))
    transport = FixedOriginRESTTransport(
        base_url="https://graph.microsoft.com", audience="graph",
        credential_ref="secret://tenant-a/graph", token_provider=FakeTokens(), client=client,
    )
    with pytest.raises(LookupError):
        await MicrosoftGraphConnector(transport).invoke("arbitrary.delete", {}, make_context())
    await client.aclose()


@pytest.mark.asyncio
async def test_servicenow_create_uses_incident_only_and_field_allowlist():
    observed = {}

    async def handler(request: httpx.Request):
        observed["method"] = request.method
        observed["path"] = request.url.path
        observed["body"] = request.read().decode()
        return httpx.Response(201, json={"result": {"sys_id": "abc", "number": "INC001"}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    transport = FixedOriginRESTTransport(
        base_url="https://example.service-now.com", audience="servicenow",
        credential_ref="secret://tenant-a/servicenow", token_provider=FakeTokens(), client=client,
    )
    # Use a test provider with the ServiceNow reference.
    class ServiceNowTokens(FakeTokens):
        async def get_access_token(self, *, credential_ref, audience, context):
            assert credential_ref == "secret://tenant-a/servicenow"
            return "sn-token"

    transport = FixedOriginRESTTransport(
        base_url="https://example.service-now.com", audience="servicenow",
        credential_ref="secret://tenant-a/servicenow", token_provider=ServiceNowTokens(), client=client,
    )
    result = await ServiceNowConnector(transport).invoke(
        "incident.create",
        {"short_description": "VPN unavailable", "description": "User cannot connect", "ignore_me": "no"},
        make_context(),
    )
    assert result["result"]["number"] == "INC001"
    assert observed["method"] == "POST"
    assert observed["path"] == "/api/now/table/incident"
    assert "ignore_me" not in observed["body"]
    await client.aclose()


@pytest.mark.asyncio
async def test_servicenow_does_not_expose_delete_or_arbitrary_table():
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})))
    transport = FixedOriginRESTTransport(
        base_url="https://example.service-now.com", audience="servicenow",
        credential_ref="secret://tenant-a/servicenow", token_provider=FakeTokens(), client=client,
    )
    connector = ServiceNowConnector(transport)
    with pytest.raises(LookupError):
        await connector.invoke("incident.delete", {"sys_id": "abc"}, make_context())
    await client.aclose()


def test_rest_transport_rejects_non_https_and_user_controlled_url():
    with pytest.raises(ValueError):
        FixedOriginRESTTransport(
            base_url="http://graph.microsoft.com", audience="graph",
            credential_ref="secret://tenant-a/graph", token_provider=FakeTokens(),
        )
