"""Persistent idempotency and execution outcome repository."""

import time
from uuid import uuid4

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.admin.service import _append_audit, _flush_pending_audit
from harness.persistence.models import ExecutionRow
from harness.security.models import PrincipalContext


class IdempotencyConflict(RuntimeError):
    pass


class ExecutionAlreadyStarted(RuntimeError):
    pass


class ExecutionSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    execution_id: str
    tenant_id: str
    idempotency_key: str
    action_id: str
    action_hash: str
    tool_id: str
    status: str
    result: dict | None = None
    external_reference: str | None = None
    failure_reason: str | None = None


def _snapshot(row: ExecutionRow) -> ExecutionSnapshot:
    return ExecutionSnapshot(
        execution_id=row.execution_id, tenant_id=row.tenant_id,
        idempotency_key=row.idempotency_key, action_id=row.action_id,
        action_hash=row.action_hash, tool_id=row.tool_id, status=row.status,
        result=row.result_json, external_reference=row.external_reference,
        failure_reason=row.failure_reason,
    )


class SQLAlchemyExecutionRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def lookup(self, tenant_id: str, idempotency_key: str) -> ExecutionSnapshot | None:
        async with self._sessions() as session:
            row = await session.scalar(
                select(ExecutionRow).where(
                    ExecutionRow.tenant_id == tenant_id,
                    ExecutionRow.idempotency_key == idempotency_key,
                )
            )
            return _snapshot(row) if row else None

    async def start(
        self, *, tenant_id: str, idempotency_key: str, action_id: str,
        action_hash: str, tool_id: str, now_epoch: int | None = None,
    ) -> ExecutionSnapshot:
        now = now_epoch if now_epoch is not None else int(time.time())
        try:
            async with self._sessions() as session, session.begin():
                existing = await session.scalar(
                    select(ExecutionRow).where(
                        ExecutionRow.tenant_id == tenant_id,
                        ExecutionRow.idempotency_key == idempotency_key,
                    ).with_for_update()
                )
                if existing:
                    return self._resolve(existing, action_hash)
                row = ExecutionRow(
                    execution_id=str(uuid4()), tenant_id=tenant_id,
                    idempotency_key=idempotency_key, action_id=action_id,
                    action_hash=action_hash, tool_id=tool_id, status="running",
                    created_at_epoch=now, updated_at_epoch=now,
                )
                session.add(row)
                await session.flush()
                return _snapshot(row)
        except IntegrityError as exc:
            existing = await self.lookup(tenant_id, idempotency_key)
            if existing is None:
                raise
            if existing.action_hash != action_hash:
                raise IdempotencyConflict("Idempotency key is already bound to different parameters.") from exc
            if existing.status in {"completed", "accepted"}:
                return existing
            raise ExecutionAlreadyStarted(f"Execution is already {existing.status}.") from exc

    @staticmethod
    def _resolve(row: ExecutionRow, action_hash: str) -> ExecutionSnapshot:
        if row.action_hash != action_hash:
            raise IdempotencyConflict("Idempotency key is already bound to different parameters.")
        if row.status in {"completed", "accepted"}:
            return _snapshot(row)
        raise ExecutionAlreadyStarted(f"Execution is already {row.status}.")

    async def complete(
        self, *, execution_id: str, result: dict, external_reference: str | None,
        now_epoch: int | None = None,
        status: str = "completed",
        audit_principal: PrincipalContext | None = None,
    ) -> None:
        if status not in {"completed", "accepted"}:
            raise ValueError("Execution completion status must be completed or accepted.")
        now = now_epoch if now_epoch is not None else int(time.time())
        async with self._sessions() as session, session.begin():
            row = await session.get(ExecutionRow, execution_id, with_for_update=True)
            if row is None or row.status != "running":
                raise ExecutionAlreadyStarted("Execution is not in the running state.")
            row.status = status
            row.result_json = result
            row.external_reference = external_reference
            row.updated_at_epoch = now
            if audit_principal is not None:
                event_type = (
                    "automation.script.submitted"
                    if status == "accepted"
                    else "execution.completed"
                )
                _append_audit(
                    session, audit_principal,
                    event_type=event_type,
                    resource_type="execution",
                    resource_id=execution_id,
                    changed_fields=["status", "tool_id", "action_id"],
                )
                await _flush_pending_audit(session)

    async def get_for_tenant(
        self, tenant_id: str, execution_id: str
    ) -> ExecutionSnapshot | None:
        async with self._sessions() as session:
            row = await session.scalar(
                select(ExecutionRow).where(
                    ExecutionRow.tenant_id == tenant_id,
                    ExecutionRow.execution_id == execution_id,
                )
            )
            return _snapshot(row) if row else None

    async def record_activity_status(
        self,
        *,
        tenant_id: str,
        execution_id: str,
        status: str,
        evidence: dict,
        audit_principal: PrincipalContext,
        now_epoch: int | None = None,
    ) -> ExecutionSnapshot:
        if status not in {"running", "completed", "failed"}:
            raise ValueError("Activity reconciliation status is invalid.")
        now = now_epoch if now_epoch is not None else int(time.time())
        async with self._sessions() as session, session.begin():
            row = await session.scalar(
                select(ExecutionRow).where(
                    ExecutionRow.tenant_id == tenant_id,
                    ExecutionRow.execution_id == execution_id,
                ).with_for_update()
            )
            if row is None:
                raise LookupError("Execution was not found in this tenant.")
            if row.status not in {"accepted", "running", "unknown"}:
                return _snapshot(row)
            if row.status == status:
                return _snapshot(row)
            row.status = status
            result = dict(row.result_json or {})
            result["activity_reconciliation"] = evidence
            row.result_json = result
            if status == "completed":
                row.failure_reason = None
            row.updated_at_epoch = now
            _append_audit(
                session, audit_principal,
                event_type="automation.script.activity_reconciled",
                resource_type="execution",
                resource_id=execution_id,
                changed_fields=["status", "activity_reconciliation"],
            )
            await _flush_pending_audit(session)
            await session.flush()
            return _snapshot(row)

    async def mark_unknown(
        self, *, execution_id: str, reason: str, status: str = "unknown",
        result: dict | None = None,
        now_epoch: int | None = None,
        audit_principal: PrincipalContext | None = None,
    ) -> None:
        now = now_epoch if now_epoch is not None else int(time.time())
        async with self._sessions() as session, session.begin():
            row = await session.get(ExecutionRow, execution_id, with_for_update=True)
            if row is None:
                return
            if row.status == "running":
                row.status = status
                row.failure_reason = reason[:4000]
                if result is not None:
                    row.result_json = result
                row.updated_at_epoch = now
                if audit_principal is not None:
                    _append_audit(
                        session, audit_principal,
                        event_type="automation.script.submission_unknown",
                        resource_type="execution",
                        resource_id=execution_id,
                        changed_fields=["status", "failure_reason"],
                    )
                    await _flush_pending_audit(session)
