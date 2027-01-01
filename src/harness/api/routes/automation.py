"""Technician script-submission workspace and exact-action approval APIs."""

import hashlib
import time
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from harness.api.auth import require_principal
from harness.approvals.service import (
    ApprovalExpired,
    ApprovalMismatch,
    ApprovalNotAuthorized,
    ApprovalNotFound,
    ApprovalService,
)
from harness.automation.script_parameters import (
    ScriptParameterError,
    find_library_script,
    validate_script_parameters,
)
from harness.execution.coordinator import ExecutionCoordinator
from harness.execution.ninjaone_activity import correlate_script_activity
from harness.execution.repository import ExecutionAlreadyStarted, IdempotencyConflict
from harness.integrations.ninjaone.adapter import normalize_run_as_options
from harness.persistence.models import (
    AdminIntegrationRow,
    AutomationScriptBatchItemRow,
    AutomationScriptBatchRow,
)
from harness.security.models import PrincipalContext
from harness.tools.gateway import ToolAccessDenied, ToolApprovalRequired, ToolInputInvalid

router = APIRouter(prefix="/automation", tags=["approved-automation"])

APPROVER_ROLES = ("it-admin", "security-admin", "platform-owner")
SCRIPT_TOOL_ID = "ninjaone.automation.script.run"
SCRIPT_OPTIONS_TOOL_ID = "ninjaone.device.scripting_options"
SCRIPT_CATALOG_TOOL_ID = "ninjaone.automation.scripts.list"
ACTIVITIES_TOOL_ID = "ninjaone.device.activities"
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


class ScriptBatchTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    device_id: int = Field(gt=0)
    run_as: str = Field(min_length=1, max_length=256)


class ScriptBatchCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    script_id: int = Field(gt=0)
    targets: list[ScriptBatchTarget] = Field(min_length=1, max_length=10)
    parameters: str | None = Field(default=None, max_length=2048)
    task_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_targets(self):
        if len({item.device_id for item in self.targets}) != len(self.targets):
            raise ValueError("A batch cannot contain the same device more than once.")
        return self


class ScriptBatchItemExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    approval_id: str = Field(min_length=36, max_length=36)
    action_id: str = Field(min_length=36, max_length=36)
    idempotency_key: str = Field(min_length=36, max_length=36)
    parameters: str | None = Field(default=None, max_length=2048)


def _parameter_hash(value: str | None) -> str:
    canonical = value or ""
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _batch_rollup(items: list[dict[str, Any]]) -> str:
    states = [str(item.get("status", "unknown")) for item in items]
    if not states:
        return "empty"
    if all(state == "completed" for state in states):
        return "completed"
    if all(state == "failed" for state in states):
        return "failed"
    if any(state == "failed" for state in states):
        return "partial_failed"
    if any(state == "unknown" for state in states):
        return "unknown"
    if any(state == "running" for state in states):
        return "running"
    if any(state == "accepted" for state in states):
        return "accepted"
    if all(state == "approved" for state in states):
        return "approved"
    if any(state == "approved" for state in states):
        return "partially_approved"
    return "pending_approval"


