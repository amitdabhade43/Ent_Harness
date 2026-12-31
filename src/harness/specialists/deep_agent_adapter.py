"""Narrow adapter boundary for optional Deep Agents.

Construct the underlying agent with custom tools that are wrappers around ToolGateway.
Do not provide host shell, arbitrary code execution, unrestricted filesystem tools, or
direct connector clients. The adapter requires an explicit, grant-bounded tool manifest.
"""

from typing import Any, Protocol

from harness.specialists.delegation import DelegationGrant, DelegationGuard


class DeepAgentRunnable(Protocol):
    async def ainvoke(self, payload: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]: ...


class RestrictedDeepAgentAdapter:
    def __init__(
        self,
        *,
        runner: DeepAgentRunnable,
        specialist_id: str,
        gateway_tool_ids: tuple[str, ...],
        capabilities: tuple[str, ...] = (),
    ) -> None:
        forbidden = {"host_shell", "arbitrary_code_execution", "host_filesystem_write"}
        if forbidden.intersection(capabilities):
            raise ValueError("Deep Agent profile requests a forbidden host-execution capability.")
        self._runner = runner
        self._specialist_id = specialist_id
        self._gateway_tool_ids = tuple(sorted(set(gateway_tool_ids)))

    async def run(
        self,
        *,
        grant: DelegationGrant,
        prompt: str,
        guard: DelegationGuard,
        thread_id: str,
    ) -> dict[str, Any]:
        if grant.specialist_id != self._specialist_id:
            raise PermissionError("Delegation grant belongs to a different specialist.")
        if not set(self._gateway_tool_ids).issubset(grant.allowed_tool_ids):
            raise PermissionError("Deep Agent tool manifest exceeds its delegation grant.")
        return await self._runner.ainvoke(
            {"messages": [{"role": "user", "content": prompt}]},
            {"configurable": {"thread_id": thread_id}, "metadata": {
                "specialist_id": self._specialist_id,
                "delegation_grant_id": grant.grant_id,
            }},
        )
