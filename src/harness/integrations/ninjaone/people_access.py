"""NinjaOne people resolution and exact end-user device-access workflows.

People resolution is evidence-driven: exact full-name/email/token matching only, and the
search must be complete across all supported people inventories before a selection is
presented as safe. Only the dedicated end-user resource can receive the device-access
mutation. This module never performs a write; it only prepares approval envelopes and
provides readback verification.
"""
from __future__ import annotations

import re
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.approvals.service import ApprovalService
from harness.integrations.ninjaone.adapter import DEVICE_ACCESS_TOOL_ID
from harness.persistence.models import (
    NinjaOneOpenAPICatalogRow,
    NinjaOneOpenAPIOperationRow,
)
from harness.security.models import PrincipalContext


APPROVER_ROLES = ("it-admin", "security-admin", "platform-owner")
MAX_PEOPLE_PAGES = 20
MAX_PEOPLE_ROWS = 10000
MAX_ACCESS_DEVICES = 100


class PeopleAccessError(RuntimeError):
    pass


class PeopleInventoryIncomplete(PeopleAccessError):
    pass


class PeopleIdentityNotFound(PeopleAccessError):
    pass


class EndUserRequired(PeopleAccessError):
    pass


class AccessibleDeviceListUnavailable(PeopleAccessError):
    pass


class CrossOrganizationAcknowledgementRequired(PeopleAccessError):
    def __init__(self, *, user_organization: Any, device_organizations: list[Any]) -> None:
        self.user_organization = user_organization
        self.device_organizations = device_organizations
        super().__init__(
            "One or more requested devices belong to a different organization. "
            "Review the organization IDs and resubmit with explicit cross-organization acknowledgement."
        )


class AccessAlreadyGranted(PeopleAccessError):
    def __init__(self, device_ids: list[int]) -> None:
        self.device_ids = device_ids
        super().__init__("The end user already has access to every requested device.")


class PeopleOperationUnavailable(PeopleAccessError):
    pass


def _normalize(value: Any) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def _record_name(row: dict[str, Any]) -> str:
    full = " ".join(
        str(row.get(key) or "").strip()
        for key in ("firstName", "lastName")
        if str(row.get(key) or "").strip()
    )
    return str(
        row.get("name")
        or row.get("displayName")
        or row.get("systemName")
        or full
        or row.get("email")
        or row.get("id")
        or "Unknown"
    )


def _exact_person_match(query: str, row: dict[str, Any]) -> bool:
    normalized = _normalize(query)
    if not normalized:
        return False
    email = _normalize(row.get("email") or row.get("emailAddress"))
    first = _normalize(row.get("firstName") or row.get("first_name"))
    last = _normalize(row.get("lastName") or row.get("last_name"))
    full = " ".join(part for part in (first, last) if part)
    display = _normalize(row.get("name") or row.get("displayName"))
    if normalized in {email, full, display}:
        return True
    if len(normalized.split()) == 1:
        return normalized in set((first + " " + last + " " + display).split())
    return False


def _positive_id(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise PeopleAccessError(f"{label} must be a positive integer.")
    return value


def _extract_collection(result: Any) -> tuple[list[dict[str, Any]], int | None, Any, bool]:
    if isinstance(result, list):
        return [item for item in result if isinstance(item, dict)], None, None, False
    if not isinstance(result, dict):
        raise PeopleInventoryIncomplete("NinjaOne people endpoint returned an unsupported response shape.")
    for key in ("items", "data", "results", "users", "endUsers", "technicians", "contacts"):
        value = result.get(key)
        if isinstance(value, list):
            rows = [item for item in value if isinstance(item, dict)]
            total = next(
                (result[name] for name in ("total", "totalCount", "totalItems") if isinstance(result.get(name), int)),
                None,
            )
            next_value = next(
                (
                    result[name] for name in (
                        "nextCursor", "nextPageToken", "continuationToken",
                        "next", "after", "cursor",
                    )
                    if result.get(name) not in (None, "", False)
                ),
                None,
            )
            has_more = result.get("hasMore") is True or result.get("has_more") is True
            return rows, total, next_value, has_more
    raise PeopleInventoryIncomplete("NinjaOne people response did not contain a supported collection field.")


def _continuation_value(value: Any) -> str | int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str):
        candidate = value.strip()
        if not candidate or len(candidate) > 256 or "://" in candidate or candidate.startswith("/"):
            return None
        if any(ord(char) < 32 or ord(char) == 127 for char in candidate):
            return None
        return candidate
    return None


