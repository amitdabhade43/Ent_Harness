import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from harness.persistence.models import Base
from harness.specialists.workspace import (
    SkillValidationError,
    SpecialistSkillService,
    SpecialistWorkspaceService,
    TaskContextSummary,
    WorkspaceOwnershipDenied,
    validate_artifact_path,
)


@pytest.fixture
async def sessions():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_task_workspace_is_persistent_versioned_and_owner_scoped(sessions):
    workspace = SpecialistWorkspaceService(sessions)
    saved = await workspace.put_artifact(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-1",
        path="plan/steps.md", kind="plan", content="Inventory first.",
    )
    assert saved["version"] == 1
    updated = await workspace.put_artifact(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-1",
        path="plan/steps.md", kind="plan", content="Inventory then verify.",
    )
    assert updated["version"] == 2
    loaded = await workspace.get_artifact(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-1",
        path="plan/steps.md",
    )
    assert loaded["content"] == "Inventory then verify."
    with pytest.raises(WorkspaceOwnershipDenied):
        await workspace.get_artifact(
            tenant_id="tenant-a", principal_id="tech-2", task_id="task-1",
            path="plan/steps.md",
        )


@pytest.mark.asyncio
async def test_workspace_redacts_secrets_and_rejects_path_traversal(sessions):
    workspace = SpecialistWorkspaceService(sessions)
    saved = await workspace.put_artifact(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-1",
        path="notes/context.md", kind="note",
        content="Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123456789",
    )
    assert "[REDACTED]" in saved["content"]
    with pytest.raises(ValueError):
        validate_artifact_path("../outside.txt")
    with pytest.raises(ValueError):
        validate_artifact_path("secrets/token.txt")


@pytest.mark.asyncio
async def test_context_summary_has_factual_fields_and_revision(sessions):
    workspace = SpecialistWorkspaceService(sessions)
    summary = TaskContextSummary(
        objective="Find a device's assigned user.",
        confirmed_entities=["device:123"],
        completed_steps=["Device inventory was read."],
        evidence_refs=["workspace://task-1/evidence/device.json"],
        pending_questions=["Confirm whether the identity is unambiguous."],
        approval_status="not_required",
        continuation_notes="Continue with read-only identity lookup.",
    )
    first = await workspace.put_summary(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-1", summary=summary,
    )
    second = await workspace.put_summary(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-1", summary=summary,
    )
    assert first["revision"] == 1
    assert second["revision"] == 2
    assert second["summary"]["objective"] == summary.objective


@pytest.mark.asyncio
async def test_skills_are_tenant_scoped_versioned_and_selectively_resolved(sessions):
    skills = SpecialistSkillService(sessions)
    first = await skills.upsert(
        tenant_id="tenant-a", actor_id="owner-1", skill_id="device-inventory",
        specialist_id="inventory", display_name="Device inventory",
        description="Read-only inventory workflow.",
        content="# Device inventory\nUse reviewed read-only device tools.",
        enabled=True,
    )
    second = await skills.upsert(
        tenant_id="tenant-a", actor_id="owner-1", skill_id="device-inventory",
        specialist_id="inventory", display_name="Device inventory",
        description="Read-only inventory workflow.",
        content="# Device inventory\nUse reviewed device tools and return evidence.",
        enabled=True,
    )
    assert first["version"] == 1
    assert second["version"] == 2
    resolved = await skills.resolve(
        tenant_id="tenant-a", specialist_id="inventory",
        skill_ids=("device-inventory",),
    )
    assert resolved["authority"] == "guidance_only"
    assert resolved["skills"][0]["version"] == 2
    with pytest.raises(SkillValidationError):
        await skills.resolve(
            tenant_id="tenant-b", specialist_id="inventory",
            skill_ids=("device-inventory",),
        )


@pytest.mark.asyncio
async def test_skill_documents_reject_secret_material(sessions):
    skills = SpecialistSkillService(sessions)
    with pytest.raises(SkillValidationError):
        await skills.upsert(
            tenant_id="tenant-a", actor_id="owner-1", skill_id="unsafe-skill",
            specialist_id="automation", display_name="Unsafe",
            description="Must be rejected.",
            content="Store this password=correcthorsebatterystaple",
            enabled=True,
        )
