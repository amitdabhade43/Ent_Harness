"""Versioned tool contracts used by every integration transport."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ToolContract(BaseModel):
    """Admin-registered description of one executable integration operation."""

    model_config = ConfigDict(frozen=True)

    tool_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{2,127}$")
    version: str
    description: str
    integration_id: str
    operation_id: str
    risk: Literal["read", "low", "medium", "high", "destructive"]
    permission: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    resource_scope_required: bool = False
    resource_ref_field: str | None = None
    idempotency: Literal["safe", "keyed", "reconcile_before_retry", "never_retry"] = "never_retry"
    verification_tool_id: str | None = None
    timeout_seconds: int = Field(default=30, ge=1, le=3600)
    enabled: bool = False
    credential_ref: str | None = None
