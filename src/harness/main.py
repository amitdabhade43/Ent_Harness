"""FastAPI application factory with hardened HTTP defaults."""

from functools import lru_cache
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response
from pydantic_settings import BaseSettings, SettingsConfigDict

from harness.api.routes.admin import router as admin_router
from harness.security.oidc import OIDCAuthenticator


class Settings(BaseSettings):
    """Validated process settings; secret values belong in an external secret manager."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_name: str = "Enterprise IT Harness"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = ""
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


def create_app(settings: Settings | None = None, *, oidc_authenticator=None) -> FastAPI:
    """Create an app instance with explicit, testable configuration."""

    config = settings or get_settings()
    app = FastAPI(
        title=config.app_name,
        version="0.1.0",
        docs_url=None if config.is_production else "/docs",
        redoc_url=None if config.is_production else "/redoc",
        openapi_url=None if config.is_production else "/openapi.json",
    )
    app.state.settings = config
    app.state.oidc_authenticator = oidc_authenticator or OIDCAuthenticator(
        issuer=config.oidc_issuer,
        audience=config.oidc_audience,
        jwks_uri=config.oidc_jwks_uri,
        tenant_claim=config.oidc_tenant_claim,
        roles_claim=config.oidc_roles_claim,
    )
    app.add_middleware(SecurityHeadersMiddleware)

    if config.parsed_cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=config.parsed_cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        )

    @app.get("/health/live", tags=["health"])
    async def liveness() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/health/ready", tags=["health"])
    async def readiness(request: Request) -> dict[str, str]:
        return {
            "status": "ready",
            "environment": request.app.state.settings.app_env,
            "dependencies": "not-probed-by-this-endpoint",
        }

    app.include_router(_versioned_health_router(config.api_v1_prefix))
    app.include_router(admin_router, prefix=config.api_v1_prefix)

    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "service": config.app_name,
            "version": "0.1.0",
            "status": "available",
            "docs": "disabled" if config.is_production else "/docs",
        }

    return app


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
            "dependencies": "not-probed-by-this-endpoint",
        }

    return router


app = create_app()
