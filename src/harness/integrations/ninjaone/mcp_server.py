"""Protected Streamable HTTP MCP server for the reviewed NinjaOne read tool set."""

from typing import Any
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl

from harness.integrations.base import ConnectorRegistry
from harness.integrations.ninjaone.adapter import NinjaOneConnector
from harness.integrations.ninjaone.oauth import (
    NinjaOneAccessTokenProvider,
    NinjaOneTokenVault,
)
from harness.integrations.ninjaone.transport import NinjaOneHTTPTransport
from harness.security.models import PrincipalContext
from harness.tools.registry import ToolRegistry


class HarnessOIDCTokenVerifier:
    """Adapt the harness's issuer/audience-validated OIDC verifier to MCP resource auth."""

    def __init__(self, oidc_authenticator, resource_server_url: str) -> None:
        self._oidc = oidc_authenticator
        self._resource = resource_server_url

    async def verify_token(self, token: str):
        from mcp.server.auth.provider import AccessToken

        try:
            principal = await self._oidc.authenticate(token)
        except Exception:
            return None
        return AccessToken(
            token=token,
            client_id=principal.principal_id,
            subject=principal.principal_id,
            scopes=["harness:mcp"],
            resource=self._resource,
            claims={
                "tenant_id": principal.tenant_id,
                "principal_type": principal.principal_type,
                "roles": list(principal.roles),
                "session_id": principal.session_id,
            },
        )


