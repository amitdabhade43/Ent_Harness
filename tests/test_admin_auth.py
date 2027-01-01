from fastapi.testclient import TestClient

from harness.main import Settings, create_app
from harness.security.models import PrincipalContext


class FakeAuthenticator:
    def __init__(self, principal):
        self.principal = principal

    async def authenticate(self, token):
        if token != "valid-test-token":
            from harness.security.oidc import AuthenticationError
            raise AuthenticationError("Bearer token validation failed.")
        return self.principal


def test_admin_requires_bearer_token():
    app = create_app(
        Settings(app_env="test", database_url=""),
        oidc_authenticator=FakeAuthenticator(None),
    )
    response = TestClient(app).get("/api/v1/admin/whoami")
    assert response.status_code == 401


def test_admin_rejects_non_owner_role():
    principal = PrincipalContext(
        principal_id="tech-1", tenant_id="tenant-a",
        principal_type="technician", roles=("helpdesk",), authenticated=True,
    )
    app = create_app(Settings(app_env="test", database_url=""), oidc_authenticator=FakeAuthenticator(principal))
    response = TestClient(app).get(
        "/api/v1/admin/whoami", headers={"Authorization": "Bearer valid-test-token"}
    )
    assert response.status_code == 403


def test_owner_api_returns_only_verified_context_and_capability_status():
    principal = PrincipalContext(
        principal_id="owner-1", tenant_id="tenant-a",
        principal_type="administrator", roles=("platform-owner",), session_id="sid-1",
        authenticated=True,
    )
    app = create_app(Settings(app_env="test", database_url=""), oidc_authenticator=FakeAuthenticator(principal))
    client = TestClient(app)
    headers = {"Authorization": "Bearer valid-test-token"}
    whoami = client.get("/api/v1/admin/whoami", headers=headers)
    capabilities = client.get("/api/v1/admin/capabilities", headers=headers)

    assert whoami.status_code == 200
    assert whoami.json()["principal_id"] == "owner-1"
    assert "token" not in whoami.text.lower()
    # A capability read requires the database-backed control plane.
    assert capabilities.status_code == 503


def test_security_headers_are_present():
    response = TestClient(create_app(Settings(app_env="test", database_url=""))).get("/health/live")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Cache-Control"] == "no-store"


def test_locally_assigned_platform_owner_role_cannot_promote_technician():
    from harness.api.auth import require_platform_owner
    from fastapi import HTTPException
    principal = PrincipalContext(
        principal_id="tech-2", tenant_id="tenant-a",
        principal_type="technician", roles=("platform-owner",),
        identity_provider_roles=("helpdesk",), authenticated=True,
    )
    try:
        require_platform_owner(principal)
    except HTTPException as exc:
        assert exc.status_code == 403
    else:
        raise AssertionError("A locally assigned Platform Owner role must not grant IdP authority.")