async def _owned_script_batch(request: Request, principal: PrincipalContext, batch_id: str):
    sessions = getattr(request.app.state, "session_factory", None)
    if sessions is None:
        raise HTTPException(status_code=503, detail="Automation batch persistence is unavailable.")
    async with sessions() as session:
        batch = await session.scalar(select(AutomationScriptBatchRow).where(
            AutomationScriptBatchRow.tenant_id == principal.tenant_id,
            AutomationScriptBatchRow.batch_id == batch_id,
        ))
        if batch is None or batch.owner_principal_id != principal.principal_id:
            raise HTTPException(status_code=404, detail="Automation batch was not found.")
        items = (await session.scalars(select(AutomationScriptBatchItemRow).where(
            AutomationScriptBatchItemRow.tenant_id == principal.tenant_id,
            AutomationScriptBatchItemRow.batch_id == batch_id,
        ).order_by(AutomationScriptBatchItemRow.created_at_epoch))).all()
        # Materialize plain values before closing the session.
        batch_data = {
            "batch_id": batch.batch_id, "tenant_id": batch.tenant_id,
            "owner_principal_id": batch.owner_principal_id,
            "script_id": batch.script_id, "script_name": batch.script_name,
            "parameters_hash": batch.parameters_hash, "task_id": batch.task_id,
            "status": batch.status,
        }
        item_data = [{
            "item_id": item.item_id, "device_id": item.device_id, "run_as": item.run_as,
            "approval_id": item.approval_id, "action_id": item.action_id,
            "idempotency_key": item.idempotency_key, "execution_id": item.execution_id,
            "status": item.status, "activity_result": item.activity_result,
            "verification_summary": item.verification_summary, "exit_code": item.exit_code,
            "stdout_available": item.stdout_available,
        } for item in items]
    return batch_data, item_data


async def _script_batch_response(request: Request, principal: PrincipalContext, batch: dict, items: list[dict]):
    approval_repository = getattr(request.app.state, "automation_approval_repository", None)
    rendered: list[dict[str, Any]] = []
    for item in items:
        state = item["status"]
        if state == "pending_approval" and approval_repository is not None:
            try:
                envelope = await approval_repository.get(item["approval_id"])
                if envelope.status == "approved":
                    state = "approved"
                elif envelope.status in {"rejected", "expired"}:
                    state = envelope.status
            except Exception:
                pass
        rendered.append({
            "item_id": item["item_id"],
            "device_id": item["device_id"],
            "run_as": item["run_as"],
            "approval_id": item["approval_id"],
            "action_id": item["action_id"],
            "idempotency_key": item["idempotency_key"],
            "status": state,
            "activity_result": item["activity_result"],
            "verification_summary": item["verification_summary"],
            "exit_code": item["exit_code"],
            "stdout_available": item["stdout_available"],
        })
    return {
        "batch_id": batch["batch_id"],
        "script_id": batch["script_id"],
        "script_name": batch["script_name"],
        "status": _batch_rollup(rendered),
        "items": rendered,
    }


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


