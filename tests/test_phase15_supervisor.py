import asyncio

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from harness.persistence.models import Base
from harness.security.models import AuthorizationPolicy, PrincipalContext
from harness.specialists.registry import SpecialistProfile
from harness.specialists.supervisor import (
    BoundedSpecialistSupervisor,
    SpecialistPlanDenied,
    SpecialistTaskPlan,
)
from harness.specialists.workspace import WorkspaceNotFound


class FakeConfiguration:
    async def resolve_principal(self, principal):
        return principal

    async def resolve_authorization_policy(self, principal):
        return AuthorizationPolicy(
            version="p1",
            direct_permissions_by_principal={principal.principal_id: ("device:read",)},
            resource_scopes_by_principal={principal.principal_id: ("1", "device-1")},
        )

    async def list_enabled_specialists(self, tenant_id):
        return (
            SpecialistProfile(
                specialist_id="inventory", display_name="Inventory",
                responsibility="Read inventory", execution_mode="deterministic",
                allowed_tool_ids=("ninjaone.devices.list", "ninjaone.device.get"),
                enabled=True, max_tool_calls=5,
            ),
        )

    async def resolve_tool_contract(self, principal, tool_id):
        from types import SimpleNamespace
        if tool_id == "ninjaone.devices.list":
            return SimpleNamespace(risk="read", resource_ref_field=None, resource_scope_required=False)
        if tool_id == "ninjaone.device.get":
            return SimpleNamespace(risk="read", resource_ref_field="device_id", resource_scope_required=True)
        if tool_id == "ninjaone.automation.script.run":
            return SimpleNamespace(risk="high", resource_ref_field="device_id", resource_scope_required=True)
        raise LookupError(tool_id)


class FakeGateway:
    def __init__(self):
        self.calls = []

    async def invoke(self, **kwargs):
        self.calls.append(kwargs)
        return {"tool_id": kwargs["tool_id"], "result": {"items": [{"id": 1}]}}


class SlowGateway(FakeGateway):
    async def invoke(self, **kwargs):
        payload = kwargs.get("payload", {})
        if payload.get("device_id") == 1:
            await asyncio.sleep(1.08)
        return await super().invoke(**kwargs)


class FakeWorkspace:
    async def get_artifact(self, **kwargs):
        return {
            "path": kwargs["path"], "kind": "evidence",
            "version": 1, "content": "confirmed asset",
        }

    async def get_summary(self, **kwargs):
        raise WorkspaceNotFound("not found")

    async def put_artifact(self, **kwargs):
        return {
            "path": kwargs["path"], "kind": kwargs["kind"],
            "version": 1, "content": kwargs["content"],
        }


class FakeTaskEventWriter:
    def __init__(self):
        self.items = []

    async def append_event(self, **kwargs):
        self.items.append({
            "event_type": kwargs["event_type"],
            "payload": kwargs["payload"],
        })
        return {"sequence": len(self.items)}


class FakeSkills:
    async def resolve(self, **kwargs):
        return {"skills": [{
            "skill_id": "inventory-basics",
            "content": "Use read-only inventory.",
        }]}


@pytest.fixture
async def lifecycle():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    from harness.specialists.supervisor import DatabaseSpecialistLifecycleStore
    yield DatabaseSpecialistLifecycleStore(sessions)
    await engine.dispose()


def principal():
    return PrincipalContext(
        principal_id="tech-1", tenant_id="tenant-a",
        principal_type="technician", roles=("helpdesk",), authenticated=True,
    )


def service(lifecycle, gateway=None, **kwargs):
    return BoundedSpecialistSupervisor(
        configuration=FakeConfiguration(), gateway=gateway or FakeGateway(),
        lifecycle=lifecycle, skills=FakeSkills(), workspace=FakeWorkspace(), **kwargs,
    )


