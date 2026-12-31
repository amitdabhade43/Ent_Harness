"""FastAPI authentication and Platform Owner authorization dependencies."""

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.persistence.models import AdminUserRow
from harness.security.models import PrincipalContext
from harness.security.oidc import AuthenticationError, AuthenticationNotConfigured

bearer_scheme = HTTPBearer(auto_error=False)


async def _enforce_local_user_status(
    session_factory: async_sessionmaker[AsyncSession] | None,
    principal: PrincipalContext,
) -> None:
    if session_factory is None:
        return
    async with session_factory() as session:
        mapping = await session.get(AdminUserRow, {
            "tenant_id": principal.tenant_id,
            "principal_id": principal.principal_id,
        })
    if mapping is not None and mapping.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This identity is not active in the tenant administration directory.",
        )


async def require_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> PrincipalContext:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer authentication is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        principal = await request.app.state.oidc_authenticator.authenticate(
            credentials.credentials
        )
    except AuthenticationNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Identity provider is not configured.") from exc
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    try:
        await _enforce_local_user_status(
            getattr(request.app.state, "session_factory", None), principal
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Tenant identity status could not be verified.",
        ) from exc
    return principal


def require_platform_owner(
    principal: PrincipalContext = Depends(require_principal),
) -> PrincipalContext:
    # Bootstrap Platform Owner authority is sourced only from verified OIDC claims.
    # Local tenant roles cannot promote a caller into Platform Owner.
    if principal.principal_type != "administrator" and "platform-owner" not in principal.roles:
        raise HTTPException(status_code=403, detail="Platform Owner role is required.")
    return principal
