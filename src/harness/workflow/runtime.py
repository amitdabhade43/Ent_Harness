"""Application service for invoking task workflows."""

from langgraph.graph.state import CompiledStateGraph

from harness.security.models import AuthorizationDecision
from harness.workflow.state import WorkflowState


class TaskRuntime:
    """Invoke one workflow using an application-owned task and decision context."""

    def __init__(self, graph: CompiledStateGraph) -> None:
        self._graph = graph

    async def run(
        self,
        *,
        task_id: str,
        tenant_id: str,
        requester_id: str,
        instruction: str,
        authorization: AuthorizationDecision,
    ) -> WorkflowState:
        if not task_id or not tenant_id or not requester_id:
            raise ValueError("task_id, tenant_id, and requester_id are required")
        initial_state: WorkflowState = {
            "task_id": task_id,
            "tenant_id": tenant_id,
            "requester_id": requester_id,
            "instruction": instruction,
            "authorization_effect": authorization.effect,
            "status": "RECEIVED",
            "events": [],
        }
        # Tenant-qualified thread IDs avoid checkpoint collisions across tenants.
        config = {"configurable": {"thread_id": f"{tenant_id}:{task_id}"}}
        return await self._graph.ainvoke(initial_state, config)
