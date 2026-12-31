import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from harness.governance.audit import AuditEventInput, AuditService, SQLAlchemyAuditRepository
from harness.governance.compliance import ComplianceControl, ComplianceService
from harness.governance.reporting import ReportingService
from harness.persistence.models import AuditEventRow, Base
from harness.security.models import PrincipalContext


@pytest.fixture
async def governance():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    audit_repo = SQLAlchemyAuditRepository(sessions)
    yield sessions, AuditService(audit_repo), audit_repo
    await engine.dispose()


def admin():
    return PrincipalContext(
        principal_id="owner-1", tenant_id="tenant-a", principal_type="administrator",
        roles=("platform-owner",), authenticated=True,
    )


@pytest.mark.asyncio
async def test_audit_chain_redacts_secrets_and_verifies(governance):
    _, audit, _ = governance
    event = await audit.record(AuditEventInput(
        tenant_id="tenant-a",
        event_type="tool.invoked",
        actor={"principal_id": "tech-1"},
        correlation={"task_id": "task-1", "trace_id": "trace-1"},
        source={"component": "tool-gateway"},
        outcome="success",
        data={"device_name": "PC-01", "nested": {"client_secret": "do-not-store"}},
    ))
    assert event.data["nested"]["client_secret"] == "[REDACTED]"
    assert (await audit.verify_tenant_chain("tenant-a"))["valid"] is True


@pytest.mark.asyncio
async def test_audit_chain_detects_database_tampering(governance):
    sessions, audit, _ = governance
    event = await audit.record(AuditEventInput(
        tenant_id="tenant-a", event_type="approval.decided",
        actor={"principal_id": "admin-1"}, correlation={"task_id": "task-1", "trace_id": "trace-1"},
        source={"component": "approval-service"}, outcome="success", data={"decision": "approved"},
    ))
    async with sessions() as session, session.begin():
        await session.execute(
            update(AuditEventRow)
            .where(AuditEventRow.event_id == event.event_id)
            .values(data={"decision": "rejected"})
        )
    verification = await audit.verify_tenant_chain("tenant-a")
    assert verification["valid"] is False
    assert verification["reason"] == "Event hash mismatch."


@pytest.mark.asyncio
async def test_reports_are_tenant_scoped(governance):
    sessions, audit, _ = governance
    await audit.record(AuditEventInput(
        tenant_id="tenant-a", event_type="tool.invoked", actor={"principal_id": "tech-1"},
        correlation={"task_id": "task-1", "trace_id": "trace-1"},
        source={"component": "tool-gateway"}, outcome="success",
    ))
    await audit.record(AuditEventInput(
        tenant_id="tenant-b", event_type="tool.denied", actor={"principal_id": "tech-2"},
        correlation={"task_id": "task-2", "trace_id": "trace-2"},
        source={"component": "tool-gateway"}, outcome="denied",
    ))
    summary = await ReportingService(sessions).audit_summary("tenant-a")
    assert summary["total_events"] == 1
    assert summary["by_outcome"] == {"success": 1}


@pytest.mark.asyncio
async def test_compliance_assessment_requires_tenant_evidence(governance):
    sessions, audit, audit_repo = governance
    service = ComplianceService(sessions, audit_repo)
    owner = admin()
    await service.register_control(
        principal=owner,
        control=ComplianceControl(
            framework="CUSTOM", control_id="ACCESS-01", title="Access review",
            owner="Security", description="Review privileged tool access.",
            evidence_requirements=("access_review",),
        ),
    )
    with pytest.raises(ValueError):
        await service.record_assessment(
            principal=owner, framework="CUSTOM", control_id="ACCESS-01",
            status="compliant", evidence_event_ids=(),
        )
    evidence = await audit.record(AuditEventInput(
        tenant_id="tenant-a", event_type="access.review.completed",
        actor={"principal_id": "owner-1"},
        correlation={"task_id": "review-1", "trace_id": "trace-3"},
        source={"component": "access-governance"}, outcome="success",
        data={"review_id": "review-1"},
    ))
    assessment = await service.record_assessment(
        principal=owner, framework="CUSTOM", control_id="ACCESS-01",
        status="compliant", evidence_event_ids=(evidence.event_id,),
    )
    assert assessment.status == "compliant"
    assert len(await service.list_assessments("tenant-a")) == 1
