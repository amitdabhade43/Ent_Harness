"""FastAPI authentication and Platform Owner authorization dependencies."""

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.persistence.models import AdminRoleRow, AdminUserRoleRow, AdminUserRow
from harness.security.models import PrincipalContext
from harness.security.oidc import AuthenticationError, AuthenticationNotConfigured

bearer_scheme = HTTPBearer(auto_error=False)


async def _resolve_local_identity(
    session_factory: async_sessionmaker[AsyncSession] | None,
    principal: PrincipalContext,
) -> PrincipalContext:
    """Apply the tenant's active local mapping and enabled role assignments."""

    if session_factory is None:
        return principal
    async with session_factory() as session:
        mapping = await session.get(AdminUserRow, {
            "tenant_id": principal.tenant_id,
            "principal_id": principal.principal_id,
        })
        if mapping is None:
            return principal
        if mapping.status != "active":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This identity is not active in the tenant administration directory.",
            )
        assignments = (await session.scalars(select(AdminUserRoleRow).where(
            AdminUserRoleRow.tenant_id == principal.tenant_id,
            AdminUserRoleRow.principal_id == principal.principal_id,
        ))).all()
        role_ids = [assignment.role_id for assignment in assignments]
        enabled_roles = (await session.scalars(select(AdminRoleRow).where(
            AdminRoleRow.tenant_id == principal.tenant_id,
            AdminRoleRow.role_id.in_(role_ids) if role_ids else False,
            AdminRoleRow.enabled.is_(True),
        ))).all() if role_ids else []
    merged_roles = set(principal.roles)
    merged_roles.update(role.role_id for role in enabled_roles)
    return principal.model_copy(update={"roles": tuple(sorted(merged_roles))})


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
        return await _resolve_local_identity(
            getattr(request.app.state, "session_factory", None), principal
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Tenant identity and role status could not be verified.",
        ) from exc


def require_platform_owner(
    principal: PrincipalContext = Depends(require_principal),
) -> PrincipalContext:
    # Bootstrap Platform Owner authority is sourced only from verified OIDC claims.
    # Local tenant roles cannot promote a caller into Platform Owner.
    if principal.principal_type != "administrator" and "platform-owner" not in principal.identity_provider_roles:
        raise HTTPException(status_code=403, detail="Platform Owner role is required.")
    return principal
