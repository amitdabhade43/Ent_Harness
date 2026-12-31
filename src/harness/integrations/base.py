"""Connector protocol and trusted execution context."""

from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict

from harness.security.models import PrincipalContext


class ConnectorExecutionContext(BaseModel):
    """Server-created context passed to a connector; never model-authored."""

    model_config = ConfigDict(frozen=True)

    principal: PrincipalContext
    trace_id: str
    action_id: str
    integration_id: str | None = None


class Connector(Protocol):
    connector_id: str

    async def health_check(self) -> dict[str, Any]: ...

    async def invoke(
        self,
        operation_id: str,
        payload: dict[str, Any],
        context: ConnectorExecutionContext,
    ) -> dict[str, Any]: ...


class ConnectorRegistry:
    def __init__(self) -> None:
        self._connectors: dict[str, Connector] = {}

    def register(self, connector: Connector) -> None:
        if connector.connector_id in self._connectors:
            raise ValueError(f"Connector already registered: {connector.connector_id}")
        self._connectors[connector.connector_id] = connector

    def get(self, connector_id: str) -> Connector:
        try:
            return self._connectors[connector_id]
        except KeyError as exc:
            raise LookupError(f"Connector not registered: {connector_id}") from exc
