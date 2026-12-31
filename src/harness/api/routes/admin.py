"""Authenticated, tenant-scoped Platform Owner administration API."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from harness.admin.schemas import (
    IntegrationCreate,
    IntegrationPatch,
    ModelProviderUpsert,
    PermissionGrantList,
    PolicyCreate,
    ResourceScopeList,
    RoleAssignmentList,
    RoleCreate,
    RolePatch,
    SettingUpsert,
    SpecialistUpsert,
    ToolCreate,
    ToolPatch,
    UserCreate,
    UserPatch,
    UserPermissionGrantList,
)
from harness.admin.service import (
    AdminConflict,
    AdminControlPlane,
    AdminNotFound,
    AdminValidationError,
)
from harness.api.auth import require_platform_owner
from harness.security.models import PrincipalContext

router = APIRouter(prefix="/admin", tags=["administration"])


def _translate_error(exc: Exception) -> None:
    if isinstance(exc, AdminNotFound):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, AdminConflict):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, AdminValidationError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


async def get_admin_control_plane(
    request: Request,
    principal: PrincipalContext = Depends(require_platform_owner),
) -> AdminControlPlane:
    sessions = getattr(request.app.state, "session_factory", None)
    if sessions is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="DATABASE_URL must be configured before using administration APIs.",
        )
    service = AdminControlPlane(sessions, principal)
    await service.ensure_seed_data()
    return service


async def _run(awaitable):
    try:
        return await awaitable
    except (AdminNotFound, AdminConflict, AdminValidationError) as exc:
        _translate_error(exc)


@router.get("/whoami")
async def whoami(
    principal: PrincipalContext = Depends(require_platform_owner),
) -> dict[str, Any]:
    return {
        "principal_id": principal.principal_id,
        "tenant_id": principal.tenant_id,
        "principal_type": principal.principal_type,
        "identity_provider_roles": list(principal.roles),
        "session_id": principal.session_id,
        "authenticated": principal.authenticated,
        "tenant_source": "validated-oidc-claim",
    }


@router.get("/capabilities")
async def capabilities(
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return {
        "tenant_id": service.tenant_id,
        "capabilities": {
            "oidc_token_validation": "implemented",
            "tenant_scoped_admin_crud": "implemented",
            "users_and_role_assignments": "database-backed",
            "role_permissions_and_resource_scopes": "database-backed",
            "tool_catalogue": "database-backed",
            "specialist_configuration": "database-backed",
            "integration_metadata": "database-backed",
            "policy_versions": "database-backed",
            "model_provider_metadata": "database-backed",
            "safe_platform_settings": "database-backed",
            "admin_mutation_audit": "same-transaction",
            "secret_material_storage": "not-supported-credential-references-only",
            "browser_oidc_login": "not-implemented",
            "connector_runtime_hot_reload": "not-implemented",
        },
    }


@router.get("/permissions")
async def list_permissions(
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> list[dict[str, str]]:
    return await service.list_permissions()


@router.get("/users")
async def list_users(
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> list[dict[str, Any]]:
    return await service.list_users()


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreate,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.create_user(body.model_dump()))


@router.patch("/users/{principal_id}")
async def update_user(
    principal_id: str,
    body: UserPatch,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.update_user(principal_id, body.model_dump(exclude_unset=True)))


@router.put("/users/{principal_id}/roles")
async def assign_user_roles(
    principal_id: str,
    body: RoleAssignmentList,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.assign_user_roles(principal_id, body.role_ids))


@router.put("/users/{principal_id}/permissions")
async def set_user_permissions(
    principal_id: str,
    body: UserPermissionGrantList,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.set_user_permissions(
        principal_id, [item.model_dump() for item in body.grants]
    ))


@router.put("/users/{principal_id}/resource-scopes")
async def set_user_scopes(
    principal_id: str,
    body: ResourceScopeList,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.set_resource_scopes("user", principal_id, body.resource_refs))


@router.get("/roles")
async def list_roles(
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> list[dict[str, Any]]:
    return await service.list_roles()


@router.post("/roles", status_code=status.HTTP_201_CREATED)
async def create_role(
    body: RoleCreate,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.create_role(body.model_dump()))


@router.patch("/roles/{role_id}")
async def update_role(
    role_id: str,
    body: RolePatch,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.update_role(role_id, body.model_dump(exclude_unset=True)))


@router.put("/roles/{role_id}/permissions")
async def set_role_permissions(
    role_id: str,
    body: PermissionGrantList,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.set_role_permissions(role_id, body.permission_ids))


@router.put("/roles/{role_id}/resource-scopes")
async def set_role_scopes(
    role_id: str,
    body: ResourceScopeList,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.set_resource_scopes("role", role_id, body.resource_refs))


@router.get("/access/effective/{principal_id}")
async def effective_access(
    principal_id: str,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.effective_access(principal_id))


@router.get("/tools")
async def list_tools(
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> list[dict[str, Any]]:
    return await service.list_tools()


@router.post("/tools", status_code=status.HTTP_201_CREATED)
async def create_tool(
    body: ToolCreate,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.create_tool(body.model_dump()))


@router.patch("/tools/{tool_id}")
async def update_tool(
    tool_id: str,
    body: ToolPatch,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.update_tool(tool_id, body.model_dump(exclude_unset=True)))


@router.get("/specialists")
async def list_specialists(
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> list[dict[str, Any]]:
    return await service.list_specialists()


@router.put("/specialists/{specialist_id}")
async def upsert_specialist(
    specialist_id: str,
    body: SpecialistUpsert,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    if specialist_id != body.specialist_id:
        raise HTTPException(status_code=422, detail="Path and body specialist_id must match.")
    return await _run(service.upsert_specialist(body.model_dump()))


@router.get("/integrations")
async def list_integrations(
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> list[dict[str, Any]]:
    return await service.list_integrations()


@router.post("/integrations", status_code=status.HTTP_201_CREATED)
async def create_integration(
    body: IntegrationCreate,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.create_integration(body.model_dump()))


@router.patch("/integrations/{integration_id}")
async def update_integration(
    integration_id: str,
    body: IntegrationPatch,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.update_integration(
        integration_id, body.model_dump(exclude_unset=True)
    ))


@router.get("/policies")
async def list_policies(
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> list[dict[str, Any]]:
    return await service.list_policies()


@router.post("/policies", status_code=status.HTTP_201_CREATED)
async def create_policy(
    body: PolicyCreate,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    data = body.model_dump()
    data["definition"] = body.definition.model_dump()
    return await _run(service.create_policy(data))


@router.post("/policies/{policy_id}/activate")
async def activate_policy(
    policy_id: str,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.activate_policy(policy_id))


@router.get("/model-providers")
async def list_model_providers(
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> list[dict[str, Any]]:
    return await service.list_model_providers()


@router.put("/model-providers/{provider_id}")
async def upsert_model_provider(
    provider_id: str,
    body: ModelProviderUpsert,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    if provider_id != body.provider_id:
        raise HTTPException(status_code=422, detail="Path and body provider_id must match.")
    return await _run(service.upsert_model_provider(body.model_dump()))


@router.get("/settings")
async def list_settings(
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> list[dict[str, Any]]:
    return await service.list_settings()


@router.put("/settings/{setting_key:path}")
async def upsert_setting(
    setting_key: str,
    body: SettingUpsert,
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await _run(service.upsert_setting(setting_key, body.value))


@router.get("/audit/events")
async def list_audit_events(
    limit: int = Query(default=100, ge=1, le=1000),
    start_epoch: int | None = Query(default=None, ge=0),
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> list[dict[str, Any]]:
    return await _run(service.list_audit_events(limit=limit, start_epoch=start_epoch))


@router.get("/audit/verify")
async def verify_audit_chain(
    service: AdminControlPlane = Depends(get_admin_control_plane),
) -> dict[str, Any]:
    return await service.verify_audit_chain()
