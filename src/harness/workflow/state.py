"""Serializable workflow state.

Business task records remain owned by the application database. This state is the
minimum working context required to continue one graph execution.
"""

from operator import add
from typing import Annotated, TypedDict


class WorkflowEvent(TypedDict):
    stage: str
    message: str


class WorkflowState(TypedDict, total=False):
    task_id: str
    tenant_id: str
    requester_id: str
    instruction: str
    authorization_effect: str
    status: str
    plan_summary: str
    failure_reason: str
    events: Annotated[list[WorkflowEvent], add]
