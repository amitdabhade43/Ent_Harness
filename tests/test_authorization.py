from harness.security.authorization import AuthorizationGateway
from harness.security.models import AuthorizationPolicy, PrincipalContext, ToolAuthorizationRequest


def principal(**overrides):
    data = {
        "principal_id": "tech-1",
        "tenant_id": "tenant-a",
        "principal_type": "technician",
        "roles": ("helpdesk",),
        "session_id": "session-1",
        "authenticated": True,
    }
    data.update(overrides)
    return PrincipalContext(**data)


def request(**overrides):
    data = {
        "tool_id": "ninjaone.device.read",
        "permission": "device:read",
        "tenant_id": "tenant-a",
        "risk": "read",
        "resource_ref": "device-1",
        "resource_scope_required": True,
    }
    data.update(overrides)
    return ToolAuthorizationRequest(**data)


def policy(**overrides):
    data = {
        "version": "test-v1",
        "role_permissions": {"helpdesk": ("device:read",)},
        "resource_scopes_by_role": {"helpdesk": ("device-1",)},
    }
    data.update(overrides)
    return AuthorizationPolicy(**data)


def test_allowed_operation_requires_permission_and_scope() -> None:
    decision = AuthorizationGateway().authorize(principal(), request(), policy())
    assert decision.effect == "ALLOW"
    assert decision.reason_code == "PERMISSION_GRANTED"


def test_unauthenticated_identity_is_denied() -> None:
    decision = AuthorizationGateway().authorize(
        principal(authenticated=False), request(), policy()
    )
    assert decision.effect == "DENY"
    assert decision.reason_code == "IDENTITY_NOT_AUTHENTICATED"


def test_tenant_mismatch_is_denied() -> None:
    decision = AuthorizationGateway().authorize(
        principal(), request(tenant_id="tenant-b"), policy()
    )
    assert decision.reason_code == "TENANT_SCOPE_MISMATCH"


def test_missing_permission_is_denied() -> None:
    decision = AuthorizationGateway().authorize(
        principal(), request(permission="device:write"), policy()
    )
    assert decision.reason_code == "PERMISSION_NOT_GRANTED"


def test_resource_scope_is_exact_and_fail_closed() -> None:
    decision = AuthorizationGateway().authorize(
        principal(), request(resource_ref="device-2"), policy()
    )
    assert decision.reason_code == "RESOURCE_OUT_OF_SCOPE"


def test_explicit_deny_overrides_role_grant() -> None:
    decision = AuthorizationGateway().authorize(
        principal(),
        request(),
        policy(denied_permissions_by_role={"helpdesk": ("device:read",)}),
    )
    assert decision.reason_code == "EXPLICIT_DENY"


def test_high_risk_grant_requires_approval_not_execution() -> None:
    decision = AuthorizationGateway().authorize(
        principal(),
        request(risk="high"),
        policy(),
    )
    assert decision.effect == "REQUIRE_APPROVAL"
    assert decision.approval_required is True


def test_missing_resource_reference_is_denied() -> None:
    decision = AuthorizationGateway().authorize(
        principal(), request(resource_ref=None), policy()
    )
    assert decision.reason_code == "RESOURCE_REFERENCE_REQUIRED"


def test_effective_access_explains_grants_and_denials() -> None:
    access = AuthorizationGateway().effective_access(
        principal(),
        policy(denied_permissions_by_role={"helpdesk": ("device:write",)}),
    )
    assert access.permissions == ("device:read",)
    assert access.denied_permissions == ("device:write",)
    assert access.scoped_resources == ("device-1",)
