"""Tenant-scoped append-only audit events with a verifiable hash chain."""

import hashlib
import json
import time
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.persistence.models import AuditChainHeadRow, AuditEventRow


ZERO_HASH = "0" * 64
SENSITIVE_KEY_PARTS = (
    "password", "secret", "token", "authorization", "api_key", "apikey",
    "client_secret", "private_key", "access_key", "credential",
)


def redact_metadata(value: Any) -> Any:
    """Recursively redact credential-like fields before data reaches durable storage."""

    if isinstance(value, dict):
        safe: dict[str, Any] = {}
        for key, item in value.items():
            normalized = str(key).lower().replace("-", "_")
            if any(part in normalized for part in SENSITIVE_KEY_PARTS):
                safe[str(key)] = "[REDACTED]"
            else:
                safe[str(key)] = redact_metadata(item)
        return safe
    if isinstance(value, list):
        return [redact_metadata(item) for item in value]
    if isinstance(value, tuple):
        return [redact_metadata(item) for item in value]
    return value


class AuditEventInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    tenant_id: str
    occurred_at_epoch: int = Field(default_factory=lambda: int(time.time()))
    event_type: str
    actor: dict[str, Any]
    correlation: dict[str, Any]
    source: dict[str, Any]
    outcome: Literal["success", "denied", "pending", "failure", "unknown", "partial"]
    reason_code: str | None = None
    resource_ref: str | None = None
    parameters_hash: str | None = None
    approval_id: str | None = None
    external_reference: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class AuditEventRecord(AuditEventInput):
    sequence_number: int
    previous_hash: str
    event_hash: str
    signature_key_id: str | None = None


def _event_payload(event: AuditEventInput | AuditEventRecord) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "tenant_id": event.tenant_id,
        "occurred_at_epoch": event.occurred_at_epoch,
        "event_type": event.event_type,
        "actor": event.actor,
        "correlation": event.correlation,
        "source": event.source,
        "outcome": event.outcome,
        "reason_code": event.reason_code,
        "resource_ref": event.resource_ref,
        "parameters_hash": event.parameters_hash,
        "approval_id": event.approval_id,
        "external_reference": event.external_reference,
        "data": event.data,
    }


def _calculate_hash(payload: dict[str, Any], sequence_number: int, previous_hash: str) -> str:
    material = {
        "sequence_number": sequence_number,
        "previous_hash": previous_hash,
        "event": payload,
    }
    encoded = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _record_from_row(row: AuditEventRow) -> AuditEventRecord:
    return AuditEventRecord(
        event_id=row.event_id,
        tenant_id=row.tenant_id,
        occurred_at_epoch=row.occurred_at_epoch,
        event_type=row.event_type,
        actor=row.actor,
        correlation=row.correlation,
        source=row.source,
        outcome=row.outcome,
        reason_code=row.reason_code,
        resource_ref=row.resource_ref,
        parameters_hash=row.parameters_hash,
        approval_id=row.approval_id,
        external_reference=row.external_reference,
        data=row.data,
        sequence_number=row.sequence_number,
        previous_hash=row.previous_hash,
        event_hash=row.event_hash,
        signature_key_id=row.signature_key_id,
    )