@pytest.mark.asyncio
async def test_supervisor_dispatches_read_only_children_with_fresh_context(lifecycle):
    gateway = FakeGateway()
    runtime = service(lifecycle, gateway)
    result = await runtime.run(
        principal=principal(), task_id="task-1",
        plan=SpecialistTaskPlan(
            objective="Inventory evidence",
            children=(
                {
                    "specialist_id": "inventory", "instruction": "Read device inventory.",
                    "tool_calls": [{"tool_id": "ninjaone.devices.list", "payload": {}}],
                    "skill_ids": ["inventory-basics"], "parallel": True,
                },
                {
                    "specialist_id": "inventory", "instruction": "Read a known device.",
                    "tool_calls": [{"tool_id": "ninjaone.device.get", "payload": {"device_id": 1}}],
                    "facts": {"source": "explicit user-supplied identifier"},
                    "parallel": True,
                },
            ),
        ),
    )
    assert result["status"] == "succeeded"
    assert len(gateway.calls) == 2
    assert all(call["tool_id"] != "ninjaone.automation.script.run" for call in gateway.calls)
    events = await runtime.list_events(
        tenant_id="tenant-a", task_id="task-1", principal_id="tech-1",
    )
    assert [item["event_type"] for item in events].count("specialist.started") == 3
    assert any(item["event_type"] == "specialist.succeeded" for item in events)


@pytest.mark.asyncio
async def test_supervisor_rejects_write_tools_before_any_child_runs(lifecycle):
    gateway = FakeGateway()
    runtime = service(lifecycle, gateway)
    with pytest.raises(SpecialistPlanDenied):
        await runtime.run(
            principal=principal(), task_id="task-2",
            plan=SpecialistTaskPlan(
                objective="Run a script",
                children=({
                    "specialist_id": "inventory", "instruction": "Run a script.",
                    "tool_calls": [{
                        "tool_id": "ninjaone.automation.script.run",
                        "payload": {"device_id": 1},
                    }],
                },),
            ),
        )
    assert gateway.calls == []
    assert await runtime.list_events(
        tenant_id="tenant-a", task_id="task-2", principal_id="tech-1",
    ) == []


@pytest.mark.asyncio
async def test_supervisor_rejects_resource_outside_current_policy_scope(lifecycle):
    gateway = FakeGateway()
    runtime = service(lifecycle, gateway)
    with pytest.raises(SpecialistPlanDenied):
        await runtime.run(
            principal=principal(), task_id="task-3",
            plan=SpecialistTaskPlan(
                objective="Read device",
                children=({
                    "specialist_id": "inventory", "instruction": "Read device.",
                    "tool_calls": [{
                        "tool_id": "ninjaone.device.get",
                        "payload": {"device_id": 999},
                    }],
                },),
            ),
        )
    assert not gateway.calls


@pytest.mark.asyncio
async def test_parallel_child_timeout_does_not_cancel_sibling(lifecycle):
    gateway = SlowGateway()
    runtime = service(lifecycle, gateway)
    result = await runtime.run(
        principal=principal(), task_id="task-4",
        plan=SpecialistTaskPlan(
            objective="Inventory with one slow device read", timeout_seconds=2,
            children=(
                {
                    "specialist_id": "inventory", "instruction": "Slow lookup.",
                    "tool_calls": [{
                        "tool_id": "ninjaone.device.get", "payload": {"device_id": 1},
                    }],
                    "parallel": True,
                },
                {
                    "specialist_id": "inventory", "instruction": "Fast lookup.",
                    "tool_calls": [{
                        "tool_id": "ninjaone.devices.list", "payload": {},
                    }],
                    "parallel": True,
                },
            ),
        ),
    )
    assert {item["status"] for item in result["children"]} == {"succeeded"}
    assert len(gateway.calls) == 2


