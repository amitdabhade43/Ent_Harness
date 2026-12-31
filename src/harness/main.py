"""FastAPI application foundation for the Enterprise IT Harness."""

from functools import lru_cache

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Process settings. Connector secrets are deliberately not stored here."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_name: str = "Enterprise IT Harness"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = ""

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def parsed_cors_origins(self) -> list[str]:
        return [value.strip() for value in self.cors_origins.split(",") if value.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create an app instance with explicit settings for deterministic tests."""

    config = settings or get_settings()
    app = FastAPI(
        title=config.app_name,
        version="0.1.0",
        docs_url=None if config.is_production else "/docs",
        redoc_url=None if config.is_production else "/redoc",
        openapi_url=None if config.is_production else "/openapi.json",
    )
    app.state.settings = config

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
        # Dependency probes are added alongside their owning persistence/queue phases.
        return {
            "status": "ready",
            "environment": request.app.state.settings.app_env,
            "dependencies": "not-configured-in-phase-1",
        }

    app.include_router(_versioned_health_router(config.api_v1_prefix))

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
            "dependencies": "not-configured-in-phase-1",
        }

    return router


app = create_app()
