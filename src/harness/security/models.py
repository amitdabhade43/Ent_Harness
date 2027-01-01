"""Typed models for authorization decisions and policy inputs."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


RiskLevel = Literal["read", "low", "medium", "high", "destructive"]
DecisionEffect = Literal["ALLOW", "DENY", "REQUIRE_APPROVAL"]


class PrincipalContext(BaseModel):
    """Identity assertions derived from a trusted authentication layer."""

    model_config = ConfigDict(frozen=True)

    principal_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    principal_type: Literal["technician", "service_principal", "administrator", "system"]
    roles: tuple[str, ...] = ()
    # Immutable roles derived directly from verified IdP claims, before local role merging.
    identity_provider_roles: tuple[str, ...] = ()
    session_id: str | None = None
    delegated_identity_id: str | None = None
    authenticated: bool = False


class ToolAuthorizationRequest(BaseModel):
    """A normalized tool request; fields must be derived/validated by the gateway."""

    model_config = ConfigDict(frozen=True)

    tool_id: str = Field(min_length=1)
    permission: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    risk: RiskLevel
    resource_ref: str | None = None
    resource_scope_required: bool = False


class AuthorizationPolicy(BaseModel):
    """Versioned policy snapshot loaded by a trusted policy repository."""

    model_config = ConfigDict(frozen=True)

    version: str = Field(min_length=1)
    role_permissions: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    direct_permissions_by_principal: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    denied_permissions_by_principal: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    denied_permissions_by_role: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    resource_scopes_by_principal: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    resource_scopes_by_role: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    approval_required_permissions: tuple[str, ...] = ()
    approval_required_risks: tuple[RiskLevel, ...] = ("high", "destructive")


class AuthorizationDecision(BaseModel):
    """Auditable result of one policy evaluation."""

    model_config = ConfigDict(frozen=True)

    effect: DecisionEffect
    reason_code: str
    reason: str
    policy_version: str
    required_permission: str
    resource_ref: str | None = None
    approval_required: bool = False


class EffectiveAccess(BaseModel):
    """Explainable permission summary for administration and access reviews."""

    principal_id: str
    tenant_id: str
    roles: tuple[str, ...]
    permissions: tuple[str, ...]
    denied_permissions: tuple[str, ...]
    scoped_resources: tuple[str, ...]
    policy_version: str