def _validate_access_patch_definition(operation: NinjaOneOpenAPIOperationRow) -> int:
    """Require the exact documented PATCH request contract before enabling this workflow."""
    if (
        operation.method != "PATCH"
        or operation.path != "/v2/user/end-user/{id}/device-access"
        or operation.deprecated
    ):
        raise PeopleOperationUnavailable(
            "The current NinjaOne catalogue does not contain the exact supported end-user device-access PATCH."
        )
    path_parameters = [
        item for item in operation.parameters_json
        if item.get("in") == "path" and item.get("name") == "id" and item.get("required") is True
    ]
    schema = operation.request_body_schema_json
    properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
    add_ids = properties.get("addDeviceIds", {}) if isinstance(properties, dict) else {}
    if (
        len(path_parameters) != 1
        or not isinstance(schema, dict)
        or schema.get("type") != "object"
        or "addDeviceIds" not in (schema.get("required") or [])
        or not isinstance(add_ids, dict)
        or add_ids.get("type") != "array"
        or not isinstance(add_ids.get("items"), dict)
        or add_ids["items"].get("type") != "integer"
    ):
        raise PeopleOperationUnavailable(
            "The current NinjaOne access PATCH schema does not support the required addDeviceIds integer array contract."
        )
    maximum = add_ids.get("maxItems", MAX_ACCESS_DEVICES)
    if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < 1:
        raise PeopleOperationUnavailable(
            "The current NinjaOne access PATCH schema has an invalid addDeviceIds maxItems constraint."
        )
    # The application intentionally chooses a stricter maximum than the vendor if needed.
    return min(MAX_ACCESS_DEVICES, maximum)


