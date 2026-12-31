"""Initial authenticated administration endpoints."""

from fastapi import APIRouter, Depends

from harness.api.auth import require_platform_owner
from harness.security.models import PrincipalContext

router = APIRouter(prefix="/admin", tags=["administration"])


@router.get("/whoami")
async def whoami(
    principal: PrincipalContext = Depends(require_platform_owner),
) -> dict:
    """Expose the verified administrator context without token or credential material."""

    return {
        "principal_id": principal.principal_id,
        "tenant_id": principal.tenant_id,
        "principal_type": principal.principal_type,
        "roles": list(principal.roles),
        "session_id": principal.session_id,
        "authenticated": principal.authenticated,
    }


@router.get("/capabilities")
async def capabilities(
    principal: PrincipalContext = Depends(require_platform_owner),
) -> dict:
    """Describe implemented control-plane capabilities without inventing live system data."""

    return {
        "principal_id": principal.principal_id,
        "capabilities": {
            "oidc_token_validation": "implemented",
            "authorization_gateway": "implemented",
            "tool_registry": "in_process_only",
            "connector_registry": "in_process_only",
            "approval_service": "service_layer_only",
            "execution_service": "service_layer_only",
            "audit_service": "service_layer_only",
            "compliance_service": "service_layer_only",
            "admin_crud_apis": "not_implemented",
            "admin_ui_data_binding": "not_implemented",
            "secret_manager": "provider_interface_only",
        },
    }
