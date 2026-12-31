"""FastAPI authentication dependencies."""

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from harness.security.oidc import AuthenticationError, AuthenticationNotConfigured
from harness.security.models import PrincipalContext

bearer_scheme = HTTPBearer(auto_error=False)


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
        return await request.app.state.oidc_authenticator.authenticate(credentials.credentials)
    except AuthenticationNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Identity provider is not configured.") from exc
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def require_platform_owner(principal: PrincipalContext = Depends(require_principal)) -> PrincipalContext:
    if principal.principal_type != "administrator" and "platform-owner" not in principal.roles:
        raise HTTPException(status_code=403, detail="Platform Owner role is required.")
    return principal