class NinjaOneMCPDispatcher:
    """Send MCP tool calls through the same database-bound ToolGateway as the agent."""

    def __init__(self, gateway) -> None:
        self._gateway = gateway

    async def invoke(self, tool_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        from uuid import uuid4

        from mcp.server.auth.middleware.auth_context import get_access_token
        from mcp.server.mcpserver.exceptions import ToolError

        access_token = get_access_token()
        claims = access_token.claims if access_token is not None else None
        if not isinstance(claims, dict):
            raise ToolError("A validated harness identity is required.")
        principal_id = access_token.subject or access_token.client_id
        tenant_id = claims.get("tenant_id")
        principal_type = claims.get("principal_type")
        roles = claims.get("roles", [])
        session_id = claims.get("session_id")
        if (
            not isinstance(principal_id, str)
            or not isinstance(tenant_id, str)
            or principal_type != "technician"
            or not isinstance(roles, list)
            or any(not isinstance(role, str) for role in roles)
        ):
            raise ToolError("This MCP operation requires an authenticated technician identity.")
        try:
            principal = PrincipalContext(
                principal_id=principal_id,
                tenant_id=tenant_id,
                principal_type="technician",
                roles=tuple(sorted(set(roles))),
                session_id=session_id if isinstance(session_id, str) else None,
                authenticated=True,
            )
            return await self._gateway.invoke(
                principal=principal,
                tool_id=tool_id,
                payload=payload,
                trace_id=str(uuid4()),
                action_id=str(uuid4()),
            )
        except Exception as exc:
            # Do not expose transport bodies, tokens, SQL details or connector credentials.
            raise ToolError("NinjaOne operation was denied or could not be completed.") from exc


def build_ninjaone_mcp_server(
    *,
    sessions,
    runtime_configuration,
    oidc_authenticator,
    credential_resolver,
    token_encryption_key: str | None,
    resource_server_url: str,
    allowed_hosts: list[str] | None = None,
    allowed_origins: list[str] | None = None,
):
    """Create the SDK Streamable HTTP MCP server and its owned connector resources."""

    from mcp.server import MCPServer
    from mcp.server.auth.settings import AuthSettings
    from mcp.server.transport_security import TransportSecuritySettings

    parsed_resource = urlsplit(resource_server_url)
    local_resource = parsed_resource.hostname in {"localhost", "127.0.0.1", "::1"} and parsed_resource.port is not None
    if (
        not ((parsed_resource.scheme == "https" and parsed_resource.netloc) or
             (parsed_resource.scheme == "http" and local_resource))
        or parsed_resource.username
        or parsed_resource.password
        or parsed_resource.query
        or parsed_resource.fragment
    ):
        raise ValueError("MCP_RESOURCE_URL must be HTTPS or an explicit local development URL.")

    vault = NinjaOneTokenVault(token_encryption_key)
    token_provider = NinjaOneAccessTokenProvider(
        sessions,
        credentials=credential_resolver,
        vault=vault,
    )
    transport = NinjaOneHTTPTransport(sessions, token_provider)
    connectors = ConnectorRegistry()
    connectors.register(NinjaOneConnector(transport))
    gateway = runtime_configuration.build_tool_gateway(ToolRegistry(), connectors)
    dispatcher = NinjaOneMCPDispatcher(gateway)

    verifier = HarnessOIDCTokenVerifier(oidc_authenticator, resource_server_url)
    server = MCPServer(
        name="enterprise-it-harness-ninjaone",
        title="Enterprise IT Harness — NinjaOne",
        version="0.1.0",
        instructions=(
            "These tools expose reviewed, read-only NinjaOne operations. "
            "Every call is re-authorized against the authenticated technician's current "
            "tenant policy and resource scope. Script execution and other writes are not exposed."
        ),
        token_verifier=verifier,
        auth=AuthSettings(
            issuer_url=AnyHttpUrl(oidc_authenticator_issuer(oidc_authenticator)),
            resource_server_url=AnyHttpUrl(resource_server_url),
            required_scopes=[],
            validate_token_resource=False,
        ),
    )

    @server.tool(
        name="ninjaone_list_devices",
        description="List NinjaOne devices. Supports server-side page size, continuation ID and documented device filter syntax.",
        structured_output=True,
    )
    async def ninjaone_list_devices(
        page_size: int = 100,
        after: int | None = None,
        device_filter: str | None = None,
    ) -> dict[str, Any]:
        if page_size < 1 or page_size > 1000:
            raise ValueError("page_size must be between 1 and 1000.")
        if after is not None and after < 0:
            raise ValueError("after must be zero or greater.")
        return await dispatcher.invoke(
            "ninjaone.devices.list",
            {
                key: value for key, value in {
                    "page_size": page_size,
                    "after": after,
                    "device_filter": device_filter,
                }.items() if value is not None
            },
        )

    @server.tool(
        name="ninjaone_get_device",
        description="Get a NinjaOne device by its numeric device ID.",
        structured_output=True,
    )
    async def ninjaone_get_device(device_id: int) -> dict[str, Any]:
        if device_id <= 0:
            raise ValueError("device_id must be a positive integer.")
        return await dispatcher.invoke("ninjaone.device.get", {"device_id": device_id})

    @server.tool(
        name="ninjaone_list_organizations",
        description="List NinjaOne organizations with paging and an optional organization filter.",
        structured_output=True,
    )
    async def ninjaone_list_organizations(
        page_size: int = 100,
        after: int | None = None,
        organization_filter: str | None = None,
    ) -> dict[str, Any]:
        if page_size < 1 or page_size > 1000:
            raise ValueError("page_size must be between 1 and 1000.")
        if after is not None and after < 0:
            raise ValueError("after must be zero or greater.")
        return await dispatcher.invoke(
            "ninjaone.organizations.list",
            {
                key: value for key, value in {
                    "page_size": page_size,
                    "after": after,
                    "organization_filter": organization_filter,
                }.items() if value is not None
            },
        )

    @server.tool(
        name="ninjaone_list_automation_scripts",
        description="List available NinjaOne automation-library scripts and their supported operating systems and architectures. Does not execute scripts.",
        structured_output=True,
    )
    async def ninjaone_list_automation_scripts(language: str | None = None) -> dict[str, Any]:
        return await dispatcher.invoke(
            "ninjaone.automation.scripts.list",
            {"language": language} if language is not None else {},
        )

    @server.tool(
        name="ninjaone_get_device_scripting_options",
        description="Read the built-in actions, library scripts and run-as credential options available for a device. Does not execute scripts.",
        structured_output=True,
    )
    async def ninjaone_get_device_scripting_options(
        device_id: int,
        language: str | None = None,
    ) -> dict[str, Any]:
        if device_id <= 0:
            raise ValueError("device_id must be a positive integer.")
        return await dispatcher.invoke(
            "ninjaone.device.scripting_options",
            {
                key: value for key, value in {
                    "device_id": device_id,
                    "language": language,
                }.items() if value is not None
            },
        )

    if allowed_hosts:
        security = TransportSecuritySettings(
            allowed_hosts=allowed_hosts,
            allowed_origins=allowed_origins or [],
        )
    else:
        security = None

    async def close_resources() -> None:
        await transport.close()
        await token_provider.close()

    server_app = server.streamable_http_app(
        streamable_http_path="/mcp",
        transport_security=security,
    )
    return server, server_app, close_resources


def oidc_authenticator_issuer(authenticator) -> str:
    """Read the configured issuer without weakening token validation."""

    issuer = getattr(authenticator, "_issuer", None)
    if not isinstance(issuer, str) or not issuer.startswith("https://"):
        raise ValueError("MCP server requires a configured HTTPS OIDC issuer.")
    return issuer
