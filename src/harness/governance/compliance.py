"""Evidence-linked compliance control and assessment management."""

import time
from typing import ClassVar, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.governance.audit import SQLAlchemyAuditRepository
from harness.persistence.models import ComplianceAssessmentRow, ComplianceControlRow
from harness.security.models import PrincipalContext


ComplianceStatus = Literal[
    "compliant", "non_compliant", "partially_implemented", "exception", "not_assessed"
]


class ComplianceControl(BaseModel):
    model_config = ConfigDict(frozen=True)

    framework: str
    control_id: str
    title: str
    owner: str
    description: str
    evidence_requirements: tuple[str, ...] = ()


class ComplianceAssessment(BaseModel):
    assessment_id: str
    tenant_id: str
    framework: str
    control_id: str
    status: ComplianceStatus
    evidence_event_ids: tuple[str, ...]
    assessed_by: str
    assessed_at_epoch: int
    notes: str | None = None


class ComplianceService:
    """Controls are admin-managed; assessments require explicit governance roles."""

    ADMIN_ROLES: ClassVar[set[str]] = {
        "platform-owner", "compliance-admin", "security-admin"
    }

    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        audit_repository: SQLAlchemyAuditRepository,
    ) -> None:
        self._sessions = sessions
        self._audit = audit_repository

    @staticmethod
    def _require_admin(principal: PrincipalContext) -> None:
        if not principal.authenticated or not ComplianceService.ADMIN_ROLES.intersection(principal.roles):
            raise PermissionError("An authenticated compliance administrator is required.")

    async def register_control(
        self, *, principal: PrincipalContext, control: ComplianceControl
    ) -> ComplianceControl:
        self._require_admin(principal)
        async with self._sessions() as session, session.begin():
            existing = await session.get(
                ComplianceControlRow,
                {"framework": control.framework, "control_id": control.control_id},
            )
            if existing:
                raise ValueError("Compliance control already exists; use a versioned update workflow.")
            session.add(ComplianceControlRow(
                framework=control.framework,
                control_id=control.control_id,
                title=control.title,
                owner=control.owner,
                description=control.description,
                evidence_requirements=list(control.evidence_requirements),
            ))
        return control

    async def record_assessment(
        self,
        *,
        principal: PrincipalContext,
        framework: str,
        control_id: str,
        status: ComplianceStatus,
        evidence_event_ids: tuple[str, ...],
        notes: str | None = None,
        now_epoch: int | None = None,
    ) -> ComplianceAssessment:
        self._require_admin(principal)
        if status == "compliant" and not evidence_event_ids:
            raise ValueError("A compliant assessment must cite at least one evidence event.")
        if not await self._audit.event_ids_exist(principal.tenant_id, evidence_event_ids):
            raise ValueError("One or more evidence events are missing or belong to another tenant.")
        assessed_at = now_epoch if now_epoch is not None else int(time.time())
        assessment = ComplianceAssessment(
            assessment_id=str(uuid4()),
            tenant_id=principal.tenant_id,
            framework=framework,
            control_id=control_id,
            status=status,
            evidence_event_ids=evidence_event_ids,
            assessed_by=principal.principal_id,
            assessed_at_epoch=assessed_at,
            notes=notes,
        )
        async with self._sessions() as session, session.begin():
            control = await session.get(
                ComplianceControlRow,
                {"framework": framework, "control_id": control_id},
            )
            if control is None:
                raise LookupError("Compliance control is not registered.")
            session.add(ComplianceAssessmentRow(
                assessment_id=assessment.assessment_id,
                tenant_id=assessment.tenant_id,
                framework=assessment.framework,
                control_id=assessment.control_id,
                status=assessment.status,
                evidence_event_ids=list(assessment.evidence_event_ids),
                assessed_by=assessment.assessed_by,
                assessed_at_epoch=assessment.assessed_at_epoch,
                notes=assessment.notes,
            ))
        return assessment

    async def list_assessments(
        self, tenant_id: str, *, framework: str | None = None
    ) -> tuple[ComplianceAssessment, ...]:
        statement = select(ComplianceAssessmentRow).where(
            ComplianceAssessmentRow.tenant_id == tenant_id
        )
        if framework:
            statement = statement.where(ComplianceAssessmentRow.framework == framework)
        statement = statement.order_by(ComplianceAssessmentRow.assessed_at_epoch.desc())
        async with self._sessions() as session:
            rows = (await session.scalars(statement)).all()
            return tuple(ComplianceAssessment(
                assessment_id=row.assessment_id,
                tenant_id=row.tenant_id,
                framework=row.framework,
                control_id=row.control_id,
                status=row.status,
                evidence_event_ids=tuple(row.evidence_event_ids),
                assessed_by=row.assessed_by,
                assessed_at_epoch=row.assessed_at_epoch,
                notes=row.notes,
            ) for row in rows)
