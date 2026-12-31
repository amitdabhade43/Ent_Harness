"""Technician script-submission workspace and exact-action approval APIs."""

from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from harness.api.auth import require_principal
from harness.approvals.service import (
    ApprovalExpired,
    ApprovalMismatch,
    ApprovalNotAuthorized,
    ApprovalNotFound,
    ApprovalService,
)
from harness.execution.coordinator import ExecutionCoordinator
from harness.execution.repository import ExecutionAlreadyStarted, IdempotencyConflict
from harness.integrations.ninjaone.adapter import normalize_run_as_options
from harness.persistence.models import AdminIntegrationRow
from harness.security.models import PrincipalContext
from harness.tools.gateway import ToolAccessDenied, ToolApprovalRequired, ToolInputInvalid

router = APIRouter(prefix="/automation", tags=["approved-automation"])

APPROVER_ROLES = ("it-admin", "security-admin", "platform-owner")
SCRIPT_TOOL_ID = "ninjaone.automation.script.run"
SCRIPT_OPTIONS_TOOL_ID = "ninjaone.device.scripting_options"
DEVICES_TOOL_ID = "ninjaone.devices.list"


class ScriptRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    device_id: int = Field(gt=0)
    script_id: int = Field(gt=0)
    run_as: str = Field(min_length=1, max_length=256)


class ApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    decision: Literal["approved", "rejected"]
    reason: str | None = Field(default=None, max_length=1000)


class ScriptRunExecuteRequest(ScriptRunRequest):
    approval_id: str = Field(min_length=36, max_length=36)
    action_id: str = Field(min_length=36, max_length=36)
    idempotency_key: str = Field(min_length=36, max_length=36)


def _services(request: Request) -> tuple[Any, ApprovalService, Any, ExecutionCoordinator]:
    gateway = getattr(request.app.state, "ninjaone_tool_gateway", None)
    approvals = getattr(request.app.state, "automation_approvals", None)
    approval_repository = getattr(request.app.state, "automation_approval_repository", None)
    coordinator = getattr(request.app.state, "automation_execution_coordinator", None)
    if not all((gateway, approvals, approval_repository, coordinator)):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Approved automation runtime is not configured.",
        )
    return gateway, approvals, approval_repository, coordinator


def _require_technician(principal: PrincipalContext) -> None:
    if principal.principal_type != "technician" or not principal.session_id:
        raise HTTPException(
            status_code=403,
            detail="A signed-in technician browser session is required for NinjaOne automation.",
        )


async def _require_delegated_integration(request: Request, principal: PrincipalContext) -> None:
    async with request.app.state.session_factory() as session:
        row = await session.get(AdminIntegrationRow, {
            "tenant_id": principal.tenant_id,
            "integration_id": "ninjaone",
        })
    if row is None or not row.enabled or row.vendor.lower() != "ninjaone":
        raise HTTPException(status_code=503, detail="NinjaOne integration is not enabled for this tenant.")
    if row.auth_mode != "delegated":
        raise HTTPException(
            status_code=403,
            detail="Script submission requires NinjaOne technician-delegated OAuth; M2M is not permitted.",
        )


async def _require_connected(request: Request, principal: PrincipalContext) -> None:
    service = getattr(request.app.state, "ninjaone_oauth", None)
    if service is None:
        raise HTTPException(status_code=503, detail="NinjaOne OAuth is not configured.")
    try:
        connection = await service.status(principal=principal, integration_id="ninjaone")
    except Exception as exc:
        raise HTTPException(status_code=403, detail="Technician NinjaOne session could not be verified.") from exc
    if not connection.get("connected"):
        raise HTTPException(status_code=409, detail="Connect NinjaOne for this browser session before continuing.")


def _translate_tool_error(exc: Exception) -> None:
    if isinstance(exc, ToolAccessDenied):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, ToolApprovalRequired):
        raise HTTPException(status_code=409, detail="The requested read operation is not allowed without approval.") from exc
    if isinstance(exc, ToolInputInvalid):
        raise HTTPException(status_code=422, detail="The request does not match the registered tool contract.") from exc
    raise HTTPException(status_code=502, detail="NinjaOne operation failed; no completion is being reported.") from exc


def _approval_dict(envelope) -> dict[str, Any]:
    return {
        "approval_id": envelope.approval_id,
        "tenant_id": envelope.tenant_id,
        "requester_id": envelope.requester_id,
        "action_id": envelope.action_id,
        "tool_id": envelope.tool_id,
        "operation_id": envelope.operation_id,
        "resource_ref": envelope.resource_ref,
        "action_summary": envelope.action_summary,
        "required_approver_roles": list(envelope.required_approver_roles),
        "expires_at_epoch": envelope.expires_at_epoch,
        "status": envelope.status,
        "approver_id": envelope.approver_id,
        "decision_at_epoch": envelope.decision_at_epoch,
        "decision_reason": envelope.decision_reason,
    }