class SQLAlchemyAuditRepository:
    """Append-only repository; no update/delete methods are intentionally provided."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def append(self, event: AuditEventInput) -> AuditEventRecord:
        safe_event = event.model_copy(update={
            "actor": redact_metadata(event.actor),
            "correlation": redact_metadata(event.correlation),
            "source": redact_metadata(event.source),
            "data": redact_metadata(event.data),
        })
        async with self._sessions() as session, session.begin():
            head = await session.scalar(
                select(AuditChainHeadRow)
                .where(AuditChainHeadRow.tenant_id == safe_event.tenant_id)
                .with_for_update()
            )
            if head is None:
                head = AuditChainHeadRow(
                    tenant_id=safe_event.tenant_id,
                    sequence_number=0,
                    last_hash=ZERO_HASH,
                )
                session.add(head)
                await session.flush()
            sequence = head.sequence_number + 1
            previous_hash = head.last_hash
            payload = _event_payload(safe_event)
            event_hash = _calculate_hash(payload, sequence, previous_hash)
            row = AuditEventRow(
                **payload,
                sequence_number=sequence,
                previous_hash=previous_hash,
                event_hash=event_hash,
                signature_key_id=None,
            )
            session.add(row)
            head.sequence_number = sequence
            head.last_hash = event_hash
            await session.flush()
            result = _record_from_row(row)
        return result

    async def list_events(
        self, tenant_id: str, *, limit: int = 100, start_epoch: int | None = None
    ) -> tuple[AuditEventRecord, ...]:
        if limit < 1 or limit > 1000:
            raise ValueError("Audit page limit must be between 1 and 1000.")
        statement = select(AuditEventRow).where(AuditEventRow.tenant_id == tenant_id)
        if start_epoch is not None:
            statement = statement.where(AuditEventRow.occurred_at_epoch >= start_epoch)
        statement = statement.order_by(AuditEventRow.sequence_number.desc()).limit(limit)
        async with self._sessions() as session:
            rows = (await session.scalars(statement)).all()
            return tuple(_record_from_row(row) for row in rows)

    async def event_ids_exist(self, tenant_id: str, event_ids: tuple[str, ...]) -> bool:
        if not event_ids:
            return True
        async with self._sessions() as session:
            found = (
                await session.scalars(
                    select(AuditEventRow.event_id).where(
                        AuditEventRow.tenant_id == tenant_id,
                        AuditEventRow.event_id.in_(event_ids),
                    )
                )
            ).all()
            return set(found) == set(event_ids)

    async def verify_chain(self, tenant_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            rows = (
                await session.scalars(
                    select(AuditEventRow)
                    .where(AuditEventRow.tenant_id == tenant_id)
                    .order_by(AuditEventRow.sequence_number.asc())
                )
            ).all()
        expected_previous = ZERO_HASH
        expected_sequence = 1
        for row in rows:
            if row.sequence_number != expected_sequence or row.previous_hash != expected_previous:
                return {
                    "valid": False,
                    "event_count": len(rows),
                    "failed_sequence": row.sequence_number,
                    "reason": "Sequence or previous-hash mismatch.",
                }
            record = _record_from_row(row)
            expected_hash = _calculate_hash(_event_payload(record), row.sequence_number, row.previous_hash)
            if expected_hash != row.event_hash:
                return {
                    "valid": False,
                    "event_count": len(rows),
                    "failed_sequence": row.sequence_number,
                    "reason": "Event hash mismatch.",
                }
            expected_previous = row.event_hash
            expected_sequence += 1
        async with self._sessions() as session:
            head = await session.get(AuditChainHeadRow, tenant_id)
        if head is None and not rows:
            return {
                "valid": True,
                "event_count": 0,
                "failed_sequence": None,
                "last_hash": ZERO_HASH,
            }
        if head is None or head.sequence_number != len(rows) or head.last_hash != expected_previous:
            return {
                "valid": False,
                "event_count": len(rows),
                "failed_sequence": len(rows) or 1,
                "reason": "Stored chain head does not match the verified event sequence.",
            }
        return {
            "valid": True,
            "event_count": len(rows),
            "failed_sequence": None,
            "last_hash": expected_previous,
        }


class AuditService:
    def __init__(self, repository: SQLAlchemyAuditRepository) -> None:
        self._repository = repository

    async def record(self, event: AuditEventInput) -> AuditEventRecord:
        return await self._repository.append(event)

    async def verify_tenant_chain(self, tenant_id: str) -> dict[str, Any]:
        return await self._repository.verify_chain(tenant_id)

    async def export_events(
        self, tenant_id: str, *, limit: int = 1000
    ) -> list[dict[str, Any]]:
        events = await self._repository.list_events(tenant_id, limit=limit)
        return [event.model_dump(mode="json") for event in events]
