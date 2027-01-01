"""API for bounded, policy-controlled specialist task dispatch."""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from harness.api.auth import require_principal
from harness.security.models import PrincipalContext
from harness.specialists.supervisor import (
    SpecialistPlanDenied,
    SpecialistRuntimeError,
    SpecialistRuntimeUnavailable,
    SpecialistTaskPlan,
    validate_task_id,
)

router = APIRouter(prefix="/specialists", tags=["bounded-specialists"])


def _supervisor(request: Request):
    service = getattr(request.app.state, "specialist_supervisor", None)
    if service is None:
        raise HTTPException(status_code=503, detail="Specialist supervisor is not configured.")
    return service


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