@router.post("/ninjaone/script-batches/requests", status_code=status.HTTP_201_CREATED)
async def prepare_ninjaone_script_batch(
    body: ScriptBatchCreateRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _require_technician(principal)
    await _require_delegated_integration(request, principal)
    await _require_connected(request, principal)
    gateway, approvals, _, _ = _services(request)

    # Load the official Automation Library contract through the registered, policy-
    # controlled read tool. Device-specific options below independently prove
    # that the selected SCRIPT remains runnable on each target.
    try:
        resolved, policy, _catalog_contract, catalog_decision = await gateway.evaluate_runtime(
            principal=principal, tool_id=SCRIPT_CATALOG_TOOL_ID, payload={},
        )
        if catalog_decision.effect != "ALLOW":
            raise HTTPException(status_code=403, detail="Automation Library metadata is not allowed by current policy.")
        catalog_outcome = await gateway.invoke(
            principal=resolved, policy=policy, tool_id=SCRIPT_CATALOG_TOOL_ID,
            payload={}, trace_id=str(uuid4()), action_id=str(uuid4()),
        )
        catalog_result = catalog_outcome.get("result", {})
        raw_scripts = (
            catalog_result if isinstance(catalog_result, list)
            else catalog_result.get("items", []) if isinstance(catalog_result, dict)
            else []
        )
        typed_scripts = [
            {**item, "type": "SCRIPT"} for item in raw_scripts if isinstance(item, dict)
        ] if isinstance(raw_scripts, list) else []
        script = find_library_script(typed_scripts, body.script_id)
        normalized_parameters, _parameter_order, _parameter_string = validate_script_parameters(
            script, body.parameters,
        )
    except HTTPException:
        raise
    except ScriptParameterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        _translate_tool_error(exc)

    script_name = script.get("name")
    if not isinstance(script_name, str) or not script_name.strip():
        script_name = f"Library script {body.script_id}"
    script_name = "".join(char for char in script_name.strip() if char.isprintable())[:200]
    params_hash = _parameter_hash(normalized_parameters)

    prepared: list[dict[str, Any]] = []
    for target in body.targets:
        device_payload = {"device_id": target.device_id}
        try:
            resolved, policy, _options_contract, options_decision = await gateway.evaluate_runtime(
                principal=principal, tool_id=SCRIPT_OPTIONS_TOOL_ID, payload=device_payload,
            )
            if options_decision.effect != "ALLOW":
                raise HTTPException(status_code=403, detail=f"Scripting options are not allowed for device {target.device_id}.")
            options_outcome = await gateway.invoke(
                principal=resolved, policy=policy, tool_id=SCRIPT_OPTIONS_TOOL_ID,
                payload=device_payload, trace_id=str(uuid4()), action_id=str(uuid4()),
            )
            options = options_outcome.get("result", {})
            available = options.get("scripts", []) if isinstance(options, dict) else []
            exact_script = any(
                isinstance(item, dict) and item.get("type") == "SCRIPT"
                and item.get("id") == body.script_id
                for item in available
            ) if isinstance(available, list) else False
            if not exact_script:
                raise HTTPException(status_code=422, detail=f"Library script {body.script_id} is not available on device {target.device_id}.")
            if target.run_as not in {item["value"] for item in normalize_run_as_options(options)}:
                raise HTTPException(status_code=422, detail=f"Run-as option is not available on device {target.device_id}.")

            action_payload = {
                "device_id": target.device_id,
                "script_id": body.script_id,
                "run_as": target.run_as,
                "parameters": normalized_parameters,
            }
            resolved, policy, contract, decision = await gateway.evaluate_runtime(
                principal=principal, tool_id=SCRIPT_TOOL_ID, payload=action_payload,
            )
            if decision.effect == "DENY":
                raise HTTPException(status_code=403, detail=f"Script execution is denied for device {target.device_id}.")
            if (
                contract.risk != "high" or contract.permission != "automation:script:run"
                or not contract.resource_scope_required or contract.resource_ref_field != "device_id"
            ):
                raise HTTPException(status_code=403, detail="The registered script tool contract is not the reviewed high-risk device-scoped operation.")
            action_id = str(uuid4())
            parameter_summary = (
                f"Parameter string: {normalized_parameters}"
                if normalized_parameters else "No parameter string supplied."
            )
            summary = (
                f"Run Automation Library script '{script_name}' (ID {body.script_id}) "
                f"on device {target.device_id} as '{target.run_as}'. "
                f"{parameter_summary}"
            )
            prepared.append({
                "target": target,
                "resolved": resolved,
                "policy_version": decision.policy_version,
                "contract": contract,
                "payload": action_payload,
                "action_id": action_id,
                "summary": summary,
            })
        except HTTPException:
            raise
        except Exception as exc:
            _translate_tool_error(exc)

    batch_id = str(uuid4())
    now = int(time.time())
    persisted_items: list[AutomationScriptBatchItemRow] = []
    for item in prepared:
        target = item["target"]
        envelope = await approvals.create(
            requester=item["resolved"],
            contract=item["contract"],
            payload=item["payload"],
            action_id=item["action_id"],
            policy_version=item["policy_version"],
            action_summary=item["summary"],
            required_approver_roles=APPROVER_ROLES,
        )
        persisted_items.append(AutomationScriptBatchItemRow(
            item_id=str(uuid4()),
            tenant_id=principal.tenant_id,
            batch_id=batch_id,
            device_id=target.device_id,
            run_as=target.run_as,
            approval_id=envelope.approval_id,
            action_id=item["action_id"],
            idempotency_key=str(uuid4()),
            status="pending_approval",
            created_at_epoch=now,
            updated_at_epoch=now,
        ))
    batch_row = AutomationScriptBatchRow(
        batch_id=batch_id,
        tenant_id=principal.tenant_id,
        owner_principal_id=principal.principal_id,
        script_id=body.script_id,
        script_name=script_name,
        parameters_hash=params_hash,
        task_id=body.task_id,
        status="pending_approval",
        created_at_epoch=now,
        updated_at_epoch=now,
    )
    sessions = request.app.state.session_factory
    async with sessions() as session, session.begin():
        session.add(batch_row)
        session.add_all(persisted_items)
    batch_data, item_data = await _owned_script_batch(request, principal, batch_id)
    return await _script_batch_response(request, principal, batch_data, item_data)


@router.get("/ninjaone/script-batches/{batch_id}")
async def get_ninjaone_script_batch(
    batch_id: str,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _require_technician(principal)
    batch_data, item_data = await _owned_script_batch(request, principal, batch_id)
    return await _script_batch_response(request, principal, batch_data, item_data)


@router.post("/ninjaone/script-batches/{batch_id}/items/{item_id}/execute")
async def execute_ninjaone_script_batch_item(
    batch_id: str,
    item_id: str,
    body: ScriptBatchItemExecuteRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _require_technician(principal)
    await _require_delegated_integration(request, principal)
    await _require_connected(request, principal)
    batch_data, items = await _owned_script_batch(request, principal, batch_id)
    item = next((entry for entry in items if entry["item_id"] == item_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail="Batch item was not found.")
    if (
        body.approval_id != item["approval_id"]
        or body.action_id != item["action_id"]
        or body.idempotency_key != item["idempotency_key"]
    ):
        raise HTTPException(status_code=409, detail="Batch action identifiers do not match the persisted per-device request.")
    gateway, _, _, coordinator = _services(request)
    try:
        resolved, policy, _catalog_contract, catalog_decision = await gateway.evaluate_runtime(
            principal=principal, tool_id=SCRIPT_CATALOG_TOOL_ID, payload={},
        )
        if catalog_decision.effect != "ALLOW":
            raise HTTPException(status_code=403, detail="Automation Library metadata is not allowed by current policy.")
        catalog_outcome = await gateway.invoke(
            principal=resolved, policy=policy, tool_id=SCRIPT_CATALOG_TOOL_ID,
            payload={}, trace_id=str(uuid4()), action_id=str(uuid4()),
        )
        catalog_result = catalog_outcome.get("result", {})
        raw_scripts = (
            catalog_result if isinstance(catalog_result, list)
            else catalog_result.get("items", []) if isinstance(catalog_result, dict)
            else []
        )
        typed_scripts = [
            {**entry, "type": "SCRIPT"} for entry in raw_scripts if isinstance(entry, dict)
        ] if isinstance(raw_scripts, list) else []
        script = find_library_script(typed_scripts, batch_data["script_id"])
        normalized_parameters, _parameter_order, _parameter_string = validate_script_parameters(
            script, body.parameters,
        )
    except HTTPException:
        raise
    except ScriptParameterError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        _translate_tool_error(exc)
    if _parameter_hash(normalized_parameters) != batch_data["parameters_hash"]:
        raise HTTPException(status_code=409, detail="Script parameters differ from the values bound to this batch's approvals.")
    approval_repository = request.app.state.automation_approval_repository
    try:
        approval = await approval_repository.get(item["approval_id"])
    except Exception as exc:
        raise HTTPException(status_code=404, detail="Per-device approval was not found.") from exc
    if approval.status != "approved":
        raise HTTPException(status_code=409, detail=f"Device approval is {approval.status}; an explicit approval is required.")
    if item["status"] not in {"pending_approval", "approved"}:
        raise HTTPException(status_code=409, detail=f"Batch item is already {item['status']}; reconcile instead of submitting again.")

    _, _, _, coordinator = _services(request)
    try:
        outcome = await coordinator.execute_submission(
            principal=principal,
            policy=None,
            payload={
                "device_id": item["device_id"],
                "script_id": batch_data["script_id"],
                "run_as": item["run_as"],
                "parameters": normalized_parameters,
            },
            trace_id=str(uuid4()),
            action_id=item["action_id"],
            idempotency_key=item["idempotency_key"],
            approval_id=item["approval_id"],
        )
    except (ApprovalNotFound, ApprovalNotAuthorized, ApprovalMismatch, ApprovalExpired) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ExecutionAlreadyStarted, IdempotencyConflict) as exc:
        existing = await request.app.state.automation_execution_repository.lookup(
            principal.tenant_id, item["idempotency_key"],
        )
        if existing is None:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        outcome = existing.result or {
            "execution": {"execution_id": existing.execution_id, "status": existing.status},
            "submission": {"status": existing.status},
        }
    except (ToolAccessDenied, ToolApprovalRequired) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        # The coordinator may already have created an execution and marked it
        # unknown. Preserve its ID/status so the technician can reconcile rather
        # than being left with a batch item that still appears runnable.
        repository = getattr(request.app.state, "automation_execution_repository", None)
        existing = None
        if repository is not None:
            try:
                existing = await repository.lookup(principal.tenant_id, item["idempotency_key"])
            except Exception:
                existing = None
        if existing is None:
            raise HTTPException(
                status_code=502,
                detail="Submission could not be confirmed. Check the execution record before attempting another submission.",
            ) from exc
        outcome = existing.result or {
            "execution": {"execution_id": existing.execution_id, "status": existing.status},
            "submission": {
                "status": existing.status,
                "completion_confirmed": False,
                "output_available": False,
                "exit_code": None,
            },
        }

    execution_info = outcome.get("execution", {}) if isinstance(outcome, dict) else {}
    submission_info = outcome.get("submission", {}) if isinstance(outcome, dict) else {}
    new_status = str(submission_info.get("status") or execution_info.get("status") or "unknown")
    execution_id = execution_info.get("execution_id")
    if new_status not in {"accepted", "unknown", "running", "completed", "failed"}:
        new_status = "unknown"
    sessions = request.app.state.session_factory
    async with sessions() as session, session.begin():
        row = await session.scalar(select(AutomationScriptBatchItemRow).where(
            AutomationScriptBatchItemRow.tenant_id == principal.tenant_id,
            AutomationScriptBatchItemRow.batch_id == batch_id,
            AutomationScriptBatchItemRow.item_id == item_id,
        ).with_for_update())
        if row is None:
            raise HTTPException(status_code=404, detail="Batch item was not found.")
        row.execution_id = execution_id if isinstance(execution_id, str) else row.execution_id
        row.status = new_status
        row.updated_at_epoch = int(time.time())
    return {
        "batch_id": batch_id,
        "item_id": item_id,
        "device_id": item["device_id"],
        "status": new_status,
        "execution": execution_info,
        "submission": submission_info,
        "output_available": False,
        "exit_code": None,
    }


@router.post("/ninjaone/script-batches/{batch_id}/reconcile")
async def reconcile_ninjaone_script_batch(
    batch_id: str,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _require_technician(principal)
    await _require_delegated_integration(request, principal)
    await _require_connected(request, principal)
    _batch, items = await _owned_script_batch(request, principal, batch_id)
    execution_repository = getattr(request.app.state, "automation_execution_repository", None)
    gateway = getattr(request.app.state, "ninjaone_tool_gateway", None)
    if execution_repository is None or gateway is None:
        raise HTTPException(status_code=503, detail="Automation reconciliation runtime is unavailable.")

    sessions = request.app.state.session_factory
    for item in items:
        if not item["execution_id"] or item["status"] not in {"accepted", "running", "unknown"}:
            continue
        snapshot = await execution_repository.get_for_tenant(principal.tenant_id, item["execution_id"])
        if snapshot is None or not isinstance(snapshot.result, dict):
            continue
        vendor_result = snapshot.result.get("result", {})
        tracking = vendor_result.get("activity_tracking", {}) if isinstance(vendor_result, dict) else {}
        required = {"device_id", "script_id", "script_name", "activity_cursor", "submitted_at_epoch"}
        if not isinstance(tracking, dict) or not required.issubset(tracking):
            evidence = {"status": "unknown", "correlation": "submission-has-no-activity-cursor"}
        else:
            submitted_at = tracking.get("submitted_at_epoch")
            if isinstance(submitted_at, bool) or not isinstance(submitted_at, int):
                evidence = {"status": "unknown", "correlation": "invalid-submission-time"}
            else:
                start_time = datetime.fromtimestamp(
                    max(0, submitted_at - 60), timezone.utc,
                ).isoformat().replace("+00:00", "Z")
                activity_payload = {
                    "device_id": tracking["device_id"],
                    "page_size": 1000,
                    "start_time": start_time,
                }
                try:
                    resolved, policy, _contract, decision = await gateway.evaluate_runtime(
                        principal=principal, tool_id=ACTIVITIES_TOOL_ID, payload=activity_payload,
                    )
                    if decision.effect != "ALLOW":
                        raise HTTPException(status_code=403, detail="Activity readback is not allowed by current policy.")
                    activity_outcome = await gateway.invoke(
                        principal=resolved, policy=policy, tool_id=ACTIVITIES_TOOL_ID,
                        payload=activity_payload, trace_id=str(uuid4()), action_id=str(uuid4()),
                    )
                    activity_result = activity_outcome.get("result", {})
                    activities = (
                        activity_result.get("activities", activity_result.get("items", []))
                        if isinstance(activity_result, dict) else []
                    )
                    if isinstance(activities, list) and len(activities) >= 1000:
                        evidence = {"status": "accepted", "correlation": "activity-window-truncated"}
                    else:
                        evidence = correlate_script_activity(
                            activities,
                            device_id=tracking["device_id"],
                            activity_cursor=tracking["activity_cursor"],
                            submitted_at_epoch=submitted_at,
                            script_name=str(tracking["script_name"]),
                        )
                except HTTPException:
                    raise
                except Exception as exc:
                    _translate_tool_error(exc)
        if evidence.get("status") in {"running", "completed", "failed"}:
            await execution_repository.record_activity_status(
                tenant_id=principal.tenant_id,
                execution_id=item["execution_id"],
                status=evidence["status"],
                evidence=evidence,
                audit_principal=principal,
            )
        next_status = evidence.get("status")
        summary = (
            f"NinjaOne SCRIPTING activity {evidence.get('activity_id')} "
            f"reported {evidence.get('status_code') or evidence.get('activity_result') or 'an unresolved state'}."
            if evidence.get("activity_id") else
            f"Activity reconciliation: {evidence.get('correlation', 'unavailable')}."
        )
        async with sessions() as session, session.begin():
            row = await session.scalar(select(AutomationScriptBatchItemRow).where(
                AutomationScriptBatchItemRow.tenant_id == principal.tenant_id,
                AutomationScriptBatchItemRow.batch_id == batch_id,
                AutomationScriptBatchItemRow.item_id == item["item_id"],
            ).with_for_update())
            if row is not None:
                if next_status in {"running", "completed", "failed"}:
                    row.status = next_status
                elif row.status == "unknown" and next_status == "accepted":
                    # Keep the unknown transport outcome until unique vendor evidence appears.
                    pass
                row.activity_result = evidence.get("activity_result")
                row.verification_summary = summary[:1000]
                row.exit_code = None
                row.stdout_available = False
                row.updated_at_epoch = int(time.time())

    batch_data, item_data = await _owned_script_batch(request, principal, batch_id)
    response = await _script_batch_response(request, principal, batch_data, item_data)
    return response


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
