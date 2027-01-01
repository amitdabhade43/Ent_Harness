"""FastAPI application factory with database-backed administration support."""

from functools import lru_cache
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from harness.api.routes.agui import router as agui_router
from harness.api.routes.admin import router as admin_router
from harness.api.routes.automation import router as automation_router
from harness.api.routes.ninjaone_oauth import router as ninjaone_oauth_router
from harness.api.routes.ninjaone_openapi import router as ninjaone_openapi_router
from harness.api.routes.people_access import router as people_access_router
from harness.api.routes.specialists import router as specialists_router
from harness.api.routes.specialist_workspace import router as specialist_workspace_router
from harness.inference.credentials import CredentialResolver, EnvironmentCredentialResolver
from harness.inference.gateway import DatabaseModelGateway
from harness.inference.routes import router as assistant_router
from harness.persistence.database import create_session_factory, dispose_session_factory
from harness.runtime.configuration import DatabaseRuntimeConfigurationLoader
from harness.security.oidc import OIDCAuthenticator


class Settings(BaseSettings):
    """Validated process settings; credential material remains in an external secret manager."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_name: str = "Enterprise IT Harness"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = ""
    database_url: str | None = None
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_jwks_uri: str | None = None
    oidc_tenant_claim: str = "tid"
    oidc_roles_claim: str = "roles"
    ninjaone_token_encryption_key: str | None = None
    mcp_enabled: bool = False
    mcp_resource_url: str | None = None
    mcp_allowed_hosts: str = ""
    mcp_allowed_origins: str = ""

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def parsed_cors_origins(self) -> list[str]:
        return [value.strip() for value in self.cors_origins.split(",") if value.strip()]

    @property
    def parsed_mcp_allowed_hosts(self) -> list[str]:
        return [value.strip() for value in self.mcp_allowed_hosts.split(",") if value.strip()]

    @property
    def parsed_mcp_allowed_origins(self) -> list[str]:
        return [value.strip() for value in self.mcp_allowed_origins.split(",") if value.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        if request.app.state.settings.is_production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        request_id = request.headers.get("X-Request-ID", "")
        if not request_id or len(request_id) > 128 or any(ord(char) < 33 for char in request_id):
            request_id = str(uuid4())
        response.headers["X-Request-ID"] = request_id
        return response


def create_app(
    settings: Settings | None = None,
    *,
    oidc_authenticator=None,
    session_factory=None,
    credential_resolver: CredentialResolver | None = None,
    model_gateway: DatabaseModelGateway | None = None,
) -> FastAPI:
    """Create an app with injectable identity and database dependencies for tests."""

    config = settings or get_settings()
    application = FastAPI(
        title=config.app_name,
        version="0.2.0",
        docs_url=None if config.is_production else "/docs",
        redoc_url=None if config.is_production else "/redoc",
        openapi_url=None if config.is_production else "/openapi.json",
    )
    application.state.settings = config
    application.state.oidc_authenticator = oidc_authenticator or OIDCAuthenticator(
        issuer=config.oidc_issuer,
        audience=config.oidc_audience,
        jwks_uri=config.oidc_jwks_uri,
        tenant_claim=config.oidc_tenant_claim,
        roles_claim=config.oidc_roles_claim,
    )

    owns_session_factory = False
    configured_sessions = session_factory
    if configured_sessions is None and config.database_url:
        configured_sessions = create_session_factory(config.database_url)
        owns_session_factory = True
    application.state.session_factory = configured_sessions
    from harness.events.service import TaskEventService
    application.state.task_event_service = TaskEventService(configured_sessions) if configured_sessions else None
    application.state.runtime_configuration = (
        DatabaseRuntimeConfigurationLoader(configured_sessions) if configured_sessions else None
    )
    application.state.build_tool_gateway = (
        application.state.runtime_configuration.build_tool_gateway
        if application.state.runtime_configuration is not None else None
    )
    active_credential_resolver = credential_resolver or EnvironmentCredentialResolver()
    application.state.model_gateway = model_gateway or (
        DatabaseModelGateway(
            configured_sessions,
            credentials=active_credential_resolver,
        )
        if configured_sessions else None
    )
    application.state.ninjaone_oauth = None
    application.state.ninjaone_token_provider = None
    application.state.ninjaone_http_transport = None
    application.state.ninjaone_tool_gateway = None
    application.state.automation_approvals = None
    application.state.automation_approval_repository = None
    application.state.automation_execution_repository = None
    application.state.automation_execution_coordinator = None
    application.state.specialist_supervisor = None
    application.state.ninjaone_people_access = None
    if configured_sessions is not None:
        from harness.approvals.service import ApprovalService, SQLAlchemyApprovalRepository
        from harness.execution.coordinator import ExecutionCoordinator
        from harness.execution.repository import SQLAlchemyExecutionRepository
        from harness.execution.verification import VerificationRegistry
        from harness.integrations.base import ConnectorRegistry
        from harness.integrations.ninjaone.adapter import NINJAONE_DEFAULT_TOOL_CATALOG, NinjaOneConnector
        from harness.integrations.ninjaone.openapi_catalog import NinjaOneDynamicOpenAPIExecutor
        from harness.integrations.ninjaone.oauth import (
            NinjaOneAccessTokenProvider, NinjaOneOAuthService, NinjaOneTokenVault,
        )
        from harness.integrations.ninjaone.transport import NinjaOneHTTPTransport
        from harness.tools.contracts import ToolContract
        from harness.tools.registry import ToolRegistry

        application.state.ninjaone_token_vault = NinjaOneTokenVault(
            config.ninjaone_token_encryption_key
        )
        application.state.ninjaone_oauth = NinjaOneOAuthService(
            configured_sessions,
            credentials=active_credential_resolver,
            vault=application.state.ninjaone_token_vault,
        )
        application.state.ninjaone_token_provider = NinjaOneAccessTokenProvider(
            configured_sessions,
            credentials=active_credential_resolver,
            vault=application.state.ninjaone_token_vault,
        )
        application.state.ninjaone_http_transport = NinjaOneHTTPTransport(
            configured_sessions,
            application.state.ninjaone_token_provider,
        )
        tool_registry = ToolRegistry()
        for definition in NINJAONE_DEFAULT_TOOL_CATALOG:
            tool_registry.register(ToolContract(**{**definition, "enabled": True}))
        connector_registry = ConnectorRegistry()
        application.state.ninjaone_openapi_executor = NinjaOneDynamicOpenAPIExecutor(
            configured_sessions, application.state.ninjaone_http_transport,
        )
        connector_registry.register(NinjaOneConnector(
            application.state.ninjaone_http_transport,
            dynamic_executor=application.state.ninjaone_openapi_executor,
        ))
        application.state.ninjaone_tool_gateway = application.state.runtime_configuration.build_tool_gateway(
            tool_registry, connector_registry
        )
        application.state.automation_approval_repository = SQLAlchemyApprovalRepository(configured_sessions)
        application.state.automation_approvals = ApprovalService(
            application.state.automation_approval_repository
        )
        from harness.integrations.ninjaone.people_access import (
            NinjaOneDeviceAccessVerifier, NinjaOnePeopleAccessService,
        )
        application.state.ninjaone_people_access = NinjaOnePeopleAccessService(
            configured_sessions, application.state.ninjaone_tool_gateway,
        )
        verification_registry = VerificationRegistry()
        verification_registry.register(
            "ninjaone.end_user.device_access.add",
            NinjaOneDeviceAccessVerifier(application.state.ninjaone_people_access),
        )
        application.state.automation_execution_repository = SQLAlchemyExecutionRepository(configured_sessions)
        application.state.automation_execution_coordinator = ExecutionCoordinator(
            gateway=application.state.ninjaone_tool_gateway,
            approvals=application.state.automation_approvals,
            executions=application.state.automation_execution_repository,
            verifiers=verification_registry,
        )
        from harness.specialists.supervisor import BoundedSpecialistSupervisor, DatabaseSpecialistLifecycleStore
        from harness.specialists.workspace import SpecialistSkillService, SpecialistWorkspaceService
        application.state.specialist_supervisor = BoundedSpecialistSupervisor(
            configuration=application.state.runtime_configuration,
            gateway=application.state.ninjaone_tool_gateway,
            lifecycle=DatabaseSpecialistLifecycleStore(configured_sessions),
            skills=SpecialistSkillService(configured_sessions),
            workspace=SpecialistWorkspaceService(configured_sessions),
            task_events=application.state.task_event_service,
        )
    application.state.ninjaone_mcp_server = None
    application.state.ninjaone_mcp_app = None
    application.state.ninjaone_mcp_close = None
    if config.mcp_enabled:
        if configured_sessions is None or application.state.runtime_configuration is None:
            raise ValueError("MCP_ENABLED requires a configured database.")
        if not config.mcp_resource_url:
            raise ValueError("MCP_ENABLED requires MCP_RESOURCE_URL.")
        resource_host = urlsplit(config.mcp_resource_url).hostname
        local_hosts = {"localhost", "127.0.0.1", "::1"}
        if not config.parsed_mcp_allowed_hosts and resource_host not in local_hosts:
            raise ValueError("Non-local MCP_RESOURCE_URL requires an explicit MCP_ALLOWED_HOSTS allowlist.")
        if config.is_production and not config.parsed_mcp_allowed_hosts:
            raise ValueError("Production MCP requires MCP_ALLOWED_HOSTS.")
        from harness.integrations.ninjaone.mcp_server import build_ninjaone_mcp_server

        (
            application.state.ninjaone_mcp_server,
            application.state.ninjaone_mcp_app,
            application.state.ninjaone_mcp_close,
        ) = build_ninjaone_mcp_server(
            sessions=configured_sessions,
            runtime_configuration=application.state.runtime_configuration,
            oidc_authenticator=application.state.oidc_authenticator,
            credential_resolver=active_credential_resolver,
            token_encryption_key=config.ninjaone_token_encryption_key,
            resource_server_url=config.mcp_resource_url,
            allowed_hosts=config.parsed_mcp_allowed_hosts or None,
            allowed_origins=config.parsed_mcp_allowed_origins or None,
        )

    application.add_middleware(SecurityHeadersMiddleware)
    if config.parsed_cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=config.parsed_cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=[
                "Authorization", "Content-Type", "X-Request-ID", "Last-Event-ID",
                "Mcp-Method", "Mcp-Name", "Mcp-Protocol-Version", "Mcp-Session-Id",
            ],
            expose_headers=["Mcp-Session-Id"],
        )

    @application.get("/health/live", tags=["health"])
    async def liveness() -> dict[str, str]:
        return {"status": "alive"}

    @application.get("/health/ready", tags=["health"])
    async def readiness(request: Request) -> dict[str, str]:
        return {
            "status": "ready",
            "environment": request.app.state.settings.app_env,
            "database": "configured" if request.app.state.session_factory else "not-configured",
        }

    application.include_router(_versioned_health_router(config.api_v1_prefix))
    application.include_router(admin_router, prefix=config.api_v1_prefix)
    application.include_router(assistant_router, prefix=config.api_v1_prefix)
    application.include_router(agui_router, prefix=config.api_v1_prefix)
    application.include_router(ninjaone_oauth_router, prefix=config.api_v1_prefix)
    application.include_router(ninjaone_openapi_router, prefix=config.api_v1_prefix)
    application.include_router(people_access_router, prefix=config.api_v1_prefix)
    application.include_router(automation_router, prefix=config.api_v1_prefix)
    application.include_router(specialist_workspace_router, prefix=config.api_v1_prefix)
    application.include_router(specialists_router, prefix=config.api_v1_prefix)

    if application.state.ninjaone_mcp_server is not None:
        @application.on_event("startup")
        async def start_ninjaone_mcp() -> None:
            manager_context = application.state.ninjaone_mcp_server.session_manager.run()
            await manager_context.__aenter__()
            application.state.ninjaone_mcp_session_context = manager_context

        @application.on_event("shutdown")
        async def stop_ninjaone_mcp() -> None:
            manager_context = getattr(application.state, "ninjaone_mcp_session_context", None)
            if manager_context is not None:
                await manager_context.__aexit__(None, None, None)
            await application.state.ninjaone_mcp_close()

    @application.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "service": config.app_name,
            "version": "0.2.0",
            "status": "available",
            "docs": "disabled" if config.is_production else "/docs",
        }

    if application.state.ninjaone_mcp_app is not None:
        # Mounted last so the MCP catch-all does not shadow FastAPI administration routes.
        application.mount("/", application.state.ninjaone_mcp_app, name="ninjaone-mcp")


    if application.state.ninjaone_oauth is not None:
        @application.on_event("shutdown")
        async def close_ninjaone_oauth() -> None:
            await application.state.ninjaone_oauth.close()

    if application.state.ninjaone_token_provider is not None:
        @application.on_event("shutdown")
        async def close_automation_connector_clients() -> None:
            await application.state.ninjaone_http_transport.close()
            await application.state.ninjaone_token_provider.close()

    if application.state.model_gateway is not None and model_gateway is None:
        @application.on_event("shutdown")
        async def close_model_gateway() -> None:
            await application.state.model_gateway.close()

    # Dispose the database after all connector, OAuth and MCP services have stopped.
    if owns_session_factory:
        @application.on_event("shutdown")
        async def close_database() -> None:
            await dispose_session_factory(configured_sessions)

    return application


def _versioned_health_router(prefix: str):
    from fastapi import APIRouter

    router = APIRouter(prefix=prefix, tags=["health"])

    @router.get("/health/live")
    async def versioned_liveness() -> dict[str, str]:
        return {"status": "alive"}

    @router.get("/health/ready")
    async def versioned_readiness(request: Request) -> dict[str, str]:
        return {
            "status": "ready",
            "environment": request.app.state.settings.app_env,
            "database": "configured" if request.app.state.session_factory else "not-configured",
        }

    return router


app = create_app()
