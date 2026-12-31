"""Allowlisted Microsoft Graph v1.0 read operations.

Application/delegated token choice and required Graph permissions are configured by the
token provider/Entra app. The harness does not silently elevate an application identity
to a technician's delegated identity.
"""

from typing import Any
from urllib.parse import quote

from harness.integrations.base import ConnectorExecutionContext
from harness.integrations.http import FixedOriginRESTTransport


class MicrosoftGraphConnector:
    connector_id = "microsoft_graph"

    def __init__(self, transport: FixedOriginRESTTransport) -> None:
        self._transport = transport

    async def health_check(self) -> dict[str, Any]:
        # /organization requires appropriate Graph permissions; callers may choose a
        # separate tenant health operation when their configured identity permits it.
        return {"status": "configured", "api_version": "v1.0"}

    async def invoke(
        self,
        operation_id: str,
        payload: dict[str, Any],
        context: ConnectorExecutionContext,
    ) -> dict[str, Any]:
        if operation_id == "user.get":
            user_id = quote(self._required_string(payload, "user_id"), safe="")
            return await self._transport.request(
                method="GET", path=f"/v1.0/users/{user_id}",
                context=context, params={"$select": "id,displayName,userPrincipalName,mail,accountEnabled"},
            )
        if operation_id == "user.list":
            return await self._transport.request(
                method="GET", path="/v1.0/users", context=context,
                params={"$top": self._bounded_top(payload), "$select": "id,displayName,userPrincipalName,mail,accountEnabled"},
            )
        if operation_id == "group.list":
            return await self._transport.request(
                method="GET", path="/v1.0/groups", context=context,
                params={"$top": self._bounded_top(payload), "$select": "id,displayName,mailEnabled,securityEnabled,groupTypes"},
            )
        if operation_id == "managed_device.list":
            return await self._transport.request(
                method="GET", path="/v1.0/deviceManagement/managedDevices",
                context=context,
                params={"$top": self._bounded_top(payload), "$select": "id,deviceName,managedDeviceOwnerType,operatingSystem,osVersion,complianceState,lastSyncDateTime,userPrincipalName"},
            )
        if operation_id == "managed_device.get":
            device_id = quote(self._required_string(payload, "managed_device_id"), safe="")
            return await self._transport.request(
                method="GET",
                path=f"/v1.0/deviceManagement/managedDevices/{device_id}",
                context=context,
            )
        raise LookupError(f"Microsoft Graph operation is not allowlisted: {operation_id}")

    @staticmethod
    def _required_string(payload: dict[str, Any], key: str) -> str:
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} is required.")
        return value

    @staticmethod
    def _bounded_top(payload: dict[str, Any]) -> int:
        value = payload.get("top", 50)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 100:
            raise ValueError("top must be an integer between 1 and 100.")
        return value
