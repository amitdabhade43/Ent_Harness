import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from harness.events.service import (
    TaskEventError,
    TaskEventNotFound,
    TaskEventOwnershipDenied,
    TaskEventService,
)
from harness.persistence.models import Base


@pytest.fixture
async def sessions():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_task_events_are_persisted_with_monotonic_sequences_and_replay(sessions):
    service = TaskEventService(sessions)
    started = await service.append_event(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-1",
        event_type="RUN_STARTED",
        payload={"threadId": "task-1", "runId": "run-1", "protocolVersion": "1.0"},
    )
    step = await service.append_event(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-1",
        event_type="STEP_STARTED",
        payload={"stepName": "specialist:inventory", "subagentRunId": "child-1"},
    )
    custom = await service.append_event(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-1",
        event_type="CUSTOM",
        payload={
            "name": "harness.specialist.status",
            "value": {"specialistId": "inventory", "status": "running"},
        },
    )
    finished = await service.append_event(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-1",
        event_type="RUN_FINISHED",
        payload={"threadId": "task-1", "runId": "run-1", "result": {"status": "succeeded"}},
    )
    assert [started["sequence"], step["sequence"], custom["sequence"], finished["sequence"]] == [1, 2, 3, 4]
    replay = await service.list_events(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-1",
        after_sequence=1, limit=10,
    )
    assert [item["sequence"] for item in replay["items"]] == [2, 3, 4]
    assert replay["last_sequence"] == 4
    assert replay["items"][1]["event"]["name"] == "harness.specialist.status"


@pytest.mark.asyncio
async def test_task_events_enforce_owner_and_tenant_isolation(sessions):
    service = TaskEventService(sessions)
    await service.append_event(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-2",
        event_type="RUN_STARTED",
        payload={"threadId": "task-2", "runId": "run-2", "protocolVersion": "1.0"},
    )
    with pytest.raises(TaskEventOwnershipDenied):
        await service.list_events(
            tenant_id="tenant-a", principal_id="tech-2", task_id="task-2",
        )
    # Another tenant cannot see the task stream or its sequence head.
    page = await service.list_events(
        tenant_id="tenant-b", principal_id="tech-1", task_id="task-2",
    )
    assert page["items"] == []
    assert page["last_sequence"] == 0
    with pytest.raises(TaskEventOwnershipDenied):
        await service.append_event(
            tenant_id="tenant-a", principal_id="tech-2", task_id="task-2",
            event_type="CUSTOM",
            payload={"name": "harness.test.event", "value": {"ok": True}},
        )


@pytest.mark.asyncio
async def test_task_stream_must_begin_with_run_started(sessions):
    service = TaskEventService(sessions)
    with pytest.raises(TaskEventNotFound):
        await service.append_event(
            tenant_id="tenant-a", principal_id="tech-1", task_id="task-3",
            event_type="STEP_STARTED", payload={"stepName": "specialist:inventory"},
        )


@pytest.mark.asyncio
async def test_task_events_reject_unapproved_event_families_and_bad_custom_names(sessions):
    service = TaskEventService(sessions)
    with pytest.raises(TaskEventError):
        await service.append_event(
            tenant_id="tenant-a", principal_id="tech-1", task_id="task-4",
            event_type="REASONING",
            payload={"content": "private reasoning"},
        )
    with pytest.raises(TaskEventError):
        await service.append_event(
            tenant_id="tenant-a", principal_id="tech-1", task_id="task-4",
            event_type="RUN_STARTED",
            payload={"threadId": "wrong", "runId": "run-4"},
        )
    await service.append_event(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-4",
        event_type="RUN_STARTED",
        payload={"threadId": "task-4", "runId": "run-4", "protocolVersion": "1.0"},
    )
    with pytest.raises(TaskEventError):
        await service.append_event(
            tenant_id="tenant-a", principal_id="tech-1", task_id="task-4",
            event_type="CUSTOM",
            payload={"name": "arbitrary.custom", "value": {}},
        )


@pytest.mark.asyncio
async def test_task_event_payloads_are_scrubbed_and_bounded(sessions):
    service = TaskEventService(sessions)
    await service.append_event(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-5",
        event_type="RUN_STARTED",
        payload={"threadId": "task-5", "runId": "run-5", "protocolVersion": "1.0"},
    )
    row = await service.append_event(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-5",
        event_type="CUSTOM",
        payload={
            "name": "harness.evidence.summary",
            "value": {
                "deviceId": 42,
                "email": "person@example.com",
                "access_token": "Bearer supersecretvalueabcdefghijklmnop",
                "summary": "Bearer abcdefghijklmnopqrstuvwxyz0123456789",
            },
        },
    )
    value = row["event"]["value"]
    assert value["deviceId"] == 42
    assert value["email"] == "[REDACTED]"
    assert value["access_token"] == "[REDACTED]"
    assert "[REDACTED]" in value["summary"]
    with pytest.raises(TaskEventError, match="48 KiB"):
        await service.append_event(
            tenant_id="tenant-a", principal_id="tech-1", task_id="task-5",
            event_type="CUSTOM",
            payload={"name": "harness.large.payload", "value": {"data": "x" * (60 * 1024)}},
        )


@pytest.mark.asyncio
async def test_task_event_list_enforces_cursor_and_page_bounds(sessions):
    service = TaskEventService(sessions)
    with pytest.raises(TaskEventError):
        await service.list_events(
            tenant_id="tenant-a", principal_id="tech-1", task_id="task-6",
            after_sequence=-1,
        )
    with pytest.raises(TaskEventError):
        await service.list_events(
            tenant_id="tenant-a", principal_id="tech-1", task_id="task-6",
            limit=201,
        )



@pytest.mark.asyncio
async def test_approval_activity_can_start_its_own_task_event_stream(sessions):
    service = TaskEventService(sessions)
    event = await service.append_event(
        tenant_id="tenant-a", principal_id="tech-1", task_id="access-task-1",
        event_type="CUSTOM",
        payload={
            "name": "harness.approval.required",
            "value": {
                "approvalId": "approval-1",
                "status": "pending",
                "actionSummary": "Add access to a device.",
            },
        },
    )
    assert event["sequence"] == 1
    replay = await service.list_events(
        tenant_id="tenant-a", principal_id="tech-1", task_id="access-task-1",
    )
    assert replay["items"][0]["event"]["name"] == "harness.approval.required"


@pytest.mark.asyncio
async def test_server_owns_event_type_and_timestamp_fields(sessions):
    service = TaskEventService(sessions)
    event = await service.append_event(
        tenant_id="tenant-a", principal_id="tech-1", task_id="task-7",
        event_type="RUN_STARTED",
        payload={
            "threadId": "task-7", "runId": "run-7",
            "type": "RUN_ERROR", "timestamp": 1,
        },
    )
    assert event["event"]["type"] == "RUN_STARTED"
    assert event["event"]["timestamp"] > 1
