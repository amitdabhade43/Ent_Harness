"""Least-privilege, bounded delegation grants."""

from pydantic import BaseModel, ConfigDict, Field


class DelegationDenied(PermissionError):
    pass


class DelegationGrant(BaseModel):
    model_config = ConfigDict(frozen=True)

    grant_id: str = Field(min_length=1)
    parent_grant_id: str | None = None
    task_id: str
    tenant_id: str
    principal_id: str
    specialist_id: str
    allowed_tool_ids: tuple[str, ...] = ()
    allowed_resource_refs: tuple[str, ...] = ()
    expires_at_epoch: int = Field(gt=0)
    max_tool_calls: int = Field(ge=1, le=500)
    depth: int = Field(default=0, ge=0, le=3)


class DelegationGuard:
    """Validate each specialist call and derive strictly narrower child grants."""

    def validate_invocation(
        self,
        grant: DelegationGrant,
        *,
        tool_id: str,
        resource_ref: str | None,
        invocation_count: int,
        now_epoch: int,
    ) -> None:
        if now_epoch >= grant.expires_at_epoch:
            raise DelegationDenied("Delegation grant has expired.")
        if invocation_count >= grant.max_tool_calls:
            raise DelegationDenied("Delegation tool-call budget is exhausted.")
        if tool_id not in grant.allowed_tool_ids:
            raise DelegationDenied("Tool is outside the specialist delegation grant.")
        if resource_ref is not None and resource_ref not in grant.allowed_resource_refs:
            raise DelegationDenied("Resource is outside the specialist delegation grant.")

    def derive_subgrant(
        self,
        parent: DelegationGrant,
        *,
        grant_id: str,
        specialist_id: str,
        requested_tool_ids: tuple[str, ...],
        requested_resource_refs: tuple[str, ...],
        expires_at_epoch: int,
        max_tool_calls: int,
    ) -> DelegationGrant:
        if parent.depth >= 3:
            raise DelegationDenied("Maximum delegation depth reached.")
        if not set(requested_tool_ids).issubset(parent.allowed_tool_ids):
            raise DelegationDenied("A child cannot receive tools absent from its parent grant.")
        if not set(requested_resource_refs).issubset(parent.allowed_resource_refs):
            raise DelegationDenied("A child cannot receive resources absent from its parent grant.")
        if expires_at_epoch > parent.expires_at_epoch:
            raise DelegationDenied("A child grant cannot outlive its parent.")
        if max_tool_calls > parent.max_tool_calls:
            raise DelegationDenied("A child grant cannot exceed its parent's call budget.")
        if max_tool_calls < 1:
            raise DelegationDenied("A child grant must have a positive call budget.")
        return DelegationGrant(
            grant_id=grant_id,
            parent_grant_id=parent.grant_id,
            task_id=parent.task_id,
            tenant_id=parent.tenant_id,
            principal_id=parent.principal_id,
            specialist_id=specialist_id,
            allowed_tool_ids=requested_tool_ids,
            allowed_resource_refs=requested_resource_refs,
            expires_at_epoch=expires_at_epoch,
            max_tool_calls=max_tool_calls,
            depth=parent.depth + 1,
        )
