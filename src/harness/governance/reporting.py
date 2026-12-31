"""Read-only operational reporting over persisted governance events."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.persistence.models import AuditEventRow


class ReportingService:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def audit_summary(
        self, tenant_id: str, *, start_epoch: int | None = None, end_epoch: int | None = None
    ) -> dict:
        base = select(AuditEventRow).where(AuditEventRow.tenant_id == tenant_id)
        if start_epoch is not None:
            base = base.where(AuditEventRow.occurred_at_epoch >= start_epoch)
        if end_epoch is not None:
            base = base.where(AuditEventRow.occurred_at_epoch < end_epoch)
        async with self._sessions() as session:
            total = await session.scalar(
                select(func.count()).select_from(base.subquery())
            )
            type_rows = (
                await session.execute(
                    select(AuditEventRow.event_type, func.count())
                    .where(AuditEventRow.tenant_id == tenant_id)
                    .group_by(AuditEventRow.event_type)
                )
            ).all()
            outcome_rows = (
                await session.execute(
                    select(AuditEventRow.outcome, func.count())
                    .where(AuditEventRow.tenant_id == tenant_id)
                    .group_by(AuditEventRow.outcome)
                )
            ).all()
        return {
            "tenant_id": tenant_id,
            "total_events": int(total or 0),
            "by_event_type": {key: int(value) for key, value in type_rows},
            "by_outcome": {key: int(value) for key, value in outcome_rows},
            "filters": {"start_epoch": start_epoch, "end_epoch": end_epoch},
        }
