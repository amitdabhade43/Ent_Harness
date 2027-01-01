"""Bounded supervisor and least-privilege specialist execution runtime."""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from harness.security.models import PrincipalContext
from harness.events.service import TaskEventService
from harness.specialists.delegation import DelegationDenied, DelegationGrant, DelegationGuard
from harness.specialists.workspace import (
    SpecialistSkillService,
    SpecialistWorkspaceService,
    WorkspaceNotFound,
    sanitize_workspace_content,
    validate_task_id,
)


class SpecialistRuntimeError(RuntimeError):
    pass


class SpecialistRuntimeUnavailable(SpecialistRuntimeError):
    pass


class SpecialistPlanDenied(SpecialistRuntimeError):
    pass


class ToolCallSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tool_id: str = Field(min_length=3, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def reject_credential_inputs(self):
        def inspect(value: Any) -> None:
            if isinstance(value, dict):
                for key, nested in value.items():
                    if re.search(r"(?i)(access.?token|refresh.?token|client.?secret|password|authorization|private.?key)", str(key)):
                        raise ValueError("Specialist tool plans cannot carry credentials or bearer tokens.")
                    inspect(nested)
            elif isinstance(value, (list, tuple)):
                for nested in value:
                    inspect(nested)
        inspect(self.payload)
        return self


class ChildSpecialistTask(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    specialist_id: str = Field(min_length=2, max_length=96)
    instruction: str = Field(min_length=1, max_length=2000)
    tool_calls: tuple[ToolCallSpec, ...] = Field(min_length=1, max_length=30)
    skill_ids: tuple[str, ...] = Field(default=(), max_length=8)
    artifact_paths: tuple[str, ...] = Field(default=(), max_length=20)
    facts: dict[str, str] = Field(default_factory=dict, max_length=30)
    evidence_refs: tuple[str, ...] = Field(default=(), max_length=40)
    parallel: bool = False

    @field_validator("instruction")
    @classmethod
    def scrub_instruction(cls, value: str) -> str:
        return sanitize_workspace_content(value[:2000])

    @field_validator("facts")
    @classmethod
    def scrub_facts(cls, value: dict[str, str]) -> dict[str, str]:
        return {str(key)[:128]: sanitize_workspace_content(str(item)[:4000]) for key, item in value.items()}

    @field_validator("evidence_refs")
    @classmethod
    def scrub_evidence_refs(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sanitize_workspace_content(item[:512]) for item in value)


class SpecialistTaskPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    objective: str = Field(min_length=1, max_length=2000)
    children: tuple[ChildSpecialistTask, ...] = Field(min_length=1, max_length=8)
    timeout_seconds: int = Field(default=45, ge=1, le=120)

    @field_validator("objective")
    @classmethod
    def scrub_objective(cls, value: str) -> str:
        return sanitize_workspace_content(value[:2000])


class SpecialistExecutionContext(BaseModel):
    """Fresh child context; deliberately has no messages/history/secret fields."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    tenant_id: str
    task_id: str
    principal_id: str
    specialist_id: str
    objective: str
    instruction: str
    facts: dict[str, str] = Field(default_factory=dict)
    evidence_refs: tuple[str, ...] = ()
    skill_documents: tuple[dict[str, Any], ...] = ()
    continuation_summary: dict[str, Any] | None = None
    workspace_artifacts: tuple[dict[str, Any], ...] = ()


class TaskToolBudget:
    def __init__(self, max_total_calls: int) -> None:
        self._max_total_calls = max_total_calls
        self._total = 0
        self._per_grant: dict[str, int] = {}
        self._lock = asyncio.Lock()

    async def reserve(
        self, *, grant: DelegationGrant, guard: DelegationGuard,
        tool_id: str, resource_ref: str | None,
    ) -> None:
        async with self._lock:
            used = self._per_grant.get(grant.grant_id, 0)
            if self._total >= self._max_total_calls:
                raise DelegationDenied("Task-wide tool-call budget is exhausted.")
            guard.validate_invocation(
                grant, tool_id=tool_id, resource_ref=resource_ref,
                invocation_count=used, now_epoch=int(time.time()),
            )
            self._per_grant[grant.grant_id] = used + 1
            self._total += 1


_EVIDENCE_FIELD_LABELS = {
    "id": "ID", "name": "Name", "displayName": "Display name",
    "systemName": "System name", "dnsName": "DNS name", "status": "Status",
    "organizationId": "Organization ID", "serialNumber": "Serial number",
    "operatingSystem": "Operating system", "os": "OS", "type": "Type",
    "createdAt": "Created",
}


def _evidence_table(tool_result: Any) -> dict[str, Any] | None:
    """Project only approved, non-sensitive fields into a bounded UI table."""
    if isinstance(tool_result, list):
        rows = tool_result
        metadata: dict[str, Any] = {}
    elif isinstance(tool_result, dict):
        metadata = tool_result
        rows = None
        for key in ("items", "results", "matches", "devices", "scripts", "rows", "data"):
            value = tool_result.get(key)
            if isinstance(value, list):
                rows = value
                break
        if rows is None:
            return None
    else:
        return None
    raw_rows = [row for row in rows if isinstance(row, dict)]
    keys = [
        key for key in _EVIDENCE_FIELD_LABELS
        if any(key in row and row.get(key) is not None for row in raw_rows)
    ][:8]
    if not keys:
        return None
    projected = []
    for row in raw_rows[:50]:
        projected_row = {}
        for key in keys:
            value = row.get(key)
            if isinstance(value, (str, int, float, bool)) or value is None:
                projected_row[key] = _safe_json(value)
            else:
                projected_row[key] = "[COMPLEX VALUE OMITTED]"
        projected.append(projected_row)
    total = None
    candidate_total = metadata.get("total", metadata.get("totalCount", metadata.get("total_matches")))
    if isinstance(candidate_total, int) and not isinstance(candidate_total, bool) and candidate_total >= 0:
        total = candidate_total
    complete = metadata.get("partial") is not True and metadata.get("truncated") is not True
    if metadata.get("complete") is False or len(raw_rows) > len(projected):
        complete = False
    if total is not None and total > len(projected):
        complete = False
    return {
        "columns": [{"key": key, "label": _EVIDENCE_FIELD_LABELS[key]} for key in keys],
        "rows": projected,
        "totalCount": total if total is not None else len(raw_rows),
        "displayedCount": len(projected),
        "complete": complete,
    }


class SpecialistToolExecutor:
    """Enforce child grants, budgets and fresh tenant authorization on every call."""
    def __init__(
        self, *, principal: PrincipalContext, grant: DelegationGrant,
        gateway: Any, configuration: Any, guard: DelegationGuard,
        budget: TaskToolBudget, trace_id: str,
        task_events: TaskEventService | None = None,
        workspace: SpecialistWorkspaceService | None = None,
        task_id: str | None = None,
        run_id: str | None = None,
    ) -> None:
        self._principal = principal
        self._grant = grant
        self._gateway = gateway
        self._configuration = configuration
        self._guard = guard
        self._budget = budget
        self._trace_id = trace_id
        self._task_events = task_events
        self._workspace = workspace
        self._task_id = task_id
        self._run_id = run_id

    async def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self._task_events is None or self._task_id is None:
            return
        await self._task_events.append_event(
            tenant_id=self._principal.tenant_id,
            principal_id=self._principal.principal_id,
            task_id=self._task_id,
            event_type=event_type,
            payload=payload,
        )

    async def invoke(self, *, tool_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            current_principal = await self._configuration.resolve_principal(self._principal)
            contract = await self._configuration.resolve_tool_contract(current_principal, tool_id)
        except Exception as exc:
            raise SpecialistPlanDenied("Current tenant identity or tool configuration could not be verified.") from exc
        if contract.risk != "read":
            raise SpecialistPlanDenied("Specialist runtime permits read-only tools only; writes require the approval executor.")
        resource_ref = None
        if contract.resource_ref_field:
            value = payload.get(contract.resource_ref_field)
            if isinstance(value, str):
                resource_ref = value or None
            elif isinstance(value, int) and not isinstance(value, bool):
                resource_ref = str(value)
        await self._budget.reserve(
            grant=self._grant, guard=self._guard, tool_id=tool_id, resource_ref=resource_ref,
        )
        policy = await self._configuration.resolve_authorization_policy(current_principal)
        tool_call_id = str(uuid4())
        started = time.perf_counter()
        await self._emit("TOOL_CALL_START", {
            "toolCallId": tool_call_id, "toolCallName": tool_id,
            "subagentRunId": self._run_id,
        })
        try:
            outcome = await self._gateway.invoke(
                principal=current_principal, policy=policy, tool_id=tool_id, payload=payload,
                trace_id=self._trace_id, action_id=str(uuid4()),
            )
        except Exception:
            await self._emit("TOOL_CALL_END", {
                "toolCallId": tool_call_id, "subagentRunId": self._run_id,
            })
            await self._emit("CUSTOM", {
                "name": "harness.performance.tool",
                "value": {
                    "toolId": tool_id,
                    "specialistRunId": self._run_id,
                    "elapsedMs": round((time.perf_counter() - started) * 1000),
                    "status": "failed",
                },
                "subagentRunId": self._run_id,
            })
            raise

        await self._emit("TOOL_CALL_END", {
            "toolCallId": tool_call_id, "subagentRunId": self._run_id,
        })
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        result = outcome.get("result") if isinstance(outcome, dict) else None
        table = _evidence_table(result)
        evidence_ref = None
        if table is not None:
            evidence = {
                "toolId": tool_id,
                "specialistRunId": self._run_id,
                "columns": table["columns"],
                "rows": table["rows"],
                "totalCount": table["totalCount"],
                "displayedCount": table["displayedCount"],
                "complete": table["complete"],
            }
            if self._workspace is not None and self._task_id is not None:
                artifact_path = f"evidence/{self._run_id or 'run'}/{tool_call_id}.json"
                artifact = await self._workspace.put_artifact(
                    tenant_id=self._principal.tenant_id,
                    principal_id=self._principal.principal_id,
                    task_id=self._task_id,
                    path=artifact_path,
                    kind="evidence",
                    content=json.dumps(evidence, ensure_ascii=False, separators=(",", ":")),
                )
                evidence_ref = f"workspace://{self._task_id}/{artifact['path']}"
            await self._emit("CUSTOM", {
                "name": "harness.evidence.table",
                "value": {
                    "title": tool_id,
                    "sourceToolId": tool_id,
                    "columns": table["columns"],
                    "rows": table["rows"],
                    "totalCount": table["totalCount"],
                    "displayedCount": table["displayedCount"],
                    "complete": table["complete"],
                    "evidenceRef": evidence_ref,
                },
                "subagentRunId": self._run_id,
            })
        await self._emit("CUSTOM", {
            "name": "harness.performance.tool",
            "value": {
                "toolId": tool_id,
                "specialistRunId": self._run_id,
                "elapsedMs": elapsed_ms,
                "status": "succeeded",
                "displayedRows": table["displayedCount"] if table else None,
            },
            "subagentRunId": self._run_id,
        })
        return outcome


class SpecialistRunner(Protocol):
    async def run(
        self, *, context: SpecialistExecutionContext,
        tool_calls: tuple[ToolCallSpec, ...], tools: SpecialistToolExecutor,
    ) -> dict[str, Any]: ...


class ToolPlanRunner:
    """Deterministic runner that executes only the child plan's declared ToolGateway calls."""
    async def run(
        self, *, context: SpecialistExecutionContext,
        tool_calls: tuple[ToolCallSpec, ...], tools: SpecialistToolExecutor,
    ) -> dict[str, Any]:
        results = []
        for call in tool_calls:
            results.append(await tools.invoke(tool_id=call.tool_id, payload=call.payload))
        return {
            "specialist_id": context.specialist_id,
            "summary": f"Completed {len(results)} read-only tool call(s).",
            "tool_results": results,
        }


class LifecycleStore(Protocol):
    async def start_run(
        self, *, tenant_id: str, task_id: str, owner_principal_id: str,
        parent_run_id: str | None, specialist_id: str, grant_id: str,
    ) -> str: ...
    async def finish_run(
        self, *, tenant_id: str, task_id: str, run_id: str, status: str,
        result: dict[str, Any] | None = None, failure_code: str | None = None,
    ) -> None: ...
    async def list_events(
        self, *, tenant_id: str, task_id: str, principal_id: str,
    ) -> list[dict[str, Any]]: ...


class DatabaseSpecialistLifecycleStore:
    def __init__(self, sessions) -> None:
        self._sessions = sessions

    async def start_run(
        self, *, tenant_id: str, task_id: str, owner_principal_id: str,
        parent_run_id: str | None, specialist_id: str, grant_id: str,
    ) -> str:
        from harness.persistence.models import SpecialistLifecycleEventRow, SpecialistRunRow
        run_id, now = str(uuid4()), int(time.time())
        async with self._sessions() as session, session.begin():
            session.add(SpecialistRunRow(
                run_id=run_id, tenant_id=tenant_id, task_id=task_id,
                owner_principal_id=owner_principal_id, parent_run_id=parent_run_id,
                specialist_id=specialist_id, grant_id=grant_id, status="running",
                started_at_epoch=now, finished_at_epoch=None, result_json=None,
                failure_code=None,
            ))
            session.add(SpecialistLifecycleEventRow(
                event_id=str(uuid4()), tenant_id=tenant_id, task_id=task_id,
                run_id=run_id, event_type="specialist.started", occurred_at_epoch=now,
                data_json={"specialist_id": specialist_id, "parent_run_id": parent_run_id},
            ))
        return run_id

    async def finish_run(
        self, *, tenant_id: str, task_id: str, run_id: str, status: str,
        result: dict[str, Any] | None = None, failure_code: str | None = None,
    ) -> None:
        from harness.persistence.models import SpecialistLifecycleEventRow, SpecialistRunRow
        allowed = {"succeeded", "failed", "timed_out", "cancelled", "partial_failure"}
        if status not in allowed:
            raise ValueError("Specialist lifecycle status is invalid.")
        now = int(time.time())
        async with self._sessions() as session, session.begin():
            row = await session.get(SpecialistRunRow, run_id, with_for_update=True)
            if row is None or row.tenant_id != tenant_id or row.task_id != task_id:
                raise SpecialistRuntimeError("Specialist run was not found in the current tenant task.")
            row.status = status
            row.finished_at_epoch = now
            row.result_json = result
            row.failure_code = failure_code
            session.add(SpecialistLifecycleEventRow(
                event_id=str(uuid4()), tenant_id=tenant_id, task_id=task_id,
                run_id=run_id, event_type=f"specialist.{status}", occurred_at_epoch=now,
                data_json={"status": status, "failure_code": failure_code},
            ))

    async def list_events(
        self, *, tenant_id: str, task_id: str, principal_id: str,
    ) -> list[dict[str, Any]]:
        from sqlalchemy import select
        from harness.persistence.models import SpecialistLifecycleEventRow, SpecialistRunRow
        async with self._sessions() as session:
            runs = (await session.scalars(select(SpecialistRunRow).where(
                SpecialistRunRow.tenant_id == tenant_id,
                SpecialistRunRow.task_id == task_id,
            ))).all()
            if runs and any(row.owner_principal_id != principal_id for row in runs):
                raise PermissionError("Task specialist events belong to another principal.")
            events = (await session.scalars(select(SpecialistLifecycleEventRow).where(
                SpecialistLifecycleEventRow.tenant_id == tenant_id,
                SpecialistLifecycleEventRow.task_id == task_id,
            ).order_by(SpecialistLifecycleEventRow.occurred_at_epoch,
                       SpecialistLifecycleEventRow.event_id))).all()
        return [{
            "event_id": row.event_id, "run_id": row.run_id,
            "event_type": row.event_type, "occurred_at_epoch": row.occurred_at_epoch,
            "data": row.data_json,
        } for row in events]


def _safe_json(value: Any, *, depth: int = 0) -> Any:
    if depth > 6:
        return "[TRUNCATED]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        try:
            return sanitize_workspace_content(value[:8000])
        except Exception:
            return "[REDACTED]"
    if isinstance(value, (list, tuple)):
        return [_safe_json(item, depth=depth + 1) for item in value[:50]]
    if isinstance(value, dict):
        safe = {}
        for key, item in list(value.items())[:80]:
            name = str(key)[:128]
            if re.search(r"(?i)(token|secret|password|credential|authorization|private.key)", name):
                safe[name] = "[REDACTED]"
            else:
                safe[name] = _safe_json(item, depth=depth + 1)
        return safe
    return str(value)[:1000]


class BoundedSpecialistSupervisor:
    """Server-owned grant creation, preflight and isolated child specialist dispatch."""
    def __init__(
        self, *, configuration: Any, gateway: Any, lifecycle: LifecycleStore,
        skills: SpecialistSkillService, workspace: SpecialistWorkspaceService,
        deep_agent_runners: dict[str, SpecialistRunner] | None = None,
        task_events: TaskEventService | None = None,
        max_children: int = 8, max_parallel_children: int = 4,
        max_total_tool_calls: int = 100,
    ) -> None:
        self._configuration = configuration
        self._gateway = gateway
        self._lifecycle = lifecycle
        self._skills = skills
        self._workspace = workspace
        self._deep_agent_runners = deep_agent_runners or {}
        self._task_events = task_events
        self._max_children = max_children
        self._max_parallel_children = max_parallel_children
        self._max_total_tool_calls = max_total_tool_calls
        self._guard = DelegationGuard()
        self._tool_plan_runner = ToolPlanRunner()

    async def run(
        self, *, principal: PrincipalContext, task_id: str, plan: SpecialistTaskPlan,
    ) -> dict[str, Any]:
        task_id = validate_task_id(task_id)
        if not principal.authenticated or not principal.tenant_id or not principal.principal_id:
            raise SpecialistPlanDenied("An authenticated tenant principal is required.")
        if len(plan.children) > self._max_children:
            raise SpecialistPlanDenied("The task exceeds the maximum number of child specialists.")
        try:
            current_principal = await self._configuration.resolve_principal(principal)
            profiles = await self._configuration.list_enabled_specialists(current_principal.tenant_id)
            policy = await self._configuration.resolve_authorization_policy(current_principal)
        except Exception as exc:
            raise SpecialistPlanDenied("Current tenant runtime configuration could not be verified.") from exc
        profile_map = {item.specialist_id: item for item in profiles}
        if not profile_map:
            raise SpecialistRuntimeUnavailable("No specialists are enabled for this tenant.")

        root_tool_ids = sorted({tool_id for profile in profiles for tool_id in profile.allowed_tool_ids})
        read_tool_ids = []
        for tool_id in root_tool_ids:
            try:
                contract = await self._configuration.resolve_tool_contract(current_principal, tool_id)
            except Exception:
                continue
            if contract.risk == "read":
                read_tool_ids.append(tool_id)
        if not read_tool_ids:
            raise SpecialistRuntimeUnavailable("No enabled read-only specialist tools are configured.")

        resources = set(policy.resource_scopes_by_principal.get(current_principal.principal_id, ()))
        for role in current_principal.roles:
            resources.update(policy.resource_scopes_by_role.get(role, ()))
        now = int(time.time())
        root_grant = DelegationGrant(
            grant_id=str(uuid4()), task_id=task_id, tenant_id=current_principal.tenant_id,
            principal_id=current_principal.principal_id, specialist_id="supervisor",
            allowed_tool_ids=tuple(read_tool_ids), allowed_resource_refs=tuple(sorted(resources)),
            expires_at_epoch=now + plan.timeout_seconds * len(plan.children) + 30,
            max_tool_calls=self._max_total_tool_calls, depth=0,
        )

        # Preflight all children first: a rejected plan starts no child execution.
        prepared = []
        for child in plan.children:
            profile = profile_map.get(child.specialist_id)
            if profile is None or not profile.enabled:
                raise SpecialistPlanDenied(f"Specialist '{child.specialist_id}' is not enabled.")
            if not profile.allowed_tool_ids:
                raise SpecialistPlanDenied(f"Specialist '{child.specialist_id}' has no enabled tool allowlist.")
            requested_tool_ids = tuple(sorted({call.tool_id for call in child.tool_calls}))
            if not set(requested_tool_ids).issubset(set(profile.allowed_tool_ids)):
                raise SpecialistPlanDenied(f"Child '{child.specialist_id}' requested a tool outside its configured allowlist.")
            if not set(requested_tool_ids).issubset(root_grant.allowed_tool_ids):
                raise SpecialistPlanDenied("Child tool request is outside the current read-only manifest.")
            requested_resources = set()
            for call in child.tool_calls:
                contract = await self._configuration.resolve_tool_contract(current_principal, call.tool_id)
                if contract.risk != "read":
                    raise SpecialistPlanDenied("Specialist children may invoke read-only tools only.")
                if contract.resource_ref_field:
                    value = call.payload.get(contract.resource_ref_field)
                    if isinstance(value, str) and value:
                        requested_resources.add(value)
                    elif isinstance(value, int) and not isinstance(value, bool):
                        requested_resources.add(str(value))
                    elif contract.resource_scope_required:
                        raise SpecialistPlanDenied(f"Tool '{call.tool_id}' requires an explicit scoped resource reference.")
            if not requested_resources.issubset(root_grant.allowed_resource_refs):
                raise SpecialistPlanDenied("A child requested resources outside current tenant scope.")
            if profile.execution_mode == "deterministic":
                runner = self._tool_plan_runner
            else:
                runner = self._deep_agent_runners.get(child.specialist_id)
                if runner is None:
                    raise SpecialistRuntimeUnavailable(f"Deep Agent runner for '{child.specialist_id}' is not configured.")
            child_grant = self._guard.derive_subgrant(
                root_grant, grant_id=str(uuid4()), specialist_id=child.specialist_id,
                requested_tool_ids=requested_tool_ids,
                requested_resource_refs=tuple(sorted(requested_resources)),
                expires_at_epoch=root_grant.expires_at_epoch,
                max_tool_calls=min(profile.max_tool_calls, root_grant.max_tool_calls),
            )
            skill_documents = ()
            if child.skill_ids:
                bundle = await self._skills.resolve(
                    tenant_id=current_principal.tenant_id,
                    specialist_id=child.specialist_id, skill_ids=child.skill_ids,
                )
                skill_documents = tuple(bundle["skills"])
            artifacts = []
            for path in child.artifact_paths:
                artifact = await self._workspace.get_artifact(
                    tenant_id=current_principal.tenant_id,
                    principal_id=current_principal.principal_id, task_id=task_id, path=path,
                )
                artifacts.append({
                    "path": artifact["path"], "kind": artifact["kind"],
                    "version": artifact["version"], "content": artifact["content"],
                })
            continuation = None
            try:
                continuation = await self._workspace.get_summary(
                    tenant_id=current_principal.tenant_id,
                    principal_id=current_principal.principal_id, task_id=task_id,
                )
            except WorkspaceNotFound:
                pass
            context = SpecialistExecutionContext(
                tenant_id=current_principal.tenant_id, task_id=task_id,
                principal_id=current_principal.principal_id,
                specialist_id=child.specialist_id, objective=plan.objective,
                instruction=child.instruction, facts=child.facts,
                evidence_refs=child.evidence_refs, skill_documents=skill_documents,
                continuation_summary=continuation, workspace_artifacts=tuple(artifacts),
            )
            if len(json.dumps(context.model_dump(mode="json")).encode("utf-8")) > 96 * 1024:
                raise SpecialistPlanDenied("The child context exceeds the 96 KiB limit.")
            prepared.append({"child": child, "runner": runner, "grant": child_grant, "context": context})

        budget = TaskToolBudget(self._max_total_tool_calls)
        trace_id = str(uuid4())
        root_run_id = await self._lifecycle.start_run(
            tenant_id=current_principal.tenant_id, task_id=task_id,
            owner_principal_id=current_principal.principal_id, parent_run_id=None,
            specialist_id="supervisor", grant_id=root_grant.grant_id,
        )
        if self._task_events is not None:
            await self._task_events.append_event(
                tenant_id=current_principal.tenant_id,
                principal_id=current_principal.principal_id,
                task_id=task_id,
                event_type="RUN_STARTED",
                payload={
                    "threadId": task_id, "runId": root_run_id,
                    "protocolVersion": "1.0",
                },
            )
        semaphore = asyncio.Semaphore(self._max_parallel_children)

        async def execute(item: dict[str, Any]) -> dict[str, Any]:
            child, grant = item["child"], item["grant"]
            run_id = await self._lifecycle.start_run(
                tenant_id=current_principal.tenant_id, task_id=task_id,
                owner_principal_id=current_principal.principal_id, parent_run_id=root_run_id,
                specialist_id=child.specialist_id, grant_id=grant.grant_id,
            )
            if self._task_events is not None:
                await self._task_events.append_event(
                    tenant_id=current_principal.tenant_id,
                    principal_id=current_principal.principal_id,
                    task_id=task_id,
                    event_type="STEP_STARTED",
                    payload={
                        "stepName": f"specialist:{child.specialist_id}",
                        "subagentRunId": run_id,
                    },
                )
                await self._task_events.append_event(
                    tenant_id=current_principal.tenant_id,
                    principal_id=current_principal.principal_id,
                    task_id=task_id,
                    event_type="CUSTOM",
                    payload={
                        "name": "harness.specialist.status",
                        "value": {
                            "specialistId": child.specialist_id,
                            "specialistRunId": run_id,
                            "status": "running",
                        },
                        "subagentRunId": run_id,
                    },
                )
            executor = SpecialistToolExecutor(
                principal=current_principal, grant=grant, gateway=self._gateway,
                configuration=self._configuration, guard=self._guard,
                budget=budget, trace_id=trace_id,
                task_events=self._task_events, workspace=self._workspace,
                task_id=task_id, run_id=run_id,
            )
            try:
                async with semaphore:
                    result = await asyncio.wait_for(
                        item["runner"].run(
                            context=item["context"], tool_calls=child.tool_calls, tools=executor,
                        ),
                        timeout=plan.timeout_seconds,
                    )
                safe_result = _safe_json(result)
                await self._lifecycle.finish_run(
                    tenant_id=current_principal.tenant_id, task_id=task_id,
                    run_id=run_id, status="succeeded", result=safe_result,
                )
                if self._task_events is not None:
                    await self._task_events.append_event(
                        tenant_id=current_principal.tenant_id,
                        principal_id=current_principal.principal_id,
                        task_id=task_id,
                        event_type="STEP_FINISHED",
                        payload={
                            "stepName": f"specialist:{child.specialist_id}",
                            "subagentRunId": run_id,
                        },
                    )
                    await self._task_events.append_event(
                        tenant_id=current_principal.tenant_id,
                        principal_id=current_principal.principal_id,
                        task_id=task_id,
                        event_type="CUSTOM",
                        payload={
                            "name": "harness.specialist.status",
                            "value": {
                                "specialistId": child.specialist_id,
                                "specialistRunId": run_id,
                                "status": "succeeded",
                            },
                            "subagentRunId": run_id,
                        },
                    )
                return {"run_id": run_id, "specialist_id": child.specialist_id,
                        "status": "succeeded", "result": safe_result}
            except TimeoutError:
                await self._lifecycle.finish_run(
                    tenant_id=current_principal.tenant_id, task_id=task_id,
                    run_id=run_id, status="timed_out", failure_code="TIMEOUT",
                )
                if self._task_events is not None:
                    await self._task_events.append_event(
                        tenant_id=current_principal.tenant_id,
                        principal_id=current_principal.principal_id,
                        task_id=task_id, event_type="STEP_FINISHED",
                        payload={"stepName": f"specialist:{child.specialist_id}", "subagentRunId": run_id},
                    )
                    await self._task_events.append_event(
                        tenant_id=current_principal.tenant_id,
                        principal_id=current_principal.principal_id,
                        task_id=task_id, event_type="CUSTOM",
                        payload={"name": "harness.specialist.status", "value": {
                            "specialistId": child.specialist_id, "specialistRunId": run_id,
                            "status": "timed_out",
                        }, "subagentRunId": run_id},
                    )
                return {"run_id": run_id, "specialist_id": child.specialist_id, "status": "timed_out"}
            except asyncio.CancelledError:
                await self._lifecycle.finish_run(
                    tenant_id=current_principal.tenant_id, task_id=task_id,
                    run_id=run_id, status="cancelled", failure_code="CANCELLED",
                )
                raise
            except Exception as exc:
                await self._lifecycle.finish_run(
                    tenant_id=current_principal.tenant_id, task_id=task_id,
                    run_id=run_id, status="failed", failure_code=type(exc).__name__,
                )
                if self._task_events is not None:
                    await self._task_events.append_event(
                        tenant_id=current_principal.tenant_id,
                        principal_id=current_principal.principal_id,
                        task_id=task_id, event_type="STEP_FINISHED",
                        payload={"stepName": f"specialist:{child.specialist_id}", "subagentRunId": run_id},
                    )
                    await self._task_events.append_event(
                        tenant_id=current_principal.tenant_id,
                        principal_id=current_principal.principal_id,
                        task_id=task_id, event_type="CUSTOM",
                        payload={"name": "harness.specialist.status", "value": {
                            "specialistId": child.specialist_id, "specialistRunId": run_id,
                            "status": "failed", "failureCode": type(exc).__name__,
                        }, "subagentRunId": run_id},
                    )
                return {"run_id": run_id, "specialist_id": child.specialist_id,
                        "status": "failed", "failure_code": type(exc).__name__}

        results: list[dict[str, Any] | None] = [None] * len(prepared)
        try:
            parallel_indices = [i for i, item in enumerate(prepared) if item["child"].parallel]
            sequential_indices = [i for i, item in enumerate(prepared) if not item["child"].parallel]
            if parallel_indices:
                parallel_results = await asyncio.gather(*(execute(prepared[i]) for i in parallel_indices))
                for index, result in zip(parallel_indices, parallel_results, strict=True):
                    results[index] = result
            for index in sequential_indices:
                results[index] = await execute(prepared[index])
            final_results = [item for item in results if item is not None]
            failed = sum(item["status"] != "succeeded" for item in final_results)
            root_status = "succeeded" if failed == 0 else ("partial_failure" if failed < len(final_results) else "failed")
            root_result = {"children": final_results, "failed_children": failed}
            await self._lifecycle.finish_run(
                tenant_id=current_principal.tenant_id, task_id=task_id,
                run_id=root_run_id, status=root_status, result=root_result,
            )
            if self._task_events is not None:
                if root_status == "succeeded":
                    await self._task_events.append_event(
                        tenant_id=current_principal.tenant_id,
                        principal_id=current_principal.principal_id,
                        task_id=task_id,
                        event_type="RUN_FINISHED",
                        payload={
                            "threadId": task_id, "runId": root_run_id,
                            "result": {"status": root_status, "childCount": len(final_results)},
                        },
                    )
                else:
                    await self._task_events.append_event(
                        tenant_id=current_principal.tenant_id,
                        principal_id=current_principal.principal_id,
                        task_id=task_id,
                        event_type="RUN_ERROR",
                        payload={
                            "message": "One or more specialist executions did not complete successfully.",
                            "code": root_status.upper(),
                            "runId": root_run_id,
                        },
                    )
            return {"task_id": task_id, "run_id": root_run_id, "status": root_status,
                    "children": final_results}
        except asyncio.CancelledError:
            await self._lifecycle.finish_run(
                tenant_id=current_principal.tenant_id, task_id=task_id,
                run_id=root_run_id, status="cancelled", failure_code="CANCELLED",
            )
            raise
        except Exception as exc:
            await self._lifecycle.finish_run(
                tenant_id=current_principal.tenant_id, task_id=task_id,
                run_id=root_run_id, status="failed", failure_code=type(exc).__name__,
            )
            raise

    async def list_events(self, *, tenant_id: str, task_id: str, principal_id: str):
        return await self._lifecycle.list_events(
            tenant_id=tenant_id, task_id=task_id, principal_id=principal_id,
        )
