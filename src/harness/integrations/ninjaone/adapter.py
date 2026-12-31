"""NinjaOne connector boundary.

Operation bindings are supplied from reviewed API metadata/configuration. This adapter
does not invent endpoint paths or expose arbitrary HTTP requests to agents.
"""

from dataclasses import dataclass
from typing import Any, Protocol

from harness.integrations.base import ConnectorExecutionContext


@dataclass(frozen=True)
class NinjaOneOperationBinding:
    method: str
    path: str


class NinjaOneTransport(Protocol):
    async def health_check(self) -> dict[str, Any]: ...

    async def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any],
        context: ConnectorExecutionContext,
    ) -> dict[str, Any]: ...


class NinjaOneConnector:
    connector_id = "ninjaone"

    def __init__(
        self,
        transport: NinjaOneTransport,
        operation_bindings: dict[str, NinjaOneOperationBinding],
    ) -> None:
        self._transport = transport
        self._bindings = dict(operation_bindings)

    async def health_check(self) -> dict[str, Any]:
        return await self._transport.health_check()

    async def invoke(
        self,
        operation_id: str,
        payload: dict[str, Any],
        context: ConnectorExecutionContext,
    ) -> dict[str, Any]:
        binding = self._bindings.get(operation_id)
        if binding is None:
            raise LookupError(f"NinjaOne operation is not registered: {operation_id}")
        method = binding.method.upper()
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
            raise ValueError("Unsupported HTTP method in reviewed operation binding.")
        if not binding.path.startswith("/") or "://" in binding.path:
            raise ValueError("Operation binding path must be a relative API path.")
        return await self._transport.request(method, binding.path, payload, context)
