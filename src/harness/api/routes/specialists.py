"""API for bounded, policy-controlled specialist task dispatch."""
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request

from harness.api.auth import require_principal
from harness.security.models import PrincipalContext
from harness.events.service import TaskEventService
from harness.specialists.supervisor import (
    SpecialistPlanDenied,
    SpecialistRuntimeError,
    SpecialistRuntimeUnavailable,
    SpecialistTaskPlan,
    validate_task_id,
)

router = APIRouter(prefix="/specialists", tags=["bounded-specialists"])


async def _run_specialist_plan_background(
    *, supervisor: Any, events: TaskEventService, principal: PrincipalContext,
    task_id: str, plan: SpecialistTaskPlan,
) -> None:
    try:
        await supervisor.run(principal=principal, task_id=task_id, plan=plan)
    except Exception as exc:
        try:
            await events.append_event(
                tenant_id=principal.tenant_id,
                principal_id=principal.principal_id,
                task_id=task_id,
                event_type="RUN_ERROR",
                payload={
                    "message": "The specialist task could not complete: " + type(exc).__name__,
                    "code": type(exc).__name__,
                    "runId": task_id,
                },
            )
        except Exception:
            # The task run/lifecycle store remains available for post-incident reconciliation.
            return


def _supervisor(request: Request):
    service = getattr(request.app.state, "specialist_supervisor", None)
    if service is None:
        raise HTTPException(status_code=503, detail="Specialist supervisor is not configured.")
    return service


@router.post("/tasks/{task_id}/start", status_code=202)
async def start_specialist_task(
    task_id: str,
    body: SpecialistTaskPlan,
    background_tasks: BackgroundTasks,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    service = _supervisor(request)
    events = getattr(request.app.state, "task_event_service", None)
    if events is None:
        raise HTTPException(status_code=503, detail="AG-UI task event persistence is not configured.")
    try:
        await request.app.state.runtime_configuration.resolve_principal(principal)
        from harness.specialists.supervisor import validate_task_id
        task_id = validate_task_id(task_id)
        # Create the task stream synchronously before queuing background execution.
        # The supervisor's RUN_STARTED event will follow this initial activity event.
        await events.append_event(
            tenant_id=principal.tenant_id,
            principal_id=principal.principal_id,
            task_id=task_id,
            event_type="CUSTOM",
            payload={
                "name": "harness.task.queued",
                "value": {
                    "taskId": task_id,
                    "status": "queued",
                    "objective": body.objective,
                    "childCount": len(body.children),
                },
            },
        )
        background_tasks.add_task(
            _run_specialist_plan_background,
            supervisor=service,
            events=events,
            principal=principal,
            task_id=task_id,
            plan=body,
        )
        return {"task_id": task_id, "status": "queued", "event_stream": f"/api/v1/agui/tasks/{task_id}/stream"}
    except (SpecialistPlanDenied, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, SpecialistRuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/run")
async def run_specialist_task(
    task_id: str,
    body: SpecialistTaskPlan,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    service = _supervisor(request)
    try:
        return await service.run(principal=principal, task_id=task_id, plan=body)
    except SpecialistRuntimeUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (SpecialistPlanDenied, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ValueError, SpecialistRuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/tasks/{task_id}/events")
async def list_specialist_events(
    task_id: str,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> list[dict[str, Any]]:
    service = _supervisor(request)
    try:
        await request.app.state.runtime_configuration.resolve_principal(principal)
        return await service.list_events(
            tenant_id=principal.tenant_id,
            task_id=validate_task_id(task_id),
            principal_id=principal.principal_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except SpecialistRuntimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
