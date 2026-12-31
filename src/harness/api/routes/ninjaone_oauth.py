"""Technician-scoped NinjaOne delegated OAuth lifecycle."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from harness.api.auth import require_principal
from harness.integrations.ninjaone.oauth import NinjaOneOAuthError
from harness.security.models import PrincipalContext

router = APIRouter(prefix="/integrations/ninjaone/oauth", tags=["ninjaone-oauth"])


def _service(request: Request):
    service = getattr(request.app.state, "ninjaone_oauth", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="NinjaOne OAuth is not configured. Configure the database and token-encryption key.",
        )
    return service


def _translate(exc: Exception) -> None:
    if isinstance(exc, NinjaOneOAuthError):
        message = str(exc)
        code = 503 if "encryption" in message.lower() or "configured" in message.lower() else 400
        raise HTTPException(status_code=code, detail=message) from exc
    raise exc


@router.post("/authorize")
async def start_ninjaone_authorization(
    request: Request,
    integration_id: str = Query(default="ninjaone", min_length=3, max_length=128),
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, str]:
    try:
        return await _service(request).start_authorization(
            principal=principal,
            integration_id=integration_id,
        )
    except Exception as exc:
        _translate(exc)


@router.get("/callback")
async def complete_ninjaone_authorization(
    request: Request,
    response: Response,
    code: str | None = Query(default=None, max_length=4096),
    state: str | None = Query(default=None, max_length=256),
    error: str | None = Query(default=None, max_length=128),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    if error:
        raise HTTPException(status_code=400, detail="NinjaOne authorization was declined or failed.")
    if not code or not state:
        raise HTTPException(status_code=400, detail="NinjaOne callback is missing code or state.")
    try:
        return await _service(request).complete_authorization(code=code, state=state)
    except Exception as exc:
        _translate(exc)


@router.get("/status")
async def ninjaone_authorization_status(
    request: Request,
    integration_id: str = Query(default="ninjaone", min_length=3, max_length=128),
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    try:
        return await _service(request).status(principal=principal, integration_id=integration_id)
    except Exception as exc:
        _translate(exc)


@router.delete("/connection")
async def revoke_ninjaone_authorization(
    request: Request,
    integration_id: str = Query(default="ninjaone", min_length=3, max_length=128),
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    try:
        return await _service(request).revoke(principal=principal, integration_id=integration_id)
    except Exception as exc:
        _translate(exc)
