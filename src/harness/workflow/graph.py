"""Small, deterministic LangGraph workflow skeleton.

This graph deliberately stops before executing external tools. Tool execution and
approval consumption are introduced in Phase 6 behind the authorization gateway.
"""

from typing import Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from harness.workflow.state import WorkflowState


def _plan(state: WorkflowState) -> dict:
    if not state.get("task_id") or not state.get("tenant_id") or not state.get("requester_id"):
        return {
            "status": "FAILED",
            "failure_reason": "Required task identity fields are missing.",
            "events": [{"stage": "planning", "message": "Task context validation failed."}],
        }
    return {
        "status": "AUTHORIZING",
        "plan_summary": "Intent captured; specialist planning is added in Phase 5.",
        "events": [{"stage": "planning", "message": "Task context prepared for authorization."}],
    }


def _authorized(state: WorkflowState) -> dict:
    return {
        "status": "AUTHORIZING",
        "events": [{
            "stage": "authorization_passed",
            "message": "Authorization gateway allowed the plan; no external action was executed.",
        }],
    }


def _await_approval(state: WorkflowState) -> dict:
    return {
        "status": "AWAITING_APPROVAL",
        "events": [{
            "stage": "awaiting_approval",
            "message": "Policy requires approval before any execution can proceed.",
        }],
    }


def _denied(state: WorkflowState) -> dict:
    return {
        "status": "FAILED",
        "failure_reason": "The enterprise authorization gateway denied the requested operation.",
        "events": [{
            "stage": "authorization_denied",
            "message": "Execution was not started because authorization was denied.",
        }],
    }


def _route(state: WorkflowState) -> Literal["authorized", "await_approval", "denied"]:
    effect = state.get("authorization_effect")
    if effect == "ALLOW":
        return "authorized"
    if effect == "REQUIRE_APPROVAL":
        return "await_approval"
    return "denied"


def build_workflow(checkpointer: BaseCheckpointSaver | None = None):
    """Compile the task graph with an optional LangGraph checkpointer."""

    builder = StateGraph(WorkflowState)
    builder.add_node("plan", _plan)
    builder.add_node("authorized", _authorized)
    builder.add_node("await_approval", _await_approval)
    builder.add_node("denied", _denied)
    builder.add_edge(START, "plan")
    builder.add_conditional_edges(
        "plan",
        _route,
        {
            "authorized": "authorized",
            "await_approval": "await_approval",
            "denied": "denied",
        },
    )
    builder.add_edge("authorized", END)
    builder.add_edge("await_approval", END)
    builder.add_edge("denied", END)
    return builder.compile(checkpointer=checkpointer)
