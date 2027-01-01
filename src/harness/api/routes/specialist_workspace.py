"""Tenant-scoped specialist skills and task workspace APIs."""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

from harness.api.auth import require_platform_owner, require_principal
from harness.security.models import PrincipalContext
from harness.specialists.workspace import (
    SkillValidationError,
    SpecialistSkillService,
    SpecialistWorkspaceService,
    TaskContextSummary,
    WorkspaceError,
    WorkspaceNotFound,
    WorkspaceOwnershipDenied,
)

router = APIRouter(prefix="/workspace", tags=["specialist-workspace"])


class SkillUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    specialist_id: str = Field(min_length=2, max_length=96)
    display_name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=1000)
    content: str = Field(min_length=1, max_length=32768)
    enabled: bool = False


class SkillResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    specialist_id: str = Field(min_length=2, max_length=96)
    skill_ids: list[str] = Field(min_length=1, max_length=8)


class ArtifactUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: str = Field(min_length=1, max_length=24)
    content: str = Field(max_length=131072)


def _services(request: Request) -> tuple[SpecialistSkillService, SpecialistWorkspaceService]:
    sessions = getattr(request.app.state, "session_factory", None)
    if sessions is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="DATABASE_URL must be configured for specialist skills and workspace.",
        )
    return SpecialistSkillService(sessions), SpecialistWorkspaceService(sessions)


def _translate(exc: Exception) -> None:
    if isinstance(exc, WorkspaceNotFound):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, WorkspaceOwnershipDenied):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, (WorkspaceError, SkillValidationError)):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


@router.get("/skills")
async def list_skills(
    request: Request,
    specialist_id: str | None = None,
    principal: PrincipalContext = Depends(require_principal),
) -> list[dict[str, Any]]:
    skills, _ = _services(request)
    try:
        return await skills.list_skills(
            tenant_id=principal.tenant_id, specialist_id=specialist_id,
        )
    except SkillValidationError as exc:
        _translate(exc)


@router.put("/skills/{skill_id}")
async def upsert_skill(
    skill_id: str,
    body: SkillUpsertRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_platform_owner),
) -> dict[str, Any]:
    skills, _ = _services(request)
    try:
        return await skills.upsert(
            tenant_id=principal.tenant_id, actor_id=principal.principal_id,
            skill_id=skill_id, specialist_id=body.specialist_id,
            display_name=body.display_name, description=body.description,
            content=body.content, enabled=body.enabled,
        )
    except SkillValidationError as exc:
        _translate(exc)


@router.post("/skills/resolve")
async def resolve_skills(
    body: SkillResolveRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    skills, _ = _services(request)
    try:
        return await skills.resolve(
            tenant_id=principal.tenant_id, specialist_id=body.specialist_id,
            skill_ids=tuple(body.skill_ids),
        )
    except SkillValidationError as exc:
        _translate(exc)


@router.get("/tasks/{task_id}/artifacts")
async def list_artifacts(
    task_id: str,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> list[dict[str, Any]]:
    _, workspace = _services(request)
    try:
        return await workspace.list_artifacts(
            tenant_id=principal.tenant_id, principal_id=principal.principal_id,
            task_id=task_id,
        )
    except WorkspaceError as exc:
        _translate(exc)


@router.get("/tasks/{task_id}/artifacts/{artifact_path:path}")
async def get_artifact(
    task_id: str,
    artifact_path: str,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _, workspace = _services(request)
    try:
        return await workspace.get_artifact(
            tenant_id=principal.tenant_id, principal_id=principal.principal_id,
            task_id=task_id, path=artifact_path,
        )
    except WorkspaceError as exc:
        _translate(exc)


@router.put("/tasks/{task_id}/artifacts/{artifact_path:path}")
async def put_artifact(
    task_id: str,
    artifact_path: str,
    body: ArtifactUpsertRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _, workspace = _services(request)
    try:
        return await workspace.put_artifact(
            tenant_id=principal.tenant_id, principal_id=principal.principal_id,
            task_id=task_id, path=artifact_path, kind=body.kind, content=body.content,
        )
    except WorkspaceError as exc:
        _translate(exc)


@router.get("/tasks/{task_id}/context-summary")
async def get_context_summary(
    task_id: str,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _, workspace = _services(request)
    try:
        return await workspace.get_summary(
            tenant_id=principal.tenant_id, principal_id=principal.principal_id,
            task_id=task_id,
        )
    except WorkspaceError as exc:
        _translate(exc)


@router.put("/tasks/{task_id}/context-summary")
async def put_context_summary(
    task_id: str,
    body: TaskContextSummary,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    _, workspace = _services(request)
    try:
        return await workspace.put_summary(
            tenant_id=principal.tenant_id, principal_id=principal.principal_id,
            task_id=task_id, summary=body,
        )
    except WorkspaceError as exc:
        _translate(exc)