@pytest.mark.asyncio
async def test_child_timeout_is_recorded_and_sibling_continues(lifecycle):
    gateway = SlowGateway()
    runtime = service(lifecycle, gateway)
    result = await runtime.run(
        principal=principal(), task_id="task-5",
        plan=SpecialistTaskPlan(
            objective="Bound the child runtime", timeout_seconds=1,
            children=(
                {
                    "specialist_id": "inventory", "instruction": "Slow lookup.",
                    "tool_calls": [{
                        "tool_id": "ninjaone.device.get", "payload": {"device_id": 1},
                    }],
                },
                {
                    "specialist_id": "inventory", "instruction": "Fast lookup.",
                    "tool_calls": [{
                        "tool_id": "ninjaone.devices.list", "payload": {},
                    }],
                },
            ),
        ),
    )
    assert result["status"] == "partial_failure"
    assert [item["status"] for item in result["children"]] == ["timed_out", "succeeded"]


@pytest.mark.asyncio
async def test_supervisor_enforces_child_count_and_task_wide_tool_budget(lifecycle):
    gateway = FakeGateway()
    runtime = service(lifecycle, gateway, max_children=1)
    two_children = SpecialistTaskPlan(
        objective="Too many children",
        children=(
            {"specialist_id": "inventory", "instruction": "First", "tool_calls": [{"tool_id": "ninjaone.devices.list"}]},
            {"specialist_id": "inventory", "instruction": "Second", "tool_calls": [{"tool_id": "ninjaone.devices.list"}]},
        ),
    )
    with pytest.raises(SpecialistPlanDenied):
        await runtime.run(principal=principal(), task_id="task-6", plan=two_children)

    limited = service(lifecycle, gateway, max_total_tool_calls=1)
    result = await limited.run(
        principal=principal(), task_id="task-7",
        plan=SpecialistTaskPlan(
            objective="Budget is shared across children",
            children=(
                {"specialist_id": "inventory", "instruction": "First", "parallel": True,
                 "tool_calls": [{"tool_id": "ninjaone.devices.list"}]},
                {"specialist_id": "inventory", "instruction": "Second", "parallel": True,
                 "tool_calls": [{"tool_id": "ninjaone.devices.list"}]},
            ),
        ),
    )
    assert result["status"] == "partial_failure"
    assert sum(len(call.get("payload", {})) for call in gateway.calls) == 0
    assert len(gateway.calls) == 1



@pytest.mark.asyncio
async def test_supervisor_emits_agui_lifecycle_tool_evidence_and_performance_events(lifecycle):
    gateway = FakeGateway()
    task_events = FakeTaskEventWriter()
    runtime = BoundedSpecialistSupervisor(
        configuration=FakeConfiguration(), gateway=gateway,
        lifecycle=lifecycle, skills=FakeSkills(), workspace=FakeWorkspace(),
        task_events=task_events,
    )
    result = await runtime.run(
        principal=principal(), task_id="task-agui-1",
        plan=SpecialistTaskPlan(
            objective="Show inventory evidence",
            children=({
                "specialist_id": "inventory",
                "instruction": "Read inventory and return evidence.",
                "tool_calls": [{
                    "tool_id": "ninjaone.devices.list",
                    "payload": {},
                }],
            },),
        ),
    )
    assert result["status"] == "succeeded"
    event_types = [item["event_type"] for item in task_events.items]
    assert event_types[0] == "RUN_STARTED"
    assert "STEP_STARTED" in event_types
    assert "TOOL_CALL_START" in event_types
    assert "TOOL_CALL_END" in event_types
    assert "STEP_FINISHED" in event_types
    assert event_types[-1] == "RUN_FINISHED"
    custom = [item["payload"] for item in task_events.items if item["event_type"] == "CUSTOM"]
    names = {item["name"] for item in custom}
    assert "harness.specialist.status" in names
    assert "harness.evidence.table" in names
    assert "harness.performance.tool" in names
    evidence = next(item["value"] for item in custom if item["name"] == "harness.evidence.table")
    assert evidence["rows"] == [{"id": 1}]
    assert "email" not in evidence["columns"]