@router.get("/whoami")
async def automation_identity(
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    return {
        "principal_id": principal.principal_id,
        "tenant_id": principal.tenant_id,
        "principal_type": principal.principal_type,
        "roles": list(principal.roles),
        "session_id": principal.session_id,
        "authenticated": principal.authenticated,
    }


@router.get("/ninjaone/connection")
async def ninjaone_connection(
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _require_technician(principal)
    service = getattr(request.app.state, "ninjaone_oauth", None)
    if service is None:
        raise HTTPException(status_code=503, detail="NinjaOne OAuth is not configured.")
    try:
        return await service.status(principal=principal, integration_id="ninjaone")
    except Exception as exc:
        raise HTTPException(status_code=403, detail="NinjaOne connection status is unavailable.") from exc


@router.get("/ninjaone/devices")
async def list_ninjaone_devices(
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    gateway, _, _, _ = _services(request)
    payload = {"page_size": 200}
    try:
        resolved, policy, _contract, decision = await gateway.evaluate_runtime(
            principal=principal, tool_id=DEVICES_TOOL_ID, payload=payload
        )
        if decision.effect != "ALLOW":
            raise HTTPException(status_code=403, detail="Device inventory access is not allowed by current policy.")
        outcome = await gateway.invoke(
            principal=resolved, policy=policy, tool_id=DEVICES_TOOL_ID,
            payload=payload, trace_id=str(uuid4()), action_id=str(uuid4()),
        )
        items = outcome.get("result", {}).get("items", [])
        return {"items": items if isinstance(items, list) else []}
    except HTTPException:
        raise
    except Exception as exc:
        _translate_tool_error(exc)


@router.get("/ninjaone/devices/{device_id}/scripting-options")
async def get_device_scripting_options(
    device_id: int,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    if device_id <= 0:
        raise HTTPException(status_code=422, detail="device_id must be positive.")
    gateway, _, _, _ = _services(request)
    payload = {"device_id": device_id}
    try:
        resolved, policy, _contract, decision = await gateway.evaluate_runtime(
            principal=principal, tool_id=SCRIPT_OPTIONS_TOOL_ID, payload=payload
        )
        if decision.effect != "ALLOW":
            raise HTTPException(status_code=403, detail="Scripting options are not allowed by current policy.")
        outcome = await gateway.invoke(
            principal=resolved, policy=policy, tool_id=SCRIPT_OPTIONS_TOOL_ID,
            payload=payload, trace_id=str(uuid4()), action_id=str(uuid4()),
        )
        raw = outcome.get("result", {})
        raw_scripts = raw.get("scripts", []) if isinstance(raw, dict) else []
        scripts = [
            {
                "id": item.get("id"),
                "uid": item.get("uid"),
                "name": item.get("name") or f"Library script {item.get('id')}",
                "language": item.get("language"),
                "description": item.get("description"),
                "architecture": item.get("architecture", []),
            }
            for item in raw_scripts
            if isinstance(item, dict)
            and item.get("type") == "SCRIPT"
            and isinstance(item.get("id"), int)
            and not isinstance(item.get("id"), bool)
            and item["id"] > 0
        ] if isinstance(raw_scripts, list) else []
        return {
            "device_id": device_id,
            "scripts": scripts,
            "categories": raw.get("categories", []) if isinstance(raw, dict) else [],
            "run_as_options": normalize_run_as_options(raw) if isinstance(raw, dict) else [],
        }
    except HTTPException:
        raise
    except Exception as exc:
        _translate_tool_error(exc)


@router.post("/ninjaone/requests", status_code=status.HTTP_201_CREATED)
async def request_ninjaone_script_run(
    body: ScriptRunRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _require_technician(principal)
    await _require_delegated_integration(request, principal)
    await _require_connected(request, principal)
    gateway, approvals, _, _ = _services(request)
    payload = body.model_dump()
    try:
        resolved, policy, contract, decision = await gateway.evaluate_runtime(
            principal=principal, tool_id=SCRIPT_TOOL_ID, payload=payload
        )
        if decision.effect == "DENY":
            raise HTTPException(status_code=403, detail="Script execution is not allowed by current tenant policy.")
        options_outcome = await gateway.invoke(
            principal=resolved, policy=policy, tool_id=SCRIPT_OPTIONS_TOOL_ID,
            payload={"device_id": body.device_id},
            trace_id=str(uuid4()), action_id=str(uuid4()),
        )
        options = options_outcome.get("result", {})
        scripts = options.get("scripts", []) if isinstance(options, dict) else []
        selected_script = next((
            item for item in scripts
            if isinstance(item, dict)
            and item.get("type") == "SCRIPT"
            and item.get("id") == body.script_id
        ), None) if isinstance(scripts, list) else None
        if selected_script is None:
            raise HTTPException(status_code=422, detail="Selected library script is no longer available for this device.")
        allowed_run_as = {item["value"] for item in normalize_run_as_options(options)}
        if body.run_as not in allowed_run_as:
            raise HTTPException(status_code=422, detail="Selected run-as option is not available for this device.")
        script_name = selected_script.get("name")
        if not isinstance(script_name, str) or not script_name.strip():
            script_name = f"Library script {body.script_id}"
        else:
            script_name = "".join(character for character in script_name.strip() if character.isprintable())[:200]
        if not body.run_as.isprintable():
            raise HTTPException(status_code=422, detail="Selected run-as value contains unsupported characters.")
        summary = (
            f"Submit NinjaOne library script '{script_name}' (ID {body.script_id}) "
            f"to device {body.device_id} using run-as '{body.run_as}'. "
            "No script text or custom parameters are included."
        )
        action_id = str(uuid4())
        pending = await approvals.create(
            requester=resolved,
            contract=contract,
            payload=payload,
            action_id=action_id,
            policy_version=decision.policy_version,
            action_summary=summary,
            required_approver_roles=APPROVER_ROLES,
        )
        return {
            "approval_id": pending.approval_id,
            "action_id": action_id,
            "idempotency_key": str(uuid4()),
            "status": pending.status,
            "expires_at_epoch": pending.expires_at_epoch,
            "action_summary": summary,
            "required_approver_roles": list(APPROVER_ROLES),
        }
    except HTTPException:
        raise
    except Exception as exc:
        _translate_tool_error(exc)


@router.get("/approvals/pending")
async def list_pending_automation_approvals(
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    if not set(principal.roles).intersection(APPROVER_ROLES):
        raise HTTPException(status_code=403, detail="An approved automation approver role is required.")
    _, _, repository, _ = _services(request)
    items = await repository.list_for_tenant(tenant_id=principal.tenant_id, status="pending", limit=100)
    return {"items": [_approval_dict(item) for item in items]}


@router.post("/approvals/{approval_id}/decision")
async def decide_automation_approval(
    approval_id: str,
    body: ApprovalDecisionRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    if not set(principal.roles).intersection(APPROVER_ROLES):
        raise HTTPException(status_code=403, detail="An approved automation approver role is required.")
    _, approvals, _, _ = _services(request)
    try:
        envelope = await approvals.decide(
            approval_id=approval_id,
            approver=principal,
            decision=body.decision,
            reason=body.reason,
        )
        return _approval_dict(envelope)
    except ApprovalNotFound as exc:
        raise HTTPException(status_code=404, detail="Approval was not found in this tenant.") from exc
    except ApprovalNotAuthorized as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ApprovalMismatch, ApprovalExpired) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/requests/{approval_id}")
async def get_automation_request_status(
    approval_id: str,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _, _, repository, _ = _services(request)
    try:
        envelope = await repository.get(approval_id)
    except ApprovalNotFound as exc:
        raise HTTPException(status_code=404, detail="Approval was not found.") from exc
    if envelope.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="Approval was not found.")
    if envelope.requester_id != principal.principal_id and not set(principal.roles).intersection(APPROVER_ROLES):
        raise HTTPException(status_code=403, detail="This request is not visible to the current principal.")
    return _approval_dict(envelope)


@router.post("/ninjaone/execute")
async def execute_approved_ninjaone_script(
    body: ScriptRunExecuteRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _require_technician(principal)
    await _require_delegated_integration(request, principal)
    await _require_connected(request, principal)
    _, _, _, coordinator = _services(request)
    try:
        return await coordinator.execute_submission(
            principal=principal,
            policy=None,
            payload={
                "device_id": body.device_id,
                "script_id": body.script_id,
                "run_as": body.run_as,
            },
            trace_id=str(uuid4()),
            action_id=body.action_id,
            idempotency_key=body.idempotency_key,
            approval_id=body.approval_id,
        )
    except ApprovalNotFound as exc:
        raise HTTPException(status_code=404, detail="Approved action was not found.") from exc
    except ApprovalNotAuthorized as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ApprovalMismatch, ApprovalExpired, ExecutionAlreadyStarted, IdempotencyConflict) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ToolAccessDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ToolApprovalRequired as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="NinjaOne submission failed or is in an unknown state; do not retry automatically.") from exc