class NinjaOnePeopleAccessService:
    """Tenant-bound read resolution and exact approval preparation."""

    PEOPLE_INVENTORIES = (
        ("/v2/user/end-users", "end_user"),
        ("/v2/users", "users"),
        ("/v2/user/technicians", "technician"),
        ("/v2/contacts", "contact"),
    )

    def __init__(self, sessions: async_sessionmaker[AsyncSession], gateway: Any) -> None:
        self._sessions = sessions
        self._gateway = gateway

    async def _operation(self, tenant_id: str, method: str, path: str) -> NinjaOneOpenAPIOperationRow:
        key = f"{method.upper()}:{path}"
        async with self._sessions() as session:
            latest = await session.scalar(select(func.max(
                NinjaOneOpenAPICatalogRow.catalog_version
            )).where(NinjaOneOpenAPICatalogRow.tenant_id == tenant_id))
            if latest is None:
                raise PeopleOperationUnavailable("Import a NinjaOne OpenAPI catalogue before using People and Access.")
            row = await session.scalar(select(NinjaOneOpenAPIOperationRow).where(
                NinjaOneOpenAPIOperationRow.tenant_id == tenant_id,
                NinjaOneOpenAPIOperationRow.catalog_version == latest,
                NinjaOneOpenAPIOperationRow.operation_key == key,
            ))
        if row is None:
            raise PeopleOperationUnavailable(
                f"The required reviewed NinjaOne API operation is missing from the current catalogue: {key}."
            )
        return row

    @staticmethod
    def _operation_payload(
        operation: NinjaOneOpenAPIOperationRow,
        *, path_values: dict[str, Any] | None = None,
        query_values: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        path_values = path_values or {}
        query_values = query_values or {}
        payload: dict[str, Any] = {}
        for parameter in operation.parameters_json:
            name = parameter["name"]
            if parameter["in"] == "path":
                if name not in path_values:
                    raise PeopleAccessError(f"Required path parameter '{name}' was not supplied.")
                payload["path_" + re.sub(r"[^A-Za-z0-9_]", "_", name)] = path_values[name]
            elif parameter["in"] == "query" and name in query_values:
                payload["query_" + re.sub(r"[^A-Za-z0-9_]", "_", name)] = query_values[name]
        return payload

    async def _invoke_read(
        self,
        *,
        principal: PrincipalContext,
        operation: NinjaOneOpenAPIOperationRow,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            resolved, policy, contract, decision = await self._gateway.evaluate_runtime(
                principal=principal,
                tool_id=operation.runtime_operation_id,
                payload=payload,
            )
        except Exception as exc:
            raise PeopleInventoryIncomplete(
                f"Current authorization or reviewed read-tool configuration is unavailable for {operation.operation_key}."
            ) from exc
        if decision.effect != "ALLOW":
            raise PeopleInventoryIncomplete(
                f"Current policy did not allow the required people/device read ({decision.reason_code})."
            )
        try:
            outcome = await self._gateway.invoke(
                principal=resolved,
                policy=policy,
                tool_id=contract.tool_id,
                payload=payload,
                trace_id=str(uuid4()),
                action_id=str(uuid4()),
            )
        except Exception as exc:
            raise PeopleInventoryIncomplete(
                f"NinjaOne read operation failed for {operation.operation_key}; the result is incomplete."
            ) from exc
        result = outcome.get("result")
        if not isinstance(result, dict):
            raise PeopleInventoryIncomplete("NinjaOne read operation returned an invalid result object.")
        return result

    async def _read_path(
        self,
        *, principal: PrincipalContext, path: str,
        path_values: dict[str, Any] | None = None,
        query_values: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        operation = await self._operation(principal.tenant_id, "GET", path)
        payload = self._operation_payload(
            operation, path_values=path_values, query_values=query_values,
        )
        return await self._invoke_read(principal=principal, operation=operation, payload=payload)

    async def _read_collection(
        self,
        *, principal: PrincipalContext, path: str, query_values: dict[str, Any] | None = None,
    ) -> tuple[list[dict[str, Any]], bool, str | None]:
        operation = await self._operation(principal.tenant_id, "GET", path)
        params = [item for item in operation.parameters_json if item["in"] == "query"]
        names = {item["name"] for item in params}
        query = dict(query_values or {})
        page_size_name = next(
            (name for name in ("pageSize", "page_size", "limit") if name in names),
            None,
        )
        cursor_name = next(
            (name for name in ("after", "cursor", "pageToken", "continuationToken") if name in names),
            None,
        )
        offset_name = next((name for name in ("offset", "startIndex") if name in names), None)
        page_size = 1000
        if page_size_name:
            parameter = next(item for item in params if item["name"] == page_size_name)
            schema = parameter.get("schema") or {}
            maximum = schema.get("maximum")
            page_size = min(1000, int(maximum)) if isinstance(maximum, int) and maximum > 0 else 1000
            query[page_size_name] = page_size

        combined: list[dict[str, Any]] = []
        seen_cursors: set[str] = set()
        cursor_value: str | int | None = None
        offset = 0
        for page_number in range(MAX_PEOPLE_PAGES):
            if cursor_name and page_number > 0 and cursor_value is not None:
                query[cursor_name] = cursor_value
            if offset_name:
                query[offset_name] = offset
            result = await self._invoke_read(
                principal=principal, operation=operation,
                payload=self._operation_payload(operation, query_values=query),
            )
            rows, total, next_raw, has_more = _extract_collection(result)
            combined.extend(rows)
            if len(combined) > MAX_PEOPLE_ROWS:
                return combined[:MAX_PEOPLE_ROWS], False, "The people inventory exceeded the 10,000-record safety limit."
            if total is not None and len(combined) >= total:
                return combined, True, None
            next_value = _continuation_value(next_raw)
            if next_raw not in (None, "", False) and next_value is None:
                return combined, False, "NinjaOne returned a continuation URL or unsupported cursor; the service will not follow arbitrary links."
            if next_value is not None:
                marker = str(next_value)
                if marker in seen_cursors:
                    return combined, False, "NinjaOne repeated a pagination cursor; the people inventory is incomplete."
                seen_cursors.add(marker)
                cursor_value = next_value
                continue
            if has_more:
                return combined, False, "NinjaOne indicated more people records but did not provide a safe continuation cursor."
            if offset_name and len(rows) == page_size and len(rows) > 0:
                offset += len(rows)
                continue
            if total is not None and len(combined) < total:
                return combined, False, f"NinjaOne reported {total} records but returned only {len(combined)}."
            if page_size_name and len(rows) >= page_size and total is None:
                return combined, False, "The API page reached its limit without a total count or continuation cursor."
            return combined, True, None
        return combined, False, f"The people inventory exceeded the {MAX_PEOPLE_PAGES}-page safety limit."

    def _classify_user_row(self, row: dict[str, Any]) -> str:
        user_type = str(row.get("userType") or row.get("type") or "").upper()
        if user_type in {"END_USER", "ENDUSER"}:
            return "end_user"
        if user_type == "TECHNICIAN":
            return "technician"
        return "console_user"

    async def search_people(self, *, principal: PrincipalContext, query: str) -> dict[str, Any]:
        cleaned = str(query or "").strip()
        normalized = _normalize(cleaned)
        if len(normalized) < 2 or len(cleaned) > 256:
            raise PeopleAccessError("Provide at least two characters of an exact name or email address.")
        inventory_records: list[dict[str, Any]] = []
        warnings: list[str] = []
        # All supported people inventories must be readable and complete before a
        # result can be used for a state-changing workflow.
        end_user_ids: set[str] = set()
        for path, inventory_kind in self.PEOPLE_INVENTORIES:
            query_values: dict[str, Any] = {}
            if inventory_kind == "users":
                query_values["includeRoles"] = True
            rows, complete, note = await self._read_collection(
                principal=principal, path=path, query_values=query_values,
            )
            if not complete:
                warnings.append(note or f"{path} is incomplete.")
            if inventory_kind == "end_user":
                end_user_ids.update(str(row.get("id")) for row in rows if row.get("id") is not None)
            for row in rows:
                if inventory_kind == "end_user":
                    category = "end_user"
                elif inventory_kind == "technician":
                    category = "technician"
                elif inventory_kind == "contact":
                    category = "contact"
                else:
                    category = self._classify_user_row(row)
                    if category == "console_user" and row.get("id") is not None and str(row.get("id")) in end_user_ids:
                        category = "end_user"
                if _exact_person_match(cleaned, row):
                    inventory_records.append({"category": category, "row": row})

        if warnings:
            return {
                "query": cleaned, "complete": False, "matches": [],
                "warnings": warnings,
                "note": "Identity matching was not completed because one or more NinjaOne people inventories were incomplete. No identity was selected.",
            }

        deduplicated: dict[tuple[str, str], dict[str, Any]] = {}
        for item in inventory_records:
            row = item["row"]
            record_id = row.get("id")
            identity = (
                item["category"],
                str(record_id) if record_id is not None else _normalize(row.get("email") or _record_name(row)),
            )
            prior = deduplicated.get(identity)
            if prior is None or len(row) > len(prior["row"]):
                deduplicated[identity] = item

        matches = []
        for (category, _key), item in sorted(
            deduplicated.items(), key=lambda pair: (pair[0][0], _record_name(pair[1]["row"]).casefold())
        ):
            row = item["row"]
            matches.append({
                "category": category,
                "id": row.get("id"),
                "name": _record_name(row),
                "email": row.get("email") or row.get("emailAddress"),
                "organization_id": row.get("organizationId"),
                "user_type": row.get("userType") or row.get("type"),
            })
        return {
            "query": cleaned,
            "complete": True,
            "total_matches": len(matches),
            "ambiguous": len(matches) > 1,
            "matches": matches,
            "note": (
                "Multiple records match. Select an exact end-user record by ID before preparing an access request."
                if len(matches) > 1
                else "Only exact email, full-name, or complete first/last-name token matches are returned."
            ),
        }

    async def get_end_user(
        self, *, principal: PrincipalContext, end_user_id: int,
        expected_email: str | None = None,
    ) -> dict[str, Any]:
        end_user_id = _positive_id(end_user_id, "end_user_id")
        result = await self._read_path(
            principal=principal, path="/v2/user/end-user/{id}",
            path_values={"id": end_user_id},
        )
        returned_id = result.get("id")
        if isinstance(returned_id, bool) or str(returned_id) != str(end_user_id):
            raise PeopleIdentityNotFound("NinjaOne end-user details did not return the exact requested record ID.")
        user_type = str(result.get("userType") or result.get("type") or "").upper()
        if user_type in {"TECHNICIAN", "CONSOLE_USER", "CONSOLE"}:
            raise EndUserRequired("The selected NinjaOne person is not an end-user record.")
        if expected_email is not None:
            actual_email = str(result.get("email") or result.get("emailAddress") or "").strip().casefold()
            if not expected_email.strip() or actual_email != expected_email.strip().casefold():
                raise EndUserRequired(
                    "The selected end-user ID no longer matches the exact email address confirmed during identity resolution."
                )
        if "accessibleDeviceIds" not in result or not isinstance(result.get("accessibleDeviceIds"), list):
            raise AccessibleDeviceListUnavailable(
                "The end-user details response did not contain accessibleDeviceIds; existing access cannot be verified."
            )
        return result

    async def get_device(self, *, principal: PrincipalContext, device_id: int) -> dict[str, Any]:
        device_id = _positive_id(device_id, "device_id")
        result = await self._read_path(
            principal=principal, path="/v2/device/{id}",
            path_values={"id": device_id},
        )
        returned_id = result.get("id")
        if isinstance(returned_id, bool) or str(returned_id) != str(device_id):
            raise PeopleIdentityNotFound("NinjaOne device details did not return the exact requested device ID.")
        return result

    @staticmethod
    def _safe_device_summary(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row.get("id"),
            "name": row.get("systemName") or row.get("displayName") or row.get("name"),
            "dns_name": row.get("dnsName"),
            "organization_id": row.get("organizationId"),
            "status": row.get("status"),
        }

    async def accessible_devices(
        self, *, principal: PrincipalContext, end_user_id: int,
    ) -> dict[str, Any]:
        user = await self.get_end_user(principal=principal, end_user_id=end_user_id)
        ids = []
        for value in user["accessibleDeviceIds"]:
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                ids.append(value)
            elif isinstance(value, str) and value.isdigit() and int(value) > 0:
                ids.append(int(value))
        ids = list(dict.fromkeys(ids))
        devices = []
        errors = []
        for device_id in ids[:MAX_PEOPLE_ROWS]:
            try:
                device = await self.get_device(principal=principal, device_id=device_id)
                devices.append(self._safe_device_summary(device))
            except PeopleAccessError as exc:
                errors.append({"device_id": device_id, "error": str(exc)})
        return {
            "end_user": {
                "id": end_user_id,
                "name": _record_name(user),
                "email": user.get("email") or user.get("emailAddress"),
                "organization_id": user.get("organizationId"),
            },
            "accessible_device_ids": ids,
            "accessible_count": len(ids),
            "assigned_device_ids": user.get("assignedDeviceIds", []),
            "assigned_count": len(user.get("assignedDeviceIds", [])) if isinstance(user.get("assignedDeviceIds"), list) else None,
            "devices": devices,
            "complete": not errors and len(devices) == len(ids),
            "errors": errors,
            "note": "accessibleDeviceIds are direct end-user access. assignedDeviceIds are reported separately and are not treated as accessible access.",
        }

    async def _reviewed_access_contract(
        self, *, principal: PrincipalContext, payload: dict[str, Any],
    ):
        access_operation = await self._operation(
            principal.tenant_id, "PATCH", "/v2/user/end-user/{id}/device-access",
        )
        _validate_access_patch_definition(access_operation)
        try:
            resolved, policy, contract, decision = await self._gateway.evaluate_runtime(
                principal=principal, tool_id=DEVICE_ACCESS_TOOL_ID, payload=payload,
            )
        except Exception as exc:
            raise PeopleAccessError("The end-user device-access tool is not enabled or current authorization could not be verified.") from exc
        if (
            contract.integration_id != "ninjaone"
            or contract.operation_id != "end_user.device_access.add"
            or contract.risk != "high"
            or contract.permission != "access:grant"
            or not contract.resource_scope_required
            or contract.resource_ref_field != "end_user_id"
            or contract.idempotency != "never_retry"
        ):
            raise PeopleAccessError("The registered device-access tool does not match the fixed approved operation contract.")
        if decision.effect == "DENY":
            raise PermissionError(f"{decision.reason_code}: {decision.reason}")
        if decision.effect != "REQUIRE_APPROVAL":
            raise PermissionError("Tenant policy must require approval for end-user device-access changes.")
        return resolved, policy, contract, decision

    async def prepare_device_access_request(
        self, *, principal: PrincipalContext, end_user_id: int,
        end_user_email: str,
        device_ids: list[int], acknowledge_cross_organization: bool,
        approvals: ApprovalService,
    ) -> dict[str, Any]:
        if principal.principal_type != "technician" or not principal.session_id:
            raise PermissionError("A signed-in technician browser session is required.")
        access_operation = await self._operation(
            principal.tenant_id, "PATCH", "/v2/user/end-user/{id}/device-access",
        )
        maximum_device_ids = _validate_access_patch_definition(access_operation)
        if not device_ids or len(device_ids) > maximum_device_ids:
            raise PeopleAccessError(
                f"Request between one and {maximum_device_ids} device IDs per approval."
            )
        if len(device_ids) != len(set(device_ids)):
            raise PeopleAccessError("Device IDs must be unique within an access request.")
        for value in device_ids:
            _positive_id(value, "device_id")

        user = await self.get_end_user(
            principal=principal, end_user_id=end_user_id, expected_email=end_user_email,
        )
        existing = {
            int(value) for value in user["accessibleDeviceIds"]
            if isinstance(value, (int, str)) and not isinstance(value, bool) and str(value).isdigit()
        }
        already_accessible = sorted(set(device_ids).intersection(existing))
        add_ids = sorted(set(device_ids).difference(existing))
        if not add_ids:
            raise AccessAlreadyGranted(already_accessible)

        device_records = [await self.get_device(principal=principal, device_id=value) for value in add_ids]
        user_org = user.get("organizationId")
        cross_org = sorted({
            device.get("organizationId")
            for device in device_records
            if user_org is not None
            and device.get("organizationId") is not None
            and str(device.get("organizationId")) != str(user_org)
        }, key=str)
        if cross_org and not acknowledge_cross_organization:
            raise CrossOrganizationAcknowledgementRequired(
                user_organization=user_org, device_organizations=cross_org,
            )

        payload = {
            "end_user_id": end_user_id,
            "end_user_email": end_user_email.strip().casefold(),
            "add_device_ids": add_ids,
            "acknowledge_cross_organization": bool(acknowledge_cross_organization),
        }
        resolved, _policy, contract, decision = await self._reviewed_access_contract(
            principal=principal, payload=payload,
        )
        user_name = _record_name(user)
        user_email = user.get("email") or user.get("emailAddress") or "no email"
        targets = [
            self._safe_device_summary(item) | {"name": (
                item.get("systemName") or item.get("displayName") or item.get("name") or f"Device {item.get('id')}"
            )}
            for item in device_records
        ]
        target_text = ", ".join(
            f"{item['name']} (ID {item['id']}, DNS {item.get('dns_name') or 'not returned'}, org {item.get('organization_id') or 'unknown'})"
            for item in targets
        )
        notes = []
        if already_accessible:
            notes.append("Already accessible and omitted: " + ", ".join(str(item) for item in already_accessible))
        if cross_org:
            notes.append(
                f"Cross-organization acknowledgement supplied: end user organization {user_org}; "
                f"target device organizations {', '.join(str(item) for item in cross_org)}"
            )
        summary = (
            f"Add NinjaOne device access for {user_name} ({user_email}, end-user ID {end_user_id}) "
            f"to {len(add_ids)} device(s): {target_text}."
            + (" " + ". ".join(notes) + "." if notes else "")
            + " The change will not be submitted until a separate approver approves it."
        )
        action_id = str(uuid4())
        pending = await approvals.create(
            requester=resolved,
            contract=contract,
            payload=payload,
            action_id=action_id,
            policy_version=decision.policy_version,
            action_summary=summary,
            required_approver_roles=APPROVER_ROLES,
        )
        return {
            "approval_id": pending.approval_id,
            "action_id": action_id,
            "idempotency_key": str(uuid4()),
            "status": pending.status,
            "expires_at_epoch": pending.expires_at_epoch,
            "action_summary": summary,
            "required_approver_roles": list(APPROVER_ROLES),
            "end_user": {"id": end_user_id, "name": user_name, "email": user_email},
            "requested_device_ids": device_ids,
            "already_accessible_device_ids": already_accessible,
            "devices_to_add": targets,
            "approval_required": True,
            "submission_performed": False,
        }

    async def revalidate_device_access_request(
        self, *, principal: PrincipalContext, end_user_id: int,
        end_user_email: str,
        device_ids: list[int], acknowledge_cross_organization: bool,
    ) -> dict[str, Any]:
        access_operation = await self._operation(
            principal.tenant_id, "PATCH", "/v2/user/end-user/{id}/device-access",
        )
        maximum_device_ids = _validate_access_patch_definition(access_operation)
        if not device_ids or len(device_ids) > maximum_device_ids:
            raise PeopleAccessError(
                f"The approved request exceeds the current OpenAPI access PATCH limit of {maximum_device_ids} device IDs."
            )
        user = await self.get_end_user(
            principal=principal, end_user_id=end_user_id, expected_email=end_user_email,
        )
        existing = {
            int(value) for value in user["accessibleDeviceIds"]
            if isinstance(value, (int, str)) and not isinstance(value, bool) and str(value).isdigit()
        }
        overlap = sorted(set(device_ids).intersection(existing))
        if overlap:
            raise AccessAlreadyGranted(overlap)
        devices = [await self.get_device(principal=principal, device_id=value) for value in device_ids]
        user_org = user.get("organizationId")
        cross_org = sorted({
            item.get("organizationId") for item in devices
            if user_org is not None and item.get("organizationId") is not None
            and str(item.get("organizationId")) != str(user_org)
        }, key=str)
        if cross_org and not acknowledge_cross_organization:
            raise CrossOrganizationAcknowledgementRequired(
                user_organization=user_org, device_organizations=cross_org,
            )
        return {"end_user": user, "devices": devices}

    async def verify_device_access(
        self, *, principal: PrincipalContext, payload: dict[str, Any],
    ) -> dict[str, Any]:
        user = await self.get_end_user(
            principal=principal, end_user_id=int(payload["end_user_id"]),
            expected_email=str(payload["end_user_email"]),
        )
        accessible = {
            int(value) for value in user["accessibleDeviceIds"]
            if isinstance(value, (int, str)) and not isinstance(value, bool) and str(value).isdigit()
        }
        requested = set(payload["add_device_ids"])
        verified = requested.issubset(accessible)
        return {
            "verified": verified,
            "summary": (
                "NinjaOne end-user accessibleDeviceIds readback contains every approved device ID."
                if verified else
                "NinjaOne readback does not yet show every approved device in accessibleDeviceIds."
            ),
            "evidence": {
                "end_user_id": payload["end_user_id"],
                "requested_device_ids": sorted(requested),
                "accessible_device_ids": sorted(accessible),
                "missing_device_ids": sorted(requested - accessible),
                "assigned_device_ids": user.get("assignedDeviceIds", []),
            },
        }


class NinjaOneDeviceAccessVerifier:
    def __init__(self, people: NinjaOnePeopleAccessService) -> None:
        self._people = people

    async def verify(self, *, payload: dict[str, Any], operation_result: dict[str, Any], principal: PrincipalContext):
        from harness.execution.verification import VerificationResult

        result = await self._people.verify_device_access(
            principal=principal, payload=payload,
        )
        return VerificationResult(
            verified=result["verified"],
            summary=result["summary"],
            evidence=result["evidence"],
        )
