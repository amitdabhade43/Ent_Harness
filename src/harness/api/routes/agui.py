"""Authenticated AG-UI event replay and bounded server-sent event stream."""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from harness.api.auth import require_principal
from harness.security.models import PrincipalContext
from harness.events.service import (
    MAX_EVENT_ROWS,
    MAX_STREAM_EVENTS,
    TaskEventError,
    TaskEventNotFound,
    TaskEventOwnershipDenied,
    TaskEventService,
)

router = APIRouter(prefix="/agui", tags=["ag-ui-events"])


def _service(request: Request) -> TaskEventService:
    service = getattr(request.app.state, "task_event_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="AG-UI event persistence is not configured.")
    return service


def _translate(exc: Exception) -> None:
    if isinstance(exc, TaskEventOwnershipDenied):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, TaskEventNotFound):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, TaskEventError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


@router.get("/tasks/{task_id}/events")
async def replay_task_events(
    task_id: str,
    request: Request,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=MAX_EVENT_ROWS),
    principal: PrincipalContext = Depends(require_principal),
) -> dict[str, Any]:
    try:
        await request.app.state.runtime_configuration.resolve_principal(principal)
        return await _service(request).list_events(
            tenant_id=principal.tenant_id,
            principal_id=principal.principal_id,
            task_id=task_id,
            after_sequence=after_seq,
            limit=limit,
        )
    except (TaskEventError, PermissionError) as exc:
        _translate(exc)


@router.get("/tasks/{task_id}/stream")
async def stream_task_events(
    task_id: str,
    request: Request,
    after_seq: int = Query(default=0, ge=0),
    idle_timeout_seconds: int = Query(default=20, ge=1, le=60),
    max_events: int = Query(default=MAX_STREAM_EVENTS, ge=1, le=MAX_STREAM_EVENTS),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    principal: PrincipalContext = Depends(require_principal),
) -> StreamingResponse:
    try:
        await request.app.state.runtime_configuration.resolve_principal(principal)
        cursor = after_seq
        if last_event_id is not None:
            if not last_event_id.isdigit():
                raise TaskEventError("Last-Event-ID must be a numeric task sequence.")
            cursor = int(last_event_id)
        await _service(request).get_head(
            tenant_id=principal.tenant_id, principal_id=principal.principal_id, task_id=task_id,
        )
    except (TaskEventError, PermissionError) as exc:
        _translate(exc)

    async def generate() -> AsyncIterator[str]:
        nonlocal cursor
        service = _service(request)
        last_activity = time.monotonic()
        sent = 0
        while sent < max_events:
            if await request.is_disconnected():
                break
            try:
                page = await service.list_events(
                    tenant_id=principal.tenant_id,
                    principal_id=principal.principal_id,
                    task_id=task_id,
                    after_sequence=cursor,
                    limit=min(100, max_events - sent),
                )
            except (TaskEventError, PermissionError):
                break
            items = page["items"]
            if items:
                for item in items:
                    cursor = item["sequence"]
                    payload = json.dumps(item["event"], ensure_ascii=False, separators=(",", ":"))
                    event_type = str(item["event"].get("type") or "CUSTOM")
                    yield f"id: {cursor}\nevent: {event_type}\ndata: {payload}\n\n"
                    sent += 1
                    last_activity = time.monotonic()
                    if sent >= max_events:
                        break
                continue
            if time.monotonic() - last_activity >= idle_timeout_seconds:
                break
            yield ": keep-alive\n\n"
            await asyncio.sleep(0.5)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
