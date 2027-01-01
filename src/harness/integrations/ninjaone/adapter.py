"""Fixed-operation NinjaOne connector with a guarded library-script submission."""

from dataclasses import dataclass
import re
import time
from typing import Any, Protocol
from urllib.parse import quote

from harness.automation.script_parameters import (
    ScriptParameterError,
    find_library_script,
    validate_script_parameters,
)
from harness.integrations.base import ConnectorExecutionContext


DEVICE_ACCESS_TOOL_ID = "ninjaone.end_user.device_access.add"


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
    "device.activities": NinjaOneOperationBinding(
        method="GET",
        path="/v2/device/{device_id}/activities",
        path_fields=("device_id",),
        query_fields=(("page_size", "pageSize"), ("start_time", "startTime")),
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


NINJAONE_OPERATION_BINDINGS: dict[str, NinjaOneOperationBinding] = {
    **NINJAONE_READ_OPERATIONS,
    "automation.script.run": NinjaOneOperationBinding(
        method="POST",
        path="/v2/device/{device_id}/script/run",
        path_fields=("device_id",),
    ),
    "end_user.device_access.add": NinjaOneOperationBinding(
        method="PATCH",
        path="/v2/user/end-user/{end_user_id}/device-access",
        path_fields=("end_user_id",),
    ),
}


def normalize_run_as_options(options: dict[str, Any]) -> list[dict[str, str]]:
    """Return only exact server-issued role strings or credential identifiers."""

    credentials = options.get("credentials")
    if not isinstance(credentials, dict):
        return []
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    roles = credentials.get("roles", [])
    if isinstance(roles, list):
        for role in roles:
            if isinstance(role, str) and role.strip() and role not in seen:
                result.append({"value": role, "label": role})
                seen.add(role)
    stored_credentials = credentials.get("credentials", [])
    if isinstance(stored_credentials, list):
        for item in stored_credentials:
            if not isinstance(item, dict):
                continue
            value = item.get("uid") or item.get("id")
            if isinstance(value, (str, int)) and not isinstance(value, bool):
                normalized = str(value).strip()
                if normalized and normalized not in seen:
                    label = item.get("name")
                    result.append({
                        "value": normalized,
                        "label": label.strip() if isinstance(label, str) and label.strip() else normalized,
                    })
                    seen.add(normalized)
    return result


def _validate_available_script(options: dict[str, Any], script_id: int) -> None:
    scripts = options.get("scripts")
    if not isinstance(scripts, list):
        raise ValueError("NinjaOne did not return a valid device scripting-options list.")
    for item in scripts:
        if (
            isinstance(item, dict)
            and item.get("type") == "SCRIPT"
            and item.get("id") == script_id
        ):
            return
    raise ValueError("Selected script is not an available NinjaOne library script for this device.")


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
        "tool_id": "ninjaone.device.activities",
        "version": "1.0.0",
        "description": "Read one device activity log to reconcile an approved library-script submission.",
        "integration_id": "ninjaone",
        "operation_id": "device.activities",
        "risk": "read",
        "permission": "automation:activity:read",
        "input_schema": {
            "type": "object",
            "required": ["device_id"],
            "properties": {
                "device_id": {"type": "integer", "minimum": 1},
                "page_size": {"type": "integer", "minimum": 10, "maximum": 1000},
                "start_time": {"type": "string", "maxLength": 64},
            },
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "activities": {"type": "array", "items": {"type": "object"}},
                "lastActivityId": {"type": "integer"},
                "lastNodeActivityId": {"type": "integer"},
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
    {
        "tool_id": "ninjaone.automation.script.run",
        "version": "1.0.0",
        "description": "Submit one approved NinjaOne Automation Library script to one device using current technician delegation.",
        "integration_id": "ninjaone",
        "operation_id": "automation.script.run",
        "risk": "high",
        "permission": "automation:script:run",
        "input_schema": {
            "type": "object",
            "required": ["device_id", "script_id", "run_as"],
            "properties": {
                "device_id": {"type": "integer", "minimum": 1},
                "script_id": {"type": "integer", "minimum": 1},
                "run_as": {"type": "string", "minLength": 1, "maxLength": 256},
                "parameters": {"type": "string", "maxLength": 2048},
            },
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "required": ["accepted", "http_status", "device_id"],
            "properties": {
                "accepted": {"type": "boolean", "const": True},
                "http_status": {"type": "integer", "minimum": 200, "maximum": 299},
                "device_id": {"type": "integer", "minimum": 1},
            },
            "additionalProperties": True,
        },
        "resource_scope_required": True,
        "resource_ref_field": "device_id",
        "idempotency": "never_retry",
        "verification_tool_id": None,
        "timeout_seconds": 60,
        "enabled": False,
    },

    {
        "tool_id": DEVICE_ACCESS_TOOL_ID,
        "version": "1.0.0",
        "description": "Grant a bounded list of devices to one verified NinjaOne end-user accessible-device list. Requires exact-action approval and independent readback.",
        "integration_id": "ninjaone",
        "operation_id": "end_user.device_access.add",
        "risk": "high",
        "permission": "access:grant",
        "input_schema": {
            "type": "object",
            "required": ["end_user_id", "end_user_email", "add_device_ids", "acknowledge_cross_organization"],
            "properties": {
                "end_user_id": {"type": "integer", "minimum": 1},
                "end_user_email": {"type": "string", "format": "email", "minLength": 3, "maxLength": 320},
                "add_device_ids": {
                    "type": "array", "minItems": 1, "maxItems": 100, "uniqueItems": True,
                    "items": {"type": "integer", "minimum": 1},
                },
                "acknowledge_cross_organization": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "required": ["accepted", "http_status", "end_user_id", "added_device_ids"],
            "properties": {
                "accepted": {"type": "boolean", "const": True},
                "http_status": {"type": "integer", "minimum": 200, "maximum": 299},
                "end_user_id": {"type": "integer", "minimum": 1},
                "added_device_ids": {"type": "array", "items": {"type": "integer", "minimum": 1}},
                "completion_confirmed": {"type": "boolean", "const": False},
            },
            "additionalProperties": True,
        },
        "resource_scope_required": True,
        "resource_ref_field": "end_user_id",
        "idempotency": "never_retry",
        "verification_tool_id": "ninjaone.end_user.device_access.readback",
        "timeout_seconds": 60,
        "enabled": False,
    },
)


class NinjaOneSubmissionUnknown(RuntimeError):
    """A script POST may have reached NinjaOne and must not be retried."""

    def __init__(self, activity_tracking: dict[str, Any]) -> None:
        super().__init__(
            "NinjaOne script submission has an unknown network outcome; reconcile device activity before retrying."
        )
        self.activity_tracking = activity_tracking


class NinjaOneConnector:
    connector_id = "ninjaone"

    def __init__(
        self,
        transport: NinjaOneTransport,
        operation_bindings: dict[str, NinjaOneOperationBinding] | None = None,
        dynamic_executor: Any | None = None,
    ) -> None:
        self._transport = transport
        self._bindings = dict(operation_bindings or NINJAONE_OPERATION_BINDINGS)
        self._dynamic_executor = dynamic_executor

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
            if operation_id.startswith("ninjaone.openapi.") and self._dynamic_executor is not None:
                return await self._dynamic_executor.invoke(
                    operation_id=operation_id, payload=payload, context=context,
                )
            raise LookupError(f"NinjaOne operation is not registered: {operation_id}")
        if operation_id == "end_user.device_access.add":
            if binding.method != "PATCH" or set(payload) != {
                "end_user_id", "end_user_email", "add_device_ids", "acknowledge_cross_organization"
            }:
                raise ValueError("NinjaOne end-user device-access accepts only a user ID, unique device IDs, and explicit cross-organization acknowledgement.")
            end_user_id = payload["end_user_id"]
            device_ids = payload["add_device_ids"]
            acknowledged = payload["acknowledge_cross_organization"]
            end_user_email = payload["end_user_email"]
            if isinstance(end_user_id, bool) or not isinstance(end_user_id, int) or end_user_id <= 0:
                raise ValueError("NinjaOne end_user_id must be a positive integer.")
            if (
                not isinstance(end_user_email, str)
                or len(end_user_email) > 320
                or not re.fullmatch(r"[^<>\s@]+@[^<>\s@]+\.[^<>\s@]+", end_user_email)
            ):
                raise ValueError("NinjaOne end_user_email must be a valid exact end-user email address.")
            if (
                not isinstance(device_ids, list) or not 1 <= len(device_ids) <= 100
                or any(isinstance(item, bool) or not isinstance(item, int) or item <= 0 for item in device_ids)
                or len(device_ids) != len(set(device_ids))
            ):
                raise ValueError("NinjaOne add_device_ids must contain one to 100 unique positive integer IDs.")
            if not isinstance(acknowledged, bool):
                raise ValueError("Cross-organization acknowledgement must be an explicit boolean.")
            path = binding.path.replace("{end_user_id}", quote(str(end_user_id), safe=""))
            result = await self._transport.request(
                "PATCH", path, {"addDeviceIds": device_ids}, context,
            )
            return {
                "accepted": result.get("accepted") is True,
                "http_status": result.get("http_status", 0),
                "end_user_id": end_user_id,
                "added_device_ids": device_ids,
                "completion_confirmed": False,
                "vendor_response": result.get("response", {}),
            }
        if operation_id == "automation.script.run":
            if binding.method != "POST" or set(payload) - {"device_id", "script_id", "run_as", "parameters"} or not {
                "device_id", "script_id", "run_as"
            }.issubset(payload):
                raise ValueError("NinjaOne script runs accept only a device, library script ID, run-as option and declared parameters.")
            device_id = payload["device_id"]
            script_id = payload["script_id"]
            run_as = payload["run_as"]
            if isinstance(device_id, bool) or not isinstance(device_id, int) or device_id <= 0:
                raise ValueError("NinjaOne device_id must be a positive integer.")
            if isinstance(script_id, bool) or not isinstance(script_id, int) or script_id <= 0:
                raise ValueError("NinjaOne script_id must be a positive integer.")
            if not isinstance(run_as, str) or not run_as.strip() or len(run_as) > 256 or not run_as.isprintable():
                raise ValueError("NinjaOne run_as must be a non-empty server-issued option.")
            options_path = f"/v2/device/{device_id}/scripting/options"
            options = await self._transport.request("GET", options_path, {}, context)
            _validate_available_script(options, script_id)
            allowed_run_as = {item["value"] for item in normalize_run_as_options(options)}
            if run_as not in allowed_run_as:
                raise ValueError("Selected run-as value is not available for this device.")

            # The global Automation Library catalogue provides the declared
            # parameter/variable contract; device scripting-options separately
            # proves that this exact SCRIPT is runnable on this target.
            raw_catalogue = await self._transport.request("GET", "/v2/automation/scripts", {}, context)
            raw_scripts = (
                raw_catalogue if isinstance(raw_catalogue, list)
                else raw_catalogue.get("items", []) if isinstance(raw_catalogue, dict)
                else []
            )
            typed_scripts = [
                {**item, "type": "SCRIPT"}
                for item in raw_scripts
                if isinstance(item, dict)
            ] if isinstance(raw_scripts, list) else []
            script_definition = find_library_script(typed_scripts, script_id)
            parameters = payload.get("parameters")
            try:
                _, _, parameter_string = validate_script_parameters(
                    script_definition, parameters,
                )
            except ScriptParameterError as exc:
                raise ValueError(str(exc)) from exc
            parameters_supplied = bool(parameter_string)

            activity_path = f"/v2/device/{device_id}/activities"
            baseline = await self._transport.request("GET", activity_path, {"pageSize": 200}, context)
            cursor = baseline.get("lastNodeActivityId") if isinstance(baseline, dict) else None
            if isinstance(cursor, bool) or not isinstance(cursor, int) or cursor < 0:
                cursor = None
            submitted_at = int(time.time())
            activity_tracking = {
                "device_id": device_id,
                "script_id": script_id,
                "script_name": str(script_definition.get("name") or f"Library script {script_id}")[:200],
                "activity_cursor": cursor,
                "submitted_at_epoch": submitted_at,
                "parameters_supplied": parameters_supplied,
            }
            vendor_payload = {"type": "SCRIPT", "id": script_id, "runAs": run_as}
            if parameter_string:
                vendor_payload["parameters"] = parameter_string
            path = binding.path.replace("{device_id}", quote(str(device_id), safe=""))
            try:
                result = await self._transport.request("POST", path, vendor_payload, context)
            except Exception as exc:
                message = str(exc).lower()
                if (
                    "rejected the script submission (http 4" in message
                    or "rejected the integration identity" in message
                ):
                    raise
                raise NinjaOneSubmissionUnknown(activity_tracking) from exc
            if not isinstance(result, dict):
                raise NinjaOneSubmissionUnknown(activity_tracking)
            result["activity_tracking"] = activity_tracking
            return result
        if binding.method != "GET":
            raise ValueError("Only the reviewed NinjaOne script-run operation may use POST.")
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
        if operation_id == "automation.scripts.list" and isinstance(result, list):
            return {"items": result}
        if not isinstance(result, dict):
            raise ValueError("NinjaOne transport returned an unexpected response shape.")
        return result
