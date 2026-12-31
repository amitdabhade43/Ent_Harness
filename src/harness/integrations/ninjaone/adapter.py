"""Reviewed NinjaOne read-operation adapter; no generic HTTP or script execution."""

from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

from harness.integrations.base import ConnectorExecutionContext


@dataclass(frozen=True)
class NinjaOneOperationBinding:
    method: str
    path: str
    path_fields: tuple[str, ...] = ()
    query_fields: tuple[tuple[str, str], ...] = ()


class NinjaOneTransport(Protocol):
    async def health_check(self) -> dict[str, Any]: ...

    async def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any],
        context: ConnectorExecutionContext,
    ) -> dict[str, Any]: ...


NINJAONE_READ_OPERATIONS: dict[str, NinjaOneOperationBinding] = {
    "devices.list": NinjaOneOperationBinding(
        method="GET",
        path="/v2/devices",
        query_fields=(("after", "after"), ("page_size", "pageSize"), ("device_filter", "df")),
    ),
    "device.get": NinjaOneOperationBinding(
        method="GET",
        path="/v2/device/{device_id}",
        path_fields=("device_id",),
    ),
    "organizations.list": NinjaOneOperationBinding(
        method="GET",
        path="/v2/organizations",
        query_fields=(("after", "after"), ("page_size", "pageSize"), ("organization_filter", "of")),
    ),
    "automation.scripts.list": NinjaOneOperationBinding(
        method="GET",
        path="/v2/automation/scripts",
        query_fields=(("language", "lang"),),
    ),
    "device.scripting_options": NinjaOneOperationBinding(
        method="GET",
        path="/v2/device/{device_id}/scripting/options",
        path_fields=("device_id",),
        query_fields=(("language", "lang"),),
    ),
}


NINJAONE_DEFAULT_TOOL_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "tool_id": "ninjaone.devices.list",
        "version": "1.0.0",
        "description": "List NinjaOne devices using bounded pagination and optional documented filters.",
        "integration_id": "ninjaone",
        "operation_id": "devices.list",
        "risk": "read",
        "permission": "device:read",
        "input_schema": {
            "type": "object",
            "properties": {
                "page_size": {"type": "integer", "minimum": 1, "maximum": 1000},
                "after": {"type": "integer", "minimum": 0},
                "device_filter": {"type": "string", "maxLength": 512},
            },
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "required": ["items"],
            "properties": {"items": {"type": "array", "items": {"type": "object"}}},
            "additionalProperties": True,
        },
        "resource_scope_required": False,
        "resource_ref_field": None,
        "idempotency": "safe",
        "verification_tool_id": None,
        "timeout_seconds": 30,
        "enabled": False,
    },
    {
        "tool_id": "ninjaone.device.get",
        "version": "1.0.0",
        "description": "Read detailed information for one NinjaOne device.",
        "integration_id": "ninjaone",
        "operation_id": "device.get",
        "risk": "read",
        "permission": "device:read",
        "input_schema": {
            "type": "object",
            "required": ["device_id"],
            "properties": {"device_id": {"type": "integer", "minimum": 1}},
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "required": ["id"],
            "properties": {"id": {"type": "integer"}},
            "additionalProperties": True,
        },
        "resource_scope_required": True,
        "resource_ref_field": "device_id",
        "idempotency": "safe",
        "verification_tool_id": None,
        "timeout_seconds": 30,
        "enabled": False,
    },
    {
        "tool_id": "ninjaone.organizations.list",
        "version": "1.0.0",
        "description": "List NinjaOne organizations using bounded pagination and an optional organization filter.",
        "integration_id": "ninjaone",
        "operation_id": "organizations.list",
        "risk": "read",
        "permission": "device:read",
        "input_schema": {
            "type": "object",
            "properties": {
                "page_size": {"type": "integer", "minimum": 1, "maximum": 1000},
                "after": {"type": "integer", "minimum": 0},
                "organization_filter": {"type": "string", "maxLength": 512},
            },
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "required": ["items"],
            "properties": {"items": {"type": "array", "items": {"type": "object"}}},
            "additionalProperties": True,
        },
        "resource_scope_required": False,
        "resource_ref_field": None,
        "idempotency": "safe",
        "verification_tool_id": None,
        "timeout_seconds": 30,
        "enabled": False,
    },
    {
        "tool_id": "ninjaone.automation.scripts.list",
        "version": "1.0.0",
        "description": "List NinjaOne automation-library scripts and their declared compatibility metadata.",
        "integration_id": "ninjaone",
        "operation_id": "automation.scripts.list",
        "risk": "read",
        "permission": "automation:script:list",
        "input_schema": {
            "type": "object",
            "properties": {"language": {"type": "string", "maxLength": 16}},
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "required": ["items"],
            "properties": {"items": {"type": "array", "items": {"type": "object"}}},
            "additionalProperties": True,
        },
        "resource_scope_required": False,
        "resource_ref_field": None,
        "idempotency": "safe",
        "verification_tool_id": None,
        "timeout_seconds": 30,
        "enabled": False,
    },
    {
        "tool_id": "ninjaone.device.scripting_options",
        "version": "1.0.0",
        "description": "Read script/action availability and run-as credential options for one NinjaOne device.",
        "integration_id": "ninjaone",
        "operation_id": "device.scripting_options",
        "risk": "read",
        "permission": "automation:script:list",
        "input_schema": {
            "type": "object",
            "required": ["device_id"],
            "properties": {
                "device_id": {"type": "integer", "minimum": 1},
                "language": {"type": "string", "maxLength": 16},
            },
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "categories": {"type": "array", "items": {"type": "object"}},
                "scripts": {"type": "array", "items": {"type": "object"}},
                "credentials": {"type": "object"},
            },
            "additionalProperties": True,
        },
        "resource_scope_required": True,
        "resource_ref_field": "device_id",
        "idempotency": "safe",
        "verification_tool_id": None,
        "timeout_seconds": 30,
        "enabled": False,
    },
)


class NinjaOneConnector:
    connector_id = "ninjaone"

    def __init__(
        self,
        transport: NinjaOneTransport,
        operation_bindings: dict[str, NinjaOneOperationBinding] | None = None,
    ) -> None:
        self._transport = transport
        self._bindings = dict(operation_bindings or NINJAONE_READ_OPERATIONS)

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
        if binding.method != "GET":
            raise ValueError("Phase 11 only permits reviewed, read-only NinjaOne operations.")
        allowed_fields = set(binding.path_fields).union(name for name, _ in binding.query_fields)
        if set(payload) - allowed_fields:
            raise ValueError("NinjaOne operation contains unsupported input fields.")
        path = binding.path
        for name in binding.path_fields:
            value = payload.get(name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"NinjaOne path parameter '{name}' must be a positive integer.")
            path = path.replace("{" + name + "}", quote(str(value), safe=""))
        query = {
            target: payload[source]
            for source, target in binding.query_fields
            if payload.get(source) is not None
        }
        result = await self._transport.request("GET", path, query, context)
        if not isinstance(result, dict):
            raise ValueError("NinjaOne transport returned an unexpected response shape.")
        return result
