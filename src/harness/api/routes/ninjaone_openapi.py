"""Tenant-scoped NinjaOne OpenAPI catalogue discovery and Platform Owner review API."""
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from harness.api.auth import require_platform_owner, require_principal
from harness.security.models import PrincipalContext
from harness.integrations.ninjaone.openapi_catalog import (
    NinjaOneOpenAPICatalogService,
    OpenAPICatalogError,
    OpenAPICatalogNotFound,
)

router = APIRouter(prefix="/ninjaone/openapi", tags=["ninjaone-openapi-discovery"])


class OpenAPIImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    spec: dict[str, Any]

    @model_validator(mode="after")
    def enforce_document_size(self):
        if len(json.dumps(self.spec, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > 8 * 1024 * 1024:
            raise ValueError("OpenAPI document exceeds the 8 MiB import limit.")
        return self


class OpenAPIReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    permission: str = Field(min_length=1, max_length=160)
    resource_scope_required: bool = False


def _service(request: Request) -> NinjaOneOpenAPICatalogService:
    sessions = getattr(request.app.state, "session_factory", None)
    if sessions is None:
        raise HTTPException(status_code=503, detail="DATABASE_URL is required for OpenAPI catalogue storage.")
    return NinjaOneOpenAPICatalogService(sessions)


def _translate(exc: Exception) -> None:
    if isinstance(exc, OpenAPICatalogNotFound):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, OpenAPICatalogError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


@router.get("/catalog")
async def get_catalog(
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    try:
        return await _service(request).latest_catalog(principal.tenant_id)
    except OpenAPICatalogNotFound as exc:
        _translate(exc)


@router.post("/catalog/import", status_code=201)
async def import_catalog(
    body: OpenAPIImportRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_platform_owner),
) -> dict[str, Any]:
    try:
        return await _service(request).import_document(principal=principal, spec=body.spec)
    except OpenAPICatalogError as exc:
        _translate(exc)


@router.get("/operations")
async def search_operations(
    request: Request,
    q: str = Query(default="", max_length=256),
    method: str | None = Query(default=None, max_length=12),
    tag: str | None = Query(default=None, max_length=160),
    execution_class: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    try:
        return await _service(request).search_operations(
            tenant_id=principal.tenant_id, query=q, method=method, tag=tag,
            execution_class=execution_class, limit=limit, offset=offset,
        )
    except OpenAPICatalogError as exc:
        _translate(exc)
    except OpenAPICatalogNotFound as exc:
        _translate(exc)


@router.get("/fields")
async def search_fields(
    request: Request,
    q: str = Query(default="", max_length=256),
    operation_key: str | None = Query(default=None, max_length=1200),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=100000),
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    try:
        return await _service(request).search_fields(
            tenant_id=principal.tenant_id, query=q, operation_key=operation_key,
            limit=limit, offset=offset,
        )
    except OpenAPICatalogError as exc:
        _translate(exc)
    except OpenAPICatalogNotFound as exc:
        _translate(exc)


@router.get("/operations/{runtime_operation_id}")
async def inspect_operation(
    runtime_operation_id: str,
    request: Request,
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    try:
        return await _service(request).inspect_operation(
            tenant_id=principal.tenant_id, runtime_operation_id=runtime_operation_id,
        )
    except OpenAPICatalogNotFound as exc:
        _translate(exc)


@router.post("/operations/{runtime_operation_id}/review", status_code=201)
async def review_operation(
    runtime_operation_id: str,
    body: OpenAPIReviewRequest,
    request: Request,
    principal: PrincipalContext = Depends(require_platform_owner),
) -> dict[str, Any]:
    try:
        return await _service(request).review_operation(
            principal=principal, runtime_operation_id=runtime_operation_id,
            permission=body.permission, resource_scope_required=body.resource_scope_required,
        )
    except (OpenAPICatalogError, OpenAPICatalogNotFound) as exc:
        _translate(exc)


@router.post("/operations/{runtime_operation_id}/revoke")
async def revoke_reviewed_operation(
    runtime_operation_id: str,
    request: Request,
    principal: PrincipalContext = Depends(require_platform_owner),
) -> dict[str, Any]:
    try:
        return await _service(request).revoke_binding(
            principal=principal, runtime_operation_id=runtime_operation_id,
        )
    except (OpenAPICatalogError, OpenAPICatalogNotFound) as exc:
        _translate(exc)
