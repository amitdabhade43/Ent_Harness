"""Strict request models for the persistence-backed administration API."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AdminInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserCreate(AdminInput):
    principal_id: str = Field(min_length=1, max_length=256)
    display_name: str = Field(min_length=1, max_length=256)
    email: str = Field(min_length=3, max_length=320)
    status: Literal["pending", "active", "disabled"] = "pending"


class UserPatch(AdminInput):
    display_name: str | None = Field(default=None, min_length=1, max_length=256)
    email: str | None = Field(default=None, min_length=3, max_length=320)
    status: Literal["pending", "active", "disabled"] | None = None


class RoleCreate(AdminInput):
    role_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,95}$")
    display_name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=4000)


class RolePatch(AdminInput):
    display_name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    enabled: bool | None = None


class RoleAssignmentList(AdminInput):
    role_ids: list[str] = Field(default_factory=list, max_length=100)


class PermissionGrantList(AdminInput):
    permission_ids: list[str] = Field(default_factory=list, max_length=250)


class UserPermissionAssignment(AdminInput):
    permission_id: str
    effect: Literal["allow", "deny"]


class UserPermissionGrantList(AdminInput):
    grants: list[UserPermissionAssignment] = Field(default_factory=list, max_length=250)


class ResourceScopeList(AdminInput):
    resource_refs: list[str] = Field(default_factory=list, max_length=1000)

    @field_validator("resource_refs")
    @classmethod
    def unique_resource_refs(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("Resource references must be unique.")
        if any(not value.strip() for value in values):
            raise ValueError("Resource references cannot be blank.")
        return values


class ToolCreate(AdminInput):
    tool_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{2,127}$")
    version: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=4000)
    integration_id: str = Field(min_length=1, max_length=128)
    operation_id: str = Field(min_length=1, max_length=160)
    risk: Literal["read", "low", "medium", "high", "destructive"]
    permission: str = Field(min_length=1, max_length=160)
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    resource_scope_required: bool = False
    resource_ref_field: str | None = Field(default=None, max_length=128)
    idempotency: Literal["safe", "keyed", "reconcile_before_retry", "never_retry"] = "never_retry"
    verification_tool_id: str | None = Field(default=None, max_length=128)
    timeout_seconds: int = Field(default=30, ge=1, le=3600)
    enabled: bool = False


class ToolPatch(AdminInput):
    version: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, min_length=1, max_length=4000)
    risk: Literal["read", "low", "medium", "high", "destructive"] | None = None
    permission: str | None = Field(default=None, min_length=1, max_length=160)
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    resource_scope_required: bool | None = None
    resource_ref_field: str | None = Field(default=None, max_length=128)
    idempotency: Literal["safe", "keyed", "reconcile_before_retry", "never_retry"] | None = None
    verification_tool_id: str | None = Field(default=None, max_length=128)
    timeout_seconds: int | None = Field(default=None, ge=1, le=3600)
    enabled: bool | None = None


class SpecialistUpsert(AdminInput):
    specialist_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,95}$")
    display_name: str = Field(min_length=1, max_length=160)
    responsibility: str = Field(min_length=1, max_length=4000)
    execution_mode: Literal["deterministic", "deep_agent"]
    allowed_tool_ids: list[str] = Field(default_factory=list, max_length=200)
    can_delegate: bool = False
    max_delegation_depth: int = Field(default=0, ge=0, le=3)
    max_tool_calls: int = Field(default=20, ge=1, le=500)
    max_model_calls: int = Field(default=0, ge=0, le=100)
    enabled: bool = False


class IntegrationCreate(AdminInput):
    integration_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{2,127}$")
    display_name: str = Field(min_length=1, max_length=160)
    vendor: str = Field(min_length=1, max_length=96)
    product: str = Field(min_length=1, max_length=96)
    base_url: str = Field(min_length=8, max_length=1024)
    auth_mode: Literal["application", "delegated", "workload_identity", "certificate", "none"]
    credential_ref: str | None = Field(default=None, max_length=512)
    config_json: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = False


class IntegrationPatch(AdminInput):
    display_name: str | None = Field(default=None, min_length=1, max_length=160)
    base_url: str | None = Field(default=None, min_length=8, max_length=1024)
    auth_mode: Literal["application", "delegated", "workload_identity", "certificate", "none"] | None = None
    credential_ref: str | None = Field(default=None, max_length=512)
    config_json: dict[str, Any] | None = None
    enabled: bool | None = None


class PolicyDefinition(AdminInput):
    denied_permissions_by_principal: dict[str, list[str]] = Field(default_factory=dict)
    denied_permissions_by_role: dict[str, list[str]] = Field(default_factory=dict)
    resource_scopes_by_principal: dict[str, list[str]] = Field(default_factory=dict)
    resource_scopes_by_role: dict[str, list[str]] = Field(default_factory=dict)
    approval_required_permissions: list[str] = Field(default_factory=list)
    approval_required_risks: list[
        Literal["read", "low", "medium", "high", "destructive"]
    ] = Field(default_factory=lambda: ["high", "destructive"])


class PolicyCreate(AdminInput):
    policy_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,127}$")
    display_name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=4000)
    definition: PolicyDefinition


class ModelProviderUpsert(AdminInput):
    provider_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{2,127}$")
    display_name: str = Field(min_length=1, max_length=160)
    provider_type: Literal[
        "openai_compatible", "ollama", "azure_openai", "openai", "anthropic", "foundry_local"
    ]
    base_url: str = Field(min_length=8, max_length=1024)
    model_name: str = Field(min_length=1, max_length=160)
    credential_ref: str | None = Field(default=None, max_length=512)
    settings_json: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = False


class SettingUpsert(AdminInput):
    value: Any
