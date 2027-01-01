"""Persistent, replayable AG-UI task events with tenant and owner isolation.

This event store is operational UI activity, not the immutable governance audit chain.
Only server-side execution components may append events; the HTTP API is read-only.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.persistence.models import AgentTaskEventRow, TaskEventHeadRow
from harness.specialists.workspace import validate_task_id

AG_UI_PROTOCOL_VERSION = "1.0"
MAX_EVENT_BYTES = 48 * 1024
MAX_EVENT_ROWS = 200
MAX_STREAM_EVENTS = 500
ALLOWED_EVENT_TYPES = {
    "RUN_STARTED",
    "RUN_FINISHED",
    "RUN_ERROR",
    "STEP_STARTED",
    "STEP_FINISHED",
    "TOOL_CALL_START",
    "TOOL_CALL_END",
    "CUSTOM",
}
SENSITIVE_KEY_PATTERN = re.compile(
    r"(?i)(token|secret|password|credential|authorization|private.?key|"
    r"email|phone|userprincipalname|upn|refresh.?token|access.?token)"
)
SECRET_TEXT_PATTERNS = (
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}"), "Bearer [REDACTED]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[REDACTED TOKEN]"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.I | re.S), "[REDACTED PRIVATE KEY]"),
    (re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b"), "[REDACTED EMAIL]"),
)


class TaskEventError(ValueError):
    pass


class TaskEventNotFound(TaskEventError):
    pass


class TaskEventOwnershipDenied(TaskEventError):
    pass


def _clean_text(value: str, *, max_length: int = 1200) -> str:
    cleaned = value[:max_length]
    for pattern, replacement in SECRET_TEXT_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def sanitize_event_value(value: Any, *, depth: int = 0) -> Any:
    """Bound event size/depth and remove credential/PII-bearing fields."""
    if depth > 7:
        return "[TRUNCATED]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _clean_text(value)
    if isinstance(value, (list, tuple)):
        return [sanitize_event_value(item, depth=depth + 1) for item in value[:50]]
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in list(value.items())[:80]:
            name = str(key)[:128]
            if SENSITIVE_KEY_PATTERN.search(name):
                result[name] = "[REDACTED]"
            else:
                result[name] = sanitize_event_value(item, depth=depth + 1)
        return result
    return _clean_text(str(value), max_length=512)


def _validate_event(event_type: str, payload: dict[str, Any]) -> None:
    if event_type not in ALLOWED_EVENT_TYPES:
        raise TaskEventError("Event type is not an allowed AG-UI activity event.")
    if not isinstance(payload, dict):
        raise TaskEventError("AG-UI event payload must be an object.")
    if event_type == "RUN_STARTED":
        if not isinstance(payload.get("runId"), str) or not isinstance(payload.get("threadId"), str):
            raise TaskEventError("RUN_STARTED requires server-generated runId and threadId.")
    elif event_type in {"RUN_FINISHED"}:
        if not isinstance(payload.get("runId"), str) or not isinstance(payload.get("threadId"), str):
            raise TaskEventError("RUN_FINISHED requires runId and threadId.")
    elif event_type == "RUN_ERROR":
        if not isinstance(payload.get("message"), str):
            raise TaskEventError("RUN_ERROR requires a message.")
    elif event_type in {"STEP_STARTED", "STEP_FINISHED"}:
        if not isinstance(payload.get("stepName"), str):
            raise TaskEventError(f"{event_type} requires stepName.")
    elif event_type == "TOOL_CALL_START":
        if not isinstance(payload.get("toolCallId"), str) or not isinstance(payload.get("toolCallName"), str):
            raise TaskEventError("TOOL_CALL_START requires toolCallId and toolCallName.")
    elif event_type == "TOOL_CALL_END":
        if not isinstance(payload.get("toolCallId"), str):
            raise TaskEventError("TOOL_CALL_END requires toolCallId.")
    elif event_type == "CUSTOM":
        if not isinstance(payload.get("name"), str) or not re.fullmatch(
            r"harness\.[a-z0-9_.-]{2,96}", payload["name"]
        ):
            raise TaskEventError("CUSTOM event name must use the harness.* namespace.")
        if "value" not in payload:
            raise TaskEventError("CUSTOM event requires value.")


class TaskEventService:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def append_event(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        task_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        task_id = validate_task_id(task_id)
        if not tenant_id or not principal_id:
            raise TaskEventError("Tenant and principal identity are required.")
        _validate_event(event_type, payload)
        raw_encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(raw_encoded) > MAX_EVENT_BYTES:
            raise TaskEventError("AG-UI event input exceeds the 48 KiB event-size limit.")
        safe_payload = sanitize_event_value(payload)
        timestamp_ms = int(time.time() * 1000)
        if event_type in {"RUN_STARTED", "RUN_FINISHED"} and safe_payload.get("threadId") != task_id:
            raise TaskEventError("AG-UI threadId must match the server task identifier.")
        event_json = {
            **safe_payload,
            "type": event_type,
            "timestamp": timestamp_ms,
        }
        encoded = json.dumps(event_json, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > MAX_EVENT_BYTES:
            raise TaskEventError("AG-UI event exceeds the 48 KiB event-size limit.")

        now = int(time.time())
        async with self._sessions() as session, session.begin():
            head = await session.get(
                TaskEventHeadRow,
                {"tenant_id": tenant_id, "task_id": task_id},
                with_for_update=True,
            )
            if head is None:
                bootstrap_approval_event = (
                    event_type == "CUSTOM"
                    and event_json.get("name") in {
                        "harness.approval.required",
                        "harness.approval.execution",
                        "harness.task.queued",
                    }
                )
                if event_type != "RUN_STARTED" and not bootstrap_approval_event:
                    raise TaskEventNotFound(
                        "A task event stream must begin with RUN_STARTED or a server-created approval activity."
                    )
                head = TaskEventHeadRow(
                    tenant_id=tenant_id,
                    task_id=task_id,
                    owner_principal_id=principal_id,
                    last_sequence=0,
                    updated_at_epoch=now,
                )
                session.add(head)
                await session.flush()
            elif head.owner_principal_id != principal_id:
                raise TaskEventOwnershipDenied("Only the task owner can append to this task stream.")

            head.last_sequence += 1
            head.updated_at_epoch = now
            sequence = head.last_sequence
            row = AgentTaskEventRow(
                tenant_id=tenant_id,
                task_id=task_id,
                sequence=sequence,
                event_id=str(uuid4()),
                run_id=str(event_json.get("runId") or event_json.get("subagentRunId") or "") or None,
                event_type=event_type,
                occurred_at_epoch=timestamp_ms,
                event_json=event_json,
            )
            session.add(row)

        return {
            "sequence": sequence,
            "event_id": row.event_id,
            "event": event_json,
        }

    async def list_events(
        self,
        *,
        tenant_id: str,
        principal_id: str,
        task_id: str,
        after_sequence: int = 0,
        limit: int = 100,
    ) -> dict[str, Any]:
        task_id = validate_task_id(task_id)
        if after_sequence < 0 or not 1 <= limit <= MAX_EVENT_ROWS:
            raise TaskEventError("Event cursor or page limit is outside the permitted range.")
        async with self._sessions() as session:
            head = await session.get(
                TaskEventHeadRow,
                {"tenant_id": tenant_id, "task_id": task_id},
            )
            if head is None:
                return {"task_id": task_id, "after_sequence": after_sequence, "last_sequence": 0, "items": []}
            if head.owner_principal_id != principal_id:
                raise TaskEventOwnershipDenied("Task events belong to another principal.")
            rows = (await session.scalars(select(AgentTaskEventRow).where(
                AgentTaskEventRow.tenant_id == tenant_id,
                AgentTaskEventRow.task_id == task_id,
                AgentTaskEventRow.sequence > after_sequence,
            ).order_by(AgentTaskEventRow.sequence).limit(limit))).all()
            last_sequence = head.last_sequence
        return {
            "task_id": task_id,
            "after_sequence": after_sequence,
            "last_sequence": last_sequence,
            "items": [{
                "sequence": row.sequence,
                "event_id": row.event_id,
                "event": row.event_json,
            } for row in rows],
        }

    async def get_head(
        self, *, tenant_id: str, principal_id: str, task_id: str,
    ) -> dict[str, Any] | None:
        task_id = validate_task_id(task_id)
        async with self._sessions() as session:
            row = await session.get(
                TaskEventHeadRow,
                {"tenant_id": tenant_id, "task_id": task_id},
            )
        if row is None:
            return None
        if row.owner_principal_id != principal_id:
            raise TaskEventOwnershipDenied("Task events belong to another principal.")
        return {
            "task_id": row.task_id,
            "last_sequence": row.last_sequence,
            "updated_at_epoch": row.updated_at_epoch,
        }
