import pytest
from langgraph.checkpoint.memory import InMemorySaver

from harness.security.models import AuthorizationDecision
from harness.workflow.graph import build_workflow
from harness.workflow.runtime import TaskRuntime


def decision(effect: str) -> AuthorizationDecision:
    return AuthorizationDecision(
        effect=effect,
        reason_code="test",
        reason="test decision",
        policy_version="test-v1",
        required_permission="device:read",
    )


@pytest.mark.asyncio
async def test_allowed_workflow_stops_before_external_execution() -> None:
    runtime = TaskRuntime(build_workflow(InMemorySaver()))
    result = await runtime.run(
        task_id="task-1",
        tenant_id="tenant-a",
        requester_id="tech-1",
        instruction="List managed devices",
        authorization=decision("ALLOW"),
    )
    assert result["status"] == "AUTHORIZING"
    assert result["events"][-1]["stage"] == "authorization_passed"


@pytest.mark.asyncio
async def test_approval_required_workflow_pauses_without_execution() -> None:
    runtime = TaskRuntime(build_workflow(InMemorySaver()))
    result = await runtime.run(
        task_id="task-2",
        tenant_id="tenant-a",
        requester_id="tech-1",
        instruction="Change a device setting",
        authorization=decision("REQUIRE_APPROVAL"),
    )
    assert result["status"] == "AWAITING_APPROVAL"


@pytest.mark.asyncio
async def test_denied_workflow_never_reaches_execution() -> None:
    runtime = TaskRuntime(build_workflow(InMemorySaver()))
    result = await runtime.run(
        task_id="task-3",
        tenant_id="tenant-a",
        requester_id="tech-1",
        instruction="Delete a device",
        authorization=decision("DENY"),
    )
    assert result["status"] == "FAILED"
    assert result["events"][-1]["stage"] == "authorization_denied"
