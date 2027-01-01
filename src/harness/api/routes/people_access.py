"""Tenant-safe NinjaOne people lookup and approved end-user access APIs."""
import re
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from harness.api.auth import require_principal
from harness.specialists.workspace import validate_task_id
from harness.approvals.service import ApprovalNotFound, ApprovalMismatch, ApprovalExpired
from harness.execution.coordinator import ExecutionCoordinator
from harness.execution.repository import ExecutionAlreadyStarted, IdempotencyConflict
from harness.integrations.ninjaone.people_access import (
    AccessAlreadyGranted,
    CrossOrganizationAcknowledgementRequired,
    PeopleAccessError,
    PeopleInventoryIncomplete,
    PeopleOperationUnavailable,
    NinjaOnePeopleAccessService,
)
from harness.persistence.models import AdminIntegrationRow
from harness.security.models import PrincipalContext
from harness.tools.gateway import ToolAccessDenied, ToolApprovalRequired, ToolInputInvalid

router = APIRouter(prefix="/people/ninjaone", tags=["ninjaone-people-access"])
APPROVER_ROLES = ("it-admin", "security-admin", "platform-owner")


class DeviceAccessRequest(BaseModel):
    @field_validator("end_user_email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        normalized = value.strip().casefold()
        if not re.fullmatch(r"[^<>\s@]+@[^<>\s@]+\.[^<>\s@]+", normalized):
            raise ValueError("An exact end-user email address from the People search result is required.")
        return normalized

    model_config = ConfigDict(extra="forbid", frozen=True)

    end_user_id: StrictInt = Field(gt=0)
    end_user_email: str = Field(min_length=3, max_length=320)
    task_id: str | None = Field(default=None, max_length=128)
    device_ids: list[StrictInt] = Field(min_length=1, max_length=100)
    acknowledge_cross_organization: bool = False

    @field_validator("task_id")
    @classmethod
    def validate_task_identifier(cls, value: str | None) -> str | None:
        return validate_task_id(value) if value is not None else None

    @field_validator("device_ids")
    @classmethod
    def validate_device_ids(cls, values: list[int]) -> list[int]:
        if any(isinstance(value, bool) or value <= 0 for value in values):
            raise ValueError("Device IDs must be positive integers.")
        if len(values) != len(set(values)):
            raise ValueError("Device IDs must be unique.")
        return values


class DeviceAccessExecuteRequest(BaseModel):
    @field_validator("end_user_email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        normalized = value.strip().casefold()
        if not re.fullmatch(r"[^<>\s@]+@[^<>\s@]+\.[^<>\s@]+", normalized):
            raise ValueError("The approved end-user email must be exact and valid.")
        return normalized

    model_config = ConfigDict(extra="forbid", frozen=True)

    end_user_id: StrictInt = Field(gt=0)
    end_user_email: str = Field(min_length=3, max_length=320)
    task_id: str | None = Field(default=None, max_length=128)
    add_device_ids: list[StrictInt] = Field(min_length=1, max_length=100)
    acknowledge_cross_organization: bool
    approval_id: str = Field(min_length=36, max_length=36, pattern=r"^[0-9a-fA-F-]{36}$")
    action_id: str = Field(min_length=36, max_length=36, pattern=r"^[0-9a-fA-F-]{36}$")
    idempotency_key: str = Field(min_length=36, max_length=36, pattern=r"^[0-9a-fA-F-]{36}$")

    @field_validator("task_id")
    @classmethod
    def validate_task_identifier(cls, value: str | None) -> str | None:
        return validate_task_id(value) if value is not None else None

    @field_validator("add_device_ids")
    @classmethod
    def validate_device_ids(cls, values: list[int]) -> list[int]:
        if any(isinstance(value, bool) or value <= 0 for value in values):
            raise ValueError("Device IDs must be positive integers.")
        if len(values) != len(set(values)):
            raise ValueError("Device IDs must be unique.")
        return values


def _service(request: Request) -> NinjaOnePeopleAccessService:
    service = getattr(request.app.state, "ninjaone_people_access", None)
    if service is None:
        raise HTTPException(status_code=503, detail="NinjaOne People and Access runtime is not configured.")
    return service


def _coordinator(request: Request) -> ExecutionCoordinator:
    service = getattr(request.app.state, "automation_execution_coordinator", None)
    if service is None:
        raise HTTPException(status_code=503, detail="Approved NinjaOne execution coordinator is not configured.")
    return service


def _require_technician(principal: PrincipalContext) -> None:
    if principal.principal_type != "technician" or not principal.session_id:
        raise HTTPException(status_code=403, detail="A signed-in technician browser session is required.")


async def _require_delegated_connection(request: Request, principal: PrincipalContext) -> None:
    async with request.app.state.session_factory() as session:
        integration = await session.get(AdminIntegrationRow, {
            "tenant_id": principal.tenant_id, "integration_id": "ninjaone",
        })
    if (
        integration is None or not integration.enabled
        or integration.vendor.lower() != "ninjaone"
        or integration.auth_mode != "delegated"
    ):
        raise HTTPException(
            status_code=403,
            detail="This access change requires an enabled NinjaOne integration using technician-delegated OAuth.",
        )
    oauth = getattr(request.app.state, "ninjaone_oauth", None)
    if oauth is None:
        raise HTTPException(status_code=503, detail="NinjaOne delegated OAuth is not configured.")
    try:
        status = await oauth.status(principal=principal, integration_id="ninjaone")
    except Exception as exc:
        raise HTTPException(status_code=403, detail="Technician NinjaOne delegated session could not be verified.") from exc
    if not status.get("connected"):
        raise HTTPException(status_code=409, detail="Connect NinjaOne for this browser session before continuing.")


def _translate_people_error(exc: Exception) -> None:
    if isinstance(exc, PermissionError):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, (PeopleInventoryIncomplete, PeopleOperationUnavailable)):
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if isinstance(exc, CrossOrganizationAcknowledgementRequired):
        raise HTTPException(
            status_code=409,
            detail={
                "message": str(exc),
                "user_organization_id": exc.user_organization,
                "device_organization_ids": exc.device_organizations,
                "acknowledgement_required": True,
                "no_approval_created": True,
            },
        ) from exc
    if isinstance(exc, AccessAlreadyGranted):
        raise HTTPException(
            status_code=409,
            detail={
                "message": str(exc),
                "already_accessible_device_ids": exc.device_ids,
                "no_approval_created": True,
            },
        ) from exc
    if isinstance(exc, PeopleAccessError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


@router.get("/search")
async def search_people(
    request: Request,
    q: str = Query(min_length=2, max_length=256),
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    try:
        return await _service(request).search_people(principal=principal, query=q)
    except Exception as exc:
        _translate_people_error(exc)


@router.get("/end-users/{end_user_id}/accessible-devices")
async def list_end_user_accessible_devices(
    end_user_id: int,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    try:
        return await _service(request).accessible_devices(
            principal=principal, end_user_id=end_user_id,
        )
    except Exception as exc:
        _translate_people_error(exc)


@router.post("/end-user-device-access/requests", status_code=201)
async def prepare_end_user_device_access(
    body: DeviceAccessRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _require_technician(principal)
    await _require_delegated_connection(request, principal)
    try:
        prepared = await _service(request).prepare_device_access_request(
            principal=principal,
            end_user_id=body.end_user_id,
            end_user_email=body.end_user_email,
            device_ids=body.device_ids,
            acknowledge_cross_organization=body.acknowledge_cross_organization,
            approvals=request.app.state.automation_approvals,
        )
        if body.task_id and request.app.state.task_event_service is not None:
            await request.app.state.task_event_service.append_event(
                tenant_id=principal.tenant_id,
                principal_id=principal.principal_id,
                task_id=body.task_id,
                event_type="CUSTOM",
                payload={
                    "name": "harness.approval.required",
                    "value": {
                        "approvalId": prepared["approval_id"],
                        "actionId": prepared["action_id"],
                        "status": prepared["status"],
                        "actionSummary": prepared["action_summary"],
                        "requiredApproverRoles": prepared["required_approver_roles"],
                        "expiresAtEpoch": prepared["expires_at_epoch"],
                        "submissionPerformed": False,
                    },
                },
            )
        return prepared
    except Exception as exc:
        _translate_people_error(exc)


@router.post("/end-user-device-access/execute")
async def execute_approved_end_user_device_access(
    body: DeviceAccessExecuteRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _require_technician(principal)
    await _require_delegated_connection(request, principal)
    people = _service(request)
    # Revalidation is completed before entering the execution coordinator. A
    # preflight failure therefore means no PATCH was submitted and can be reported
    # separately from an unknown outcome after the network boundary.
    try:
        await people.revalidate_device_access_request(
            principal=principal,
            end_user_id=body.end_user_id,
            end_user_email=body.end_user_email,
            device_ids=body.add_device_ids,
            acknowledge_cross_organization=body.acknowledge_cross_organization,
        )
    except Exception as exc:
        _translate_people_error(exc)

    try:
        outcome = await _coordinator(request).execute(
            principal=principal,
            policy=None,
            tool_id="ninjaone.end_user.device_access.add",
            payload={
                "end_user_id": body.end_user_id,
                "end_user_email": body.end_user_email,
                "add_device_ids": body.add_device_ids,
                "acknowledge_cross_organization": body.acknowledge_cross_organization,
            },
            trace_id=str(uuid4()),
            action_id=body.action_id,
            idempotency_key=body.idempotency_key,
            approval_id=body.approval_id,
        )
        if body.task_id and request.app.state.task_event_service is not None:
            verification = outcome.get("verification", {}) if isinstance(outcome, dict) else {}
            await request.app.state.task_event_service.append_event(
                tenant_id=principal.tenant_id,
                principal_id=principal.principal_id,
                task_id=body.task_id,
                event_type="CUSTOM",
                payload={
                    "name": "harness.approval.execution",
                    "value": {
                        "approvalId": body.approval_id,
                        "actionId": body.action_id,
                        "status": outcome.get("status", "unknown"),
                        "verified": verification.get("verified") is True if isinstance(verification, dict) else False,
                        "summary": verification.get("summary", "Execution outcome recorded.") if isinstance(verification, dict) else "Execution outcome recorded.",
                    },
                },
            )
        return outcome
    except ApprovalNotFound as exc:
        raise HTTPException(status_code=404, detail="Approved access request was not found.") from exc
    except (
        ApprovalMismatch, ApprovalExpired, ExecutionAlreadyStarted, IdempotencyConflict,
    ) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ToolAccessDenied, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ToolApprovalRequired as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ToolInputInvalid as exc:
        raise HTTPException(status_code=422, detail="The approved access envelope no longer matches the registered tool contract.") from exc
    except Exception as exc:
        # This includes readback failure after an accepted PATCH. Never instruct the
        # caller to retry; the status is unknown until a fresh end-user readback.
        raise HTTPException(
            status_code=502,
            detail="The access request failed or readback could not confirm the outcome. Do not retry automatically; reconcile accessibleDeviceIds first.",
        ) from exc
