"""Allowlisted ServiceNow Incident Table API operations.

The table name and API version are fixed in code. No caller-supplied table, URL, HTTP
method, or delete operation is accepted.
"""

from typing import Any
from urllib.parse import quote

from harness.integrations.base import ConnectorExecutionContext
from harness.integrations.http import FixedOriginRESTTransport


class ServiceNowConnector:
    connector_id = "servicenow"

    def __init__(self, transport: FixedOriginRESTTransport) -> None:
        self._transport = transport

    async def health_check(self) -> dict[str, Any]:
        return {"status": "configured", "resource": "incident"}

    async def invoke(
        self,
        operation_id: str,
        payload: dict[str, Any],
        context: ConnectorExecutionContext,
    ) -> dict[str, Any]:
        if operation_id == "incident.list":
            params = {
                "sysparm_limit": self._bounded_limit(payload),
                "sysparm_fields": "sys_id,number,short_description,state,priority,assigned_to,sys_updated_on",
            }
            if "sysparm_query" in payload:
                query = payload["sysparm_query"]
                if not isinstance(query, str) or len(query) > 512:
                    raise ValueError("sysparm_query must be a string up to 512 characters.")
                params["sysparm_query"] = query
            return await self._transport.request(
                method="GET", path="/api/now/table/incident",
                context=context, params=params,
            )
        if operation_id == "incident.get":
            sys_id = self._required_sys_id(payload)
            return await self._transport.request(
                method="GET", path=f"/api/now/table/incident/{quote(sys_id, safe='')}",
                context=context,
                params={"sysparm_fields": "sys_id,number,short_description,description,state,priority,assigned_to,assignment_group,sys_updated_on"},
            )
        if operation_id == "incident.create":
            body = self._incident_body(payload, create=True)
            return await self._transport.request(
                method="POST", path="/api/now/table/incident",
                context=context, json_body=body,
            )
        if operation_id == "incident.update":
            sys_id = self._required_sys_id(payload)
            body = self._incident_body(payload, create=False)
            return await self._transport.request(
                method="PATCH",
                path=f"/api/now/table/incident/{quote(sys_id, safe='')}",
                context=context, json_body=body,
            )
        raise LookupError(f"ServiceNow operation is not allowlisted: {operation_id}")

    @staticmethod
    def _required_sys_id(payload: dict[str, Any]) -> str:
        value = payload.get("sys_id")
        if not isinstance(value, str) or not value.strip():
            raise ValueError("sys_id is required.")
        return value

    @staticmethod
    def _bounded_limit(payload: dict[str, Any]) -> int:
        value = payload.get("limit", 50)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 100:
            raise ValueError("limit must be an integer between 1 and 100.")
        return value

    @staticmethod
    def _incident_body(payload: dict[str, Any], *, create: bool) -> dict[str, Any]:
        allowed = {"short_description", "description", "urgency", "impact", "priority", "category", "subcategory", "assignment_group", "assigned_to", "comments", "work_notes"}
        body = {key: value for key, value in payload.items() if key in allowed}
        if not body:
            raise ValueError("At least one allowlisted incident field is required.")
        if create and not body.get("short_description"):
            raise ValueError("short_description is required when creating an incident.")
        return body
