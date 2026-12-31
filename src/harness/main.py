"""FastAPI application factory with database-backed administration support."""

from functools import lru_cache
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from harness.api.routes.admin import router as admin_router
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

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def parsed_cors_origins(self) -> list[str]:
        return [value.strip() for value in self.cors_origins.split(",") if value.strip()]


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
    application.state.runtime_configuration = (
        DatabaseRuntimeConfigurationLoader(configured_sessions) if configured_sessions else None
    )
    application.state.build_tool_gateway = (
        application.state.runtime_configuration.build_tool_gateway
        if application.state.runtime_configuration is not None else None
    )
    application.state.model_gateway = model_gateway or (
        DatabaseModelGateway(
            configured_sessions,
            credentials=credential_resolver or EnvironmentCredentialResolver(),
        )
        if configured_sessions else None
    )

    if owns_session_factory:
        @application.on_event("shutdown")
        async def close_database() -> None:
            await dispose_session_factory(configured_sessions)

    if application.state.model_gateway is not None and model_gateway is None:
        @application.on_event("shutdown")
        async def close_model_gateway() -> None:
            await application.state.model_gateway.close()

    application.add_middleware(SecurityHeadersMiddleware)
    if config.parsed_cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=config.parsed_cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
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

    @application.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "service": config.app_name,
            "version": "0.2.0",
            "status": "available",
            "docs": "disabled" if config.is_production else "/docs",
        }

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
