"""Tenant-scoped NinjaOne OpenAPI discovery and reviewed GET execution bindings.

OpenAPI documents are treated as untrusted data. Discovery is broad; execution is
narrow and requires an explicit Platform Owner review plus a disabled AdminToolRow
which is later enabled through the normal admin control plane.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import time
from typing import Any
from urllib.parse import quote

from jsonschema import Draft202012Validator
from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from harness.admin.service import AdminControlPlane
from harness.governance.audit import AuditEventInput, SQLAlchemyAuditRepository
from harness.persistence.models import (
    AdminIntegrationRow,
    AdminToolRow,
    NinjaOneOpenAPIBindingRow,
    NinjaOneOpenAPICatalogRow,
    NinjaOneOpenAPIFieldRow,
    NinjaOneOpenAPIOperationRow,
)
from harness.security.models import PrincipalContext

MAX_SPEC_BYTES = 8 * 1024 * 1024
MAX_OPERATIONS = 5000
MAX_FIELDS = 100_000
MAX_REF_DEPTH = 32
MAX_SEARCH_LIMIT = 100
MAX_SEARCH_OFFSET = 100_000
EXECUTABLE_PERMISSION_IDS = {
    "device:read", "user:read", "group:read", "ticket:read",
    "policy:read", "automation:script:list",
}
EXECUTABLE_PREFIX = "ninjaone.openapi."


class OpenAPICatalogError(ValueError):
    pass


class OpenAPICatalogNotFound(LookupError):
    pass


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def catalog_digest(spec: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(spec).encode("utf-8")).hexdigest()


def _pointer(spec: dict[str, Any], ref: str) -> Any:
    if not ref.startswith("#/"):
        raise OpenAPICatalogError("Only local OpenAPI JSON Pointer references are accepted.")
    current: Any = spec
    for raw_part in ref[2:].split("/"):
        if re.search(r"~(?![01])", raw_part):
            raise OpenAPICatalogError("OpenAPI JSON Pointer contains an invalid escape sequence.")
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            raise OpenAPICatalogError(f"OpenAPI reference could not be resolved: {ref[:160]}")
    return current


def validate_reference_graph(value: Any, spec: dict[str, Any]) -> None:
    """Reject external and unresolved references anywhere in the uploaded document."""
    if isinstance(value, dict):
        ref = value.get("$ref")
        if ref is not None:
            if not isinstance(ref, str) or not ref.startswith("#/"):
                raise OpenAPICatalogError("External OpenAPI references are not accepted.")
            _pointer(spec, ref)
        for item in value.values():
            validate_reference_graph(item, spec)
    elif isinstance(value, list):
        for item in value:
            validate_reference_graph(item, spec)


def expand_local_refs(value: Any, spec: dict[str, Any], *, seen: frozenset[str] = frozenset(), depth: int = 0) -> Any:
    if depth > MAX_REF_DEPTH:
        raise OpenAPICatalogError("OpenAPI reference expansion exceeded its depth limit.")
    if isinstance(value, list):
        return [
            expand_local_refs(item, spec, seen=seen, depth=depth + 1)
            for item in value
        ]
    if not isinstance(value, dict):
        return value
    if "$ref" in value:
        ref = value["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/"):
            raise OpenAPICatalogError("External OpenAPI references are not accepted.")
        if ref in seen:
            return {
                "description": f"Recursive local OpenAPI schema reference: {ref[:128]}",
                "x-recursive-ref": True,
            }
        target = _pointer(spec, ref)
        expanded = expand_local_refs(
            target, spec, seen=seen | {ref}, depth=depth + 1,
        )
        siblings = {
            key: item for key, item in value.items() if key != "$ref"
        }
        if isinstance(expanded, dict):
            merged = {**expanded, **siblings}
        else:
            merged = expanded
        return expand_local_refs(
            merged, spec, seen=seen | {ref}, depth=depth + 1,
        )
    return {
        key: expand_local_refs(item, spec, seen=seen, depth=depth + 1)
        for key, item in value.items()
    }


def normalize_nullable(value: Any) -> Any:
    if isinstance(value, list):
        return [normalize_nullable(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: normalize_nullable(item) for key, item in value.items() if key != "nullable"}
    if value.get("nullable") is True and isinstance(result.get("type"), str):
        result["type"] = [result["type"], "null"]
    return result


def _semantic_delete(method: str, path: str, operation: dict[str, Any]) -> bool:
    if method == "DELETE":
        return True
    text = " ".join((
        path, str(operation.get("operationId") or ""),
        str(operation.get("summary") or ""), str(operation.get("description") or ""),
    )).lower()
    return bool(re.search(
        r"delete|remove|purge|destroy|erase|revoke|disable|decommission|terminate|reset|restart|reboot|execute|trigger|run|assign|grant|update|modify|create|install|uninstall|activate|deactivate|restore|approve|unlock|lock",
        text,
    ))


def _scalar_schema(schema: Any) -> bool:
    if not isinstance(schema, dict):
        return False
    schema_type = schema.get("type")
    return schema_type in {"string", "integer", "number", "boolean"} or (
        isinstance(schema_type, list)
        and len(schema_type) <= 2
        and all(item in {"string", "integer", "number", "boolean", "null"} for item in schema_type)
        and "null" in schema_type
    )


def _normalize_parameter(raw: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    expanded = expand_local_refs(raw, spec)
    if not isinstance(expanded, dict):
        raise OpenAPICatalogError("OpenAPI parameter definition is invalid.")
    schema = normalize_nullable(expanded.get("schema") or {})
    return {
        "name": str(expanded.get("name") or "")[:160],
        "in": str(expanded.get("in") or ""),
        "required": bool(expanded.get("required")),
        "description": str(expanded.get("description") or "")[:2000],
        "schema": schema,
        "style": expanded.get("style"),
        "explode": expanded.get("explode"),
        "deprecated": bool(expanded.get("deprecated", False)),
        "allowReserved": bool(expanded.get("allowReserved", False)),
    }


def _schema_field_entries(schema: Any, prefix: str, *, depth: int = 0) -> list[dict[str, Any]]:
    if depth > 32 or not isinstance(schema, dict):
        return []
    fields: list[dict[str, Any]] = []
    required_names = set(schema.get("required") or [])
    properties = schema.get("properties") or {}
    if isinstance(properties, dict):
        for name, child in properties.items():
            if not isinstance(child, dict):
                continue
            path = f"{prefix}.{name}"
            item = {
                "field_name": str(name)[:160], "field_path": path[:1024],
                "field_type": child.get("type"), "format": child.get("format"),
                "description": str(child.get("description") or "")[:2000],
                "required": str(name) in required_names, "schema_json": child,
            }
            fields.append(item)
            fields.extend(_schema_field_entries(child, path, depth=depth + 1))
    items = schema.get("items")
    if isinstance(items, dict):
        fields.extend(_schema_field_entries(items, prefix + "[]", depth=depth + 1))
    for composition in ("allOf", "oneOf", "anyOf"):
        children = schema.get(composition)
        if isinstance(children, list):
            for index, child in enumerate(children):
                fields.extend(_schema_field_entries(child, f"{prefix}.{composition}[{index}]", depth=depth + 1))
    return fields


def _response_schema(raw_operation: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    responses = expand_local_refs(raw_operation.get("responses") or {}, spec)
    if not isinstance(responses, dict):
        return {"type": "object", "additionalProperties": True}
    for status in ("200", "201", "202", "206", "default"):
        response = responses.get(status)
        if not isinstance(response, dict):
            continue
        content = response.get("content") or {}
        media = content.get("application/json") or content.get("*/*") or {}
        schema = media.get("schema") if isinstance(media, dict) else None
        if isinstance(schema, dict):
            return normalize_nullable(schema)
    return {"type": "object", "additionalProperties": True}


def _operation_normalized(path: str, method: str, path_item: dict[str, Any], raw: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    operation_key = f"{method}:{path}"
    digest = hashlib.sha256(operation_key.encode("utf-8")).hexdigest()[:24]
    operation_id = EXECUTABLE_PREFIX + digest
    shared = path_item.get("parameters") or []
    own = raw.get("parameters") or []
    parameters_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in list(shared) + list(own):
        parameter = _normalize_parameter(entry, spec)
        if parameter["name"] and parameter["in"]:
            parameters_by_key[(parameter["in"], parameter["name"])] = parameter
    parameters = list(parameters_by_key.values())
    request_body = raw.get("requestBody")
    if request_body is not None:
        request_body = expand_local_refs(request_body, spec)
    request_body_schema = None
    if isinstance(request_body, dict):
        body_content = request_body.get("content") or {}
        body_entry = body_content.get("application/json") or body_content.get("*/*") or {}
        raw_body_schema = body_entry.get("schema") if isinstance(body_entry, dict) else None
        if isinstance(raw_body_schema, dict):
            request_body_schema = normalize_nullable(raw_body_schema)
    deprecated = bool(raw.get("deprecated", False))
    reasons: list[str] = []
    if method != "GET":
        reasons.append("method_not_get")
    if (
        not path.startswith("/v2/") or path.startswith("//") or "://" in path
        or "\\" in path or "%" in path or "?" in path or "#" in path
        or any(ord(char) < 32 or ord(char) == 127 for char in path)
        or any(part in {".", ".."} for part in path.split("/"))
    ):
        reasons.append("path_outside_fixed_v2_api")
    if _semantic_delete(method, path, raw):
        reasons.append("delete_or_destructive_semantics")
    if deprecated:
        reasons.append("deprecated")
    if request_body is not None:
        reasons.append("request_body_not_supported_for_dynamic_read")
    if len([item for item in parameters if item["in"] == "path"]) > 1:
        reasons.append("multiple_path_parameters_require_specialized_scope_mapping")
    path_names = re.findall(r"\{([^{}]+)\}", path)
    declared_path_names = [item["name"] for item in parameters if item["in"] == "path"]
    if set(path_names) != set(declared_path_names) or len(path_names) != len(declared_path_names):
        reasons.append("missing_or_duplicate_path_parameter_definition")
    mapped_parameter_names: set[str] = set()
    for parameter in parameters:
        if parameter["in"] not in {"path", "query"}:
            reasons.append("unsupported_parameter_location")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", parameter["name"]):
            reasons.append("unsupported_parameter_name")
        if not _scalar_schema(parameter["schema"]):
            reasons.append("non_scalar_parameter")
        schema_type = parameter["schema"].get("type")
        if parameter["in"] == "path" and schema_type not in {"string", "integer", "number"}:
            reasons.append("unsupported_path_parameter_type")
        if parameter["deprecated"]:
            reasons.append("deprecated_parameter")
        allowed_styles = {"form"} if parameter["in"] == "query" else {"simple"}
        if parameter["style"] not in {None, *allowed_styles} or parameter["allowReserved"]:
            reasons.append("unsupported_parameter_serialization")
        if parameter["explode"] not in {None, False} and parameter["in"] == "path":
            reasons.append("unsupported_parameter_serialization")
        mapped_name = ("path_" if parameter["in"] == "path" else "query_") + re.sub(
            r"[^A-Za-z0-9_]", "_", parameter["name"]
        )
        if mapped_name in mapped_parameter_names:
            reasons.append("parameter_input_name_collision")
        mapped_parameter_names.add(mapped_name)
    if len(path) > 1024:
        reasons.append("path_too_long")
    unique_reasons = sorted(set(reasons))
    summary = str(raw.get("summary") or "")[:2000]
    description = str(raw.get("description") or "")[:6000]
    tags = [str(item)[:160] for item in (raw.get("tags") or [])[:32]]
    response_schema = _response_schema(raw, spec)
    request_schema = {"type": "object", "properties": {}, "additionalProperties": False, "required": []}
    for param in parameters:
        prefix = "path_" if param["in"] == "path" else "query_"
        name = prefix + re.sub(r"[^A-Za-z0-9_]", "_", param["name"])
        request_schema["properties"][name] = param["schema"]
        if param["required"] or param["in"] == "path":
            request_schema["required"].append(name)
    try:
        Draft202012Validator.check_schema(request_schema)
        Draft202012Validator.check_schema(response_schema)
    except Exception:
        if not unique_reasons:
            unique_reasons.append("unsupported_json_schema")
    fields: list[dict[str, Any]] = []
    for param in parameters:
        fields.append({
            "field_name": param["name"], "field_path": f"parameters.{param['in']}.{param['name']}",
            "field_type": param["schema"].get("type"), "format": param["schema"].get("format"),
            "description": param["description"], "required": param["required"],
            "schema_json": param["schema"],
        })
        fields.extend(_schema_field_entries(
            param["schema"], f"parameters.{param['in']}.{param['name']}",
        ))
    if request_body_schema is not None:
        for field in _schema_field_entries(request_body_schema, "request"):
            fields.append(field)
    for field in _schema_field_entries(response_schema, "response"):
        fields.append(field)
    return {
        "operation_key": operation_key,
        "runtime_operation_id": operation_id,
        "method": method, "path": path,
        "upstream_operation_id": str(raw.get("operationId") or "")[:256],
        "summary": summary, "description": description, "tags_json": tags,
        "parameters_json": parameters, "request_schema_json": request_schema,
        "request_body_schema_json": request_body_schema,
        "response_schema_json": response_schema, "deprecated": deprecated,
        "execution_class": "read_only_candidate" if not unique_reasons else "discovery_only",
        "discovery_reasons_json": unique_reasons,
        "searchable_text": " ".join((
            operation_key, str(raw.get("operationId") or ""), summary, description,
            " ".join(tags), " ".join(
                f'{p["name"]} {p["description"]} {canonical_json(p["schema"])}'
                for p in parameters
            ),
            canonical_json(request_body_schema or {}),
            canonical_json(response_schema),
        )).lower()[:24000],
        "fields": fields,
    }


def parse_openapi_document(spec: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    if not isinstance(spec, dict):
        raise OpenAPICatalogError("OpenAPI document must be a JSON object.")
    encoded = canonical_json(spec).encode("utf-8")
    if len(encoded) > MAX_SPEC_BYTES:
        raise OpenAPICatalogError("OpenAPI document exceeds the 8 MiB import limit.")
    validate_reference_graph(spec, spec)
    version = str(spec.get("openapi") or "")
    if not (version.startswith("3.0.") or version.startswith("3.1.")):
        raise OpenAPICatalogError("Only OpenAPI 3.0.x and 3.1.x documents are supported.")
    info = spec.get("info")
    if not isinstance(info, dict):
        raise OpenAPICatalogError("OpenAPI info must be an object.")
    components = spec.get("components") or {}
    if not isinstance(components, dict):
        raise OpenAPICatalogError("OpenAPI components must be an object.")
    component_schemas = components.get("schemas") or {}
    if not isinstance(component_schemas, dict):
        raise OpenAPICatalogError("OpenAPI component schemas must be an object.")
    paths = spec.get("paths")
    if not isinstance(paths, dict) or len(paths) > 3000:
        raise OpenAPICatalogError("OpenAPI paths must be an object with no more than 3000 entries.")
    operations: list[dict[str, Any]] = []
    for path, path_item_raw in paths.items():
        path_item = expand_local_refs(path_item_raw, spec)
        if not isinstance(path_item, dict):
            continue
        for method in ("get", "post", "put", "patch", "delete"):
            raw = path_item.get(method)
            if not isinstance(raw, dict):
                continue
            operations.append(_operation_normalized(str(path), method.upper(), path_item, raw, spec))
            if len(operations) > MAX_OPERATIONS:
                raise OpenAPICatalogError("OpenAPI document contains too many operations.")
    if not operations:
        raise OpenAPICatalogError("OpenAPI document contains no supported HTTP operations.")
    component_fields = 0
    for schema_name, raw_schema in component_schemas.items():
        expanded = normalize_nullable(expand_local_refs(raw_schema, spec))
        component_fields += len(_schema_field_entries(expanded, f"components.schemas.{schema_name}"))
    if sum(len(item["fields"]) for item in operations) + component_fields > MAX_FIELDS:
        raise OpenAPICatalogError("OpenAPI document contains too many searchable schema fields.")
    return operations, catalog_digest(spec)


class NinjaOneOpenAPICatalogService:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def import_document(
        self, *, principal: PrincipalContext, spec: dict[str, Any],
    ) -> dict[str, Any]:
        operations, digest = parse_openapi_document(spec)
        info = spec.get("info") or {}
        now = int(time.time())
        invalidated_binding_count = 0
        async with self._sessions() as session, session.begin():
            latest = await session.scalar(select(func.max(NinjaOneOpenAPICatalogRow.catalog_version)).where(
                NinjaOneOpenAPICatalogRow.tenant_id == principal.tenant_id,
            ))
            version = int(latest or 0) + 1
            prior_bindings = (await session.scalars(select(NinjaOneOpenAPIBindingRow).where(
                NinjaOneOpenAPIBindingRow.tenant_id == principal.tenant_id,
            ).with_for_update())).all()
            for prior_binding in prior_bindings:
                prior_tool = await session.get(AdminToolRow, {
                    "tenant_id": principal.tenant_id, "tool_id": prior_binding.tool_id,
                }, with_for_update=True)
                if prior_tool is not None:
                    prior_tool.enabled = False
                    prior_tool.updated_at_epoch = now
                await session.delete(prior_binding)
                invalidated_binding_count += 1
            session.add(NinjaOneOpenAPICatalogRow(
                tenant_id=principal.tenant_id, catalog_version=version,
                catalog_sha256=digest, openapi_version=str(spec.get("openapi") or ""),
                spec_version=str(info.get("version") or "")[:128],
                title=str(info.get("title") or "NinjaOne API")[:256],
                imported_by=principal.principal_id, imported_at_epoch=now,
                spec_json=copy.deepcopy(spec),
            ))
            for operation in operations:
                fields = operation.pop("fields")
                session.add(NinjaOneOpenAPIOperationRow(
                    tenant_id=principal.tenant_id, catalog_version=version, **operation,
                ))
                for field in fields:
                    field_key = "|".join((
                        operation["operation_key"], field["field_path"], field["field_name"],
                    ))
                    field_id = hashlib.sha256(field_key.encode("utf-8")).hexdigest()[:36]
                    session.add(NinjaOneOpenAPIFieldRow(
                        tenant_id=principal.tenant_id, catalog_version=version,
                        field_id=field_id, operation_key=operation["operation_key"],
                        runtime_operation_id=operation["runtime_operation_id"], **field,
                    ))
            component_schemas = (spec.get("components") or {}).get("schemas") or {}
            for schema_name, raw_schema in component_schemas.items():
                expanded_schema = normalize_nullable(expand_local_refs(raw_schema, spec))
                for field in _schema_field_entries(expanded_schema, f"components.schemas.{schema_name}"):
                    field_key = "|".join(("component:" + str(schema_name), field["field_path"], field["field_name"]))
                    field_id = hashlib.sha256(field_key.encode("utf-8")).hexdigest()[:36]
                    session.add(NinjaOneOpenAPIFieldRow(
                        tenant_id=principal.tenant_id, catalog_version=version,
                        field_id=field_id, operation_key="component:" + str(schema_name)[:1000],
                        runtime_operation_id="", **field,
                    ))
        await SQLAlchemyAuditRepository(self._sessions).append(AuditEventInput(
            tenant_id=principal.tenant_id, event_type="ninjaone.openapi.catalog.imported",
            actor={"principal_id": principal.principal_id, "principal_type": principal.principal_type},
            correlation={}, source={"component": "ninjaone_openapi_catalog"},
            outcome="success", data={
                "catalog_version": version, "catalog_sha256": digest,
                "operation_count": len(operations),
                "invalidated_reviewed_bindings": invalidated_binding_count,
            },
        ))
        return {
            "catalog_version": version, "catalog_sha256": digest,
            "openapi_version": str(spec.get("openapi") or ""),
            "title": str(info.get("title") or "NinjaOne API"),
            "operation_count": len(operations),
            "read_only_candidates": sum(item["execution_class"] == "read_only_candidate" for item in operations),
            "discovery_only": sum(item["execution_class"] != "read_only_candidate" for item in operations),
        }

    async def latest_catalog(self, tenant_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            row = await session.scalar(select(NinjaOneOpenAPICatalogRow).where(
                NinjaOneOpenAPICatalogRow.tenant_id == tenant_id,
            ).order_by(NinjaOneOpenAPICatalogRow.catalog_version.desc()).limit(1))
        if row is None:
            raise OpenAPICatalogNotFound("No OpenAPI catalogue has been imported for this tenant.")
        return {
            "catalog_version": row.catalog_version, "catalog_sha256": row.catalog_sha256,
            "openapi_version": row.openapi_version, "spec_version": row.spec_version,
            "title": row.title, "imported_by": row.imported_by,
            "imported_at_epoch": row.imported_at_epoch,
        }

    async def search_operations(
        self, *, tenant_id: str, query: str = "", method: str | None = None,
        tag: str | None = None, execution_class: str | None = None,
        limit: int = 25, offset: int = 0,
    ) -> dict[str, Any]:
        limit, offset = _pagination(limit, offset)
        async with self._sessions() as session:
            latest = await session.scalar(select(func.max(NinjaOneOpenAPICatalogRow.catalog_version)).where(
                NinjaOneOpenAPICatalogRow.tenant_id == tenant_id,
            ))
            if latest is None:
                raise OpenAPICatalogNotFound("No OpenAPI catalogue has been imported for this tenant.")
            statement = select(NinjaOneOpenAPIOperationRow).where(
                NinjaOneOpenAPIOperationRow.tenant_id == tenant_id,
                NinjaOneOpenAPIOperationRow.catalog_version == latest,
            )
            count_statement = select(func.count()).select_from(NinjaOneOpenAPIOperationRow).where(
                NinjaOneOpenAPIOperationRow.tenant_id == tenant_id,
                NinjaOneOpenAPIOperationRow.catalog_version == latest,
            )
            if query:
                needle = f"%{_search_text(query)}%"
                statement = statement.where(NinjaOneOpenAPIOperationRow.searchable_text.ilike(needle))
                count_statement = count_statement.where(NinjaOneOpenAPIOperationRow.searchable_text.ilike(needle))
            if method:
                statement = statement.where(NinjaOneOpenAPIOperationRow.method == method.upper())
                count_statement = count_statement.where(NinjaOneOpenAPIOperationRow.method == method.upper())
            if tag:
                tag_needle = f"%{_search_text(tag)}%"
                statement = statement.where(cast(NinjaOneOpenAPIOperationRow.tags_json, String).ilike(tag_needle))
                count_statement = count_statement.where(cast(NinjaOneOpenAPIOperationRow.tags_json, String).ilike(tag_needle))
            if execution_class:
                if execution_class not in {"read_only_candidate", "discovery_only"}:
                    raise OpenAPICatalogError("Execution class filter is invalid.")
                statement = statement.where(NinjaOneOpenAPIOperationRow.execution_class == execution_class)
                count_statement = count_statement.where(NinjaOneOpenAPIOperationRow.execution_class == execution_class)
            total = int(await session.scalar(count_statement) or 0)
            rows = (await session.scalars(statement.order_by(
                NinjaOneOpenAPIOperationRow.path, NinjaOneOpenAPIOperationRow.method,
            ).offset(offset).limit(limit))).all()
        return {
            "catalog_version": latest, "total": total, "limit": limit, "offset": offset,
            "items": [self._operation_summary(row) for row in rows],
        }

    async def search_fields(
        self, *, tenant_id: str, query: str = "", operation_key: str | None = None,
        limit: int = 25, offset: int = 0,
    ) -> dict[str, Any]:
        limit, offset = _pagination(limit, offset)
        async with self._sessions() as session:
            latest = await session.scalar(select(func.max(NinjaOneOpenAPICatalogRow.catalog_version)).where(
                NinjaOneOpenAPICatalogRow.tenant_id == tenant_id,
            ))
            if latest is None:
                raise OpenAPICatalogNotFound("No OpenAPI catalogue has been imported for this tenant.")
            statement = select(NinjaOneOpenAPIFieldRow).where(
                NinjaOneOpenAPIFieldRow.tenant_id == tenant_id,
                NinjaOneOpenAPIFieldRow.catalog_version == latest,
            )
            count_statement = select(func.count()).select_from(NinjaOneOpenAPIFieldRow).where(
                NinjaOneOpenAPIFieldRow.tenant_id == tenant_id,
                NinjaOneOpenAPIFieldRow.catalog_version == latest,
            )
            if query:
                needle = f"%{_search_text(query)}%"
                statement = statement.where(
                    (NinjaOneOpenAPIFieldRow.field_name.ilike(needle))
                    | (NinjaOneOpenAPIFieldRow.field_path.ilike(needle))
                    | (NinjaOneOpenAPIFieldRow.description.ilike(needle))
                    | (NinjaOneOpenAPIFieldRow.field_type.ilike(needle))
                    | (cast(NinjaOneOpenAPIFieldRow.schema_json, String).ilike(needle))
                )
                count_statement = count_statement.where(
                    (NinjaOneOpenAPIFieldRow.field_name.ilike(needle))
                    | (NinjaOneOpenAPIFieldRow.field_path.ilike(needle))
                    | (NinjaOneOpenAPIFieldRow.description.ilike(needle))
                    | (NinjaOneOpenAPIFieldRow.field_type.ilike(needle))
                    | (cast(NinjaOneOpenAPIFieldRow.schema_json, String).ilike(needle))
                )
            if operation_key:
                statement = statement.where(NinjaOneOpenAPIFieldRow.operation_key == operation_key)
                count_statement = count_statement.where(NinjaOneOpenAPIFieldRow.operation_key == operation_key)
            total = int(await session.scalar(count_statement) or 0)
            rows = (await session.scalars(statement.order_by(
                NinjaOneOpenAPIFieldRow.operation_key, NinjaOneOpenAPIFieldRow.field_path,
            ).offset(offset).limit(limit))).all()
        return {
            "catalog_version": latest, "total": total, "limit": limit, "offset": offset,
            "items": [{
                "field_name": row.field_name, "field_path": row.field_path,
                "field_type": row.field_type, "format": row.format,
                "description": row.description, "required": row.required,
                "operation_key": row.operation_key,
                "runtime_operation_id": row.runtime_operation_id,
                "schema": row.schema_json,
            } for row in rows],
        }

    async def inspect_operation(self, *, tenant_id: str, runtime_operation_id: str) -> dict[str, Any]:
        async with self._sessions() as session:
            latest = await session.scalar(select(func.max(NinjaOneOpenAPICatalogRow.catalog_version)).where(
                NinjaOneOpenAPICatalogRow.tenant_id == tenant_id,
            ))
            if latest is None:
                raise OpenAPICatalogNotFound("No OpenAPI catalogue has been imported for this tenant.")
            row = await session.scalar(select(NinjaOneOpenAPIOperationRow).where(
                NinjaOneOpenAPIOperationRow.tenant_id == tenant_id,
                NinjaOneOpenAPIOperationRow.catalog_version == latest,
                NinjaOneOpenAPIOperationRow.runtime_operation_id == runtime_operation_id,
            ))
        if row is None:
            raise OpenAPICatalogNotFound("OpenAPI operation was not found in the current tenant catalogue.")
        return self._operation_summary(row, include_schema=True)

    async def review_operation(
        self, *, principal: PrincipalContext, runtime_operation_id: str,
        permission: str, resource_scope_required: bool = False,
    ) -> dict[str, Any]:
        if permission not in EXECUTABLE_PERMISSION_IDS:
            raise OpenAPICatalogError("Only an approved read permission from the permission catalogue can be used.")
        async with self._sessions() as session:
            latest = await session.scalar(select(func.max(NinjaOneOpenAPICatalogRow.catalog_version)).where(
                NinjaOneOpenAPICatalogRow.tenant_id == principal.tenant_id,
            ))
            catalog = await session.get(NinjaOneOpenAPICatalogRow, {
                "tenant_id": principal.tenant_id, "catalog_version": latest,
            }) if latest is not None else None
            operation = await session.scalar(select(NinjaOneOpenAPIOperationRow).where(
                NinjaOneOpenAPIOperationRow.tenant_id == principal.tenant_id,
                NinjaOneOpenAPIOperationRow.catalog_version == latest,
                NinjaOneOpenAPIOperationRow.runtime_operation_id == runtime_operation_id,
            )) if latest is not None else None
            integration = await session.get(AdminIntegrationRow, {
                "tenant_id": principal.tenant_id, "integration_id": "ninjaone",
            })
            existing_binding = await session.get(NinjaOneOpenAPIBindingRow, {
                "tenant_id": principal.tenant_id, "runtime_operation_id": runtime_operation_id,
            })
            existing_tool = await session.get(AdminToolRow, {
                "tenant_id": principal.tenant_id, "tool_id": runtime_operation_id,
            })
        if catalog is None or operation is None:
            raise OpenAPICatalogNotFound("Operation is not present in the current tenant catalogue.")
        if operation.execution_class != "read_only_candidate":
            raise OpenAPICatalogError("Only non-deprecated, scalar-parameter, bodyless GET candidates can be reviewed.")
        if integration is None or integration.vendor.lower() != "ninjaone":
            raise OpenAPICatalogError("Register the NinjaOne integration before reviewing an executable operation.")
        if existing_binding is not None:
            raise OpenAPICatalogError("An executable binding already exists for this operation. Revoke it before re-review.")
        path_parameters = [item for item in operation.parameters_json if item["in"] == "path"]
        if any(not item["required"] for item in path_parameters):
            raise OpenAPICatalogError("All path parameters must be required before execution review.")
        if path_parameters and not resource_scope_required:
            raise OpenAPICatalogError("Every dynamic operation with a path parameter must enforce an exact resource scope.")
        if resource_scope_required and not path_parameters:
            raise OpenAPICatalogError("Resource-scoped execution requires at least one path parameter.")
        tool_id = operation.runtime_operation_id
        if resource_scope_required:
            first = next((item for item in path_parameters if item["name"].lower() in {
                "id", "deviceid", "device_id", "userid", "user_id", "organizationid",
                "organization_id", "ticketid", "ticket_id",
            }), path_parameters[0])
            resource_ref_field = "path_" + re.sub(r"[^A-Za-z0-9_]", "_", first["name"])
        else:
            resource_ref_field = None
        now = int(time.time())
        control_plane = AdminControlPlane(self._sessions, principal)
        await control_plane.ensure_seed_data()
        tool_data = {
            "version": f"openapi-{catalog.catalog_version}",
            "description": f"Reviewed NinjaOne GET: {operation.summary or operation.upstream_operation_id or operation.path}"[:4000],
            "risk": "read", "permission": permission,
            "input_schema": operation.request_schema_json,
            "output_schema": {"type": "object", "additionalProperties": True},
            "resource_scope_required": resource_scope_required,
            "resource_ref_field": resource_ref_field,
            "idempotency": "safe", "timeout_seconds": 30, "enabled": False,
        }
        if existing_tool is None:
            tool = await control_plane.create_tool({
                "tool_id": tool_id, "integration_id": "ninjaone",
                "operation_id": runtime_operation_id, **tool_data,
            })
        else:
            if (
                existing_tool.enabled or existing_tool.integration_id != "ninjaone"
                or existing_tool.operation_id != runtime_operation_id
            ):
                raise OpenAPICatalogError(
                    "An existing tool conflicts with this reviewed binding; disable or remove it through the admin control plane first."
                )
            tool = await control_plane.update_tool(tool_id, tool_data)
        async with self._sessions() as session, session.begin():
            current_version = await session.scalar(select(func.max(
                NinjaOneOpenAPICatalogRow.catalog_version
            )).where(NinjaOneOpenAPICatalogRow.tenant_id == principal.tenant_id))
            if current_version != catalog.catalog_version:
                raise OpenAPICatalogError("The OpenAPI catalogue changed during review; re-inspect the latest version.")
            prior = await session.get(NinjaOneOpenAPIBindingRow, {
                "tenant_id": principal.tenant_id, "runtime_operation_id": runtime_operation_id,
            }, with_for_update=True)
            if prior is not None:
                raise OpenAPICatalogError("An executable binding already exists for this operation. Revoke it before re-review.")
            session.add(NinjaOneOpenAPIBindingRow(
                tenant_id=principal.tenant_id, runtime_operation_id=runtime_operation_id,
                catalog_version=catalog.catalog_version, catalog_sha256=catalog.catalog_sha256,
                tool_id=tool_id, reviewed_by=principal.principal_id, reviewed_at_epoch=now,
            ))
        await SQLAlchemyAuditRepository(self._sessions).append(AuditEventInput(
            tenant_id=principal.tenant_id, event_type="ninjaone.openapi.operation.reviewed",
            actor={"principal_id": principal.principal_id, "principal_type": principal.principal_type},
            correlation={}, source={"component": "ninjaone_openapi_catalog"},
            outcome="success", resource_ref=runtime_operation_id,
            data={
                "tool_id": tool_id, "catalog_version": catalog.catalog_version,
                "catalog_sha256": catalog.catalog_sha256, "permission": permission,
                "resource_scope_required": resource_scope_required,
            },
        ))
        return {
            "runtime_operation_id": runtime_operation_id, "tool": tool,
            "catalog_version": catalog.catalog_version, "catalog_sha256": catalog.catalog_sha256,
            "enabled": False,
            "next_step": "Assign the permission/resource scope and explicitly enable this read-only tool in the admin control plane.",
        }

    async def revoke_binding(self, *, principal: PrincipalContext, runtime_operation_id: str) -> dict[str, Any]:
        async with self._sessions() as session, session.begin():
            binding = await session.get(NinjaOneOpenAPIBindingRow, {
                "tenant_id": principal.tenant_id, "runtime_operation_id": runtime_operation_id,
            }, with_for_update=True)
            if binding is None:
                raise OpenAPICatalogNotFound("Reviewed binding was not found.")
            tool = await session.get(AdminToolRow, {
                "tenant_id": principal.tenant_id, "tool_id": binding.tool_id,
            }, with_for_update=True)
            if tool is not None:
                tool.enabled = False
                tool.updated_at_epoch = int(time.time())
            await session.delete(binding)
        await SQLAlchemyAuditRepository(self._sessions).append(AuditEventInput(
            tenant_id=principal.tenant_id, event_type="ninjaone.openapi.operation.binding_revoked",
            actor={"principal_id": principal.principal_id, "principal_type": principal.principal_type},
            correlation={}, source={"component": "ninjaone_openapi_catalog"},
            outcome="success", resource_ref=runtime_operation_id,
            data={"tool_disabled": True},
        ))
        return {"runtime_operation_id": runtime_operation_id, "revoked": True, "tool_disabled": True}

    @staticmethod
    def _operation_summary(row: NinjaOneOpenAPIOperationRow, *, include_schema: bool = False) -> dict[str, Any]:
        item = {
            "runtime_operation_id": row.runtime_operation_id,
            "operation_key": row.operation_key, "method": row.method, "path": row.path,
            "upstream_operation_id": row.upstream_operation_id, "summary": row.summary,
            "description": row.description, "tags": row.tags_json,
            "parameters": row.parameters_json, "deprecated": row.deprecated,
            "execution_class": row.execution_class,
            "discovery_reasons": row.discovery_reasons_json,
        }
        if include_schema:
            item["request_schema"] = row.request_schema_json
            item["request_body_schema"] = row.request_body_schema_json
            item["response_schema"] = row.response_schema_json
        return item


def _pagination(limit: int, offset: int) -> tuple[int, int]:
    if not 1 <= limit <= MAX_SEARCH_LIMIT or not 0 <= offset <= MAX_SEARCH_OFFSET:
        raise OpenAPICatalogError("Pagination limit or offset is outside the permitted range.")
    return limit, offset


def _search_text(value: str) -> str:
    normalized = re.sub(r"\s+", " ", value).strip().lower()
    if len(normalized) > 256:
        raise OpenAPICatalogError("Search query cannot exceed 256 characters.")
    return normalized


class NinjaOneDynamicOpenAPIExecutor:
    """Resolve only reviewed, current-catalogue GET operations through fixed NinjaOne transport."""
    def __init__(self, sessions: async_sessionmaker[AsyncSession], transport: Any) -> None:
        self._sessions = sessions
        self._transport = transport

    async def invoke(
        self, *, operation_id: str, payload: dict[str, Any], context: Any,
    ) -> dict[str, Any]:
        if not operation_id.startswith(EXECUTABLE_PREFIX):
            raise LookupError("Dynamic NinjaOne operation is not registered.")
        tenant_id = context.principal.tenant_id
        async with self._sessions() as session:
            latest = await session.scalar(select(func.max(NinjaOneOpenAPICatalogRow.catalog_version)).where(
                NinjaOneOpenAPICatalogRow.tenant_id == tenant_id,
            ))
            binding = await session.get(NinjaOneOpenAPIBindingRow, {
                "tenant_id": tenant_id, "runtime_operation_id": operation_id,
            })
            if latest is None or binding is None or binding.catalog_version != latest:
                raise OpenAPICatalogError("Dynamic operation binding is missing or stale; Platform Owner review is required.")
            catalog = await session.get(NinjaOneOpenAPICatalogRow, {
                "tenant_id": tenant_id, "catalog_version": latest,
            })
            if catalog is None or catalog.catalog_sha256 != binding.catalog_sha256:
                raise OpenAPICatalogError("Dynamic operation catalogue checksum no longer matches its review.")
            operation = await session.scalar(select(NinjaOneOpenAPIOperationRow).where(
                NinjaOneOpenAPIOperationRow.tenant_id == tenant_id,
                NinjaOneOpenAPIOperationRow.catalog_version == latest,
                NinjaOneOpenAPIOperationRow.runtime_operation_id == operation_id,
            )) if latest is not None else None
            tool = await session.get(AdminToolRow, {
                "tenant_id": tenant_id, "tool_id": binding.tool_id,
            })
            integration = await session.get(AdminIntegrationRow, {
                "tenant_id": tenant_id, "integration_id": "ninjaone",
            })
        if (
            operation is None or tool is None or not tool.enabled
            or tool.risk != "read" or tool.integration_id != "ninjaone"
            or tool.operation_id != operation_id or tool.tool_id != binding.tool_id
            or binding.tool_id != operation_id
            or tool.version != f"openapi-{latest}"
            or tool.permission not in EXECUTABLE_PERMISSION_IDS
            or tool.input_schema != operation.request_schema_json
            or operation.execution_class != "read_only_candidate"
            or operation.method != "GET" or operation.deprecated
            or operation.request_body_schema_json is not None
            or not operation.path.startswith("/v2/")
            or "://" in operation.path or "\\" in operation.path
            or operation.request_schema_json.get("additionalProperties") is not False
            or integration is None or not integration.enabled or integration.vendor.lower() != "ninjaone"
        ):
            raise OpenAPICatalogError("Current reviewed tool, operation, or integration contract is not executable.")
        path_parameters = [item for item in operation.parameters_json if item["in"] == "path"]
        expected_resource_field = (
            "path_" + re.sub(r"[^A-Za-z0-9_]", "_", path_parameters[0]["name"])
            if path_parameters else None
        )
        if (
            tool.resource_scope_required != bool(path_parameters)
            or tool.resource_ref_field != expected_resource_field
        ):
            raise OpenAPICatalogError("The tool resource-scope contract no longer matches the reviewed operation.")
        errors = sorted(
            Draft202012Validator(operation.request_schema_json).iter_errors(payload),
            key=lambda error: list(error.path),
        )
        if errors:
            raise OpenAPICatalogError("Dynamic operation input failed its reviewed schema validation.")
        path = operation.path
        query: dict[str, Any] = {}
        query_allowlist: set[str] = set()
        for param in operation.parameters_json:
            prefix = "path_" if param["in"] == "path" else "query_"
            key = prefix + re.sub(r"[^A-Za-z0-9_]", "_", param["name"])
            value = payload.get(key)
            if value is None:
                if key in tool.input_schema.get("required", []):
                    raise OpenAPICatalogError(f"Required operation parameter '{param['name']}' is missing.")
                continue
            if param["in"] == "path":
                if isinstance(value, (dict, list)) or isinstance(value, bool):
                    raise OpenAPICatalogError("Path parameters must be scalar strings or numbers.")
                rendered = str(value)
                if not rendered or len(rendered) > 256 or any(ord(char) < 32 for char in rendered):
                    raise OpenAPICatalogError("Path parameter value is invalid.")
                path = path.replace("{" + param["name"] + "}", quote(rendered, safe=""))
            else:
                if param["name"] in query:
                    raise OpenAPICatalogError("Duplicate query parameter names are unsupported.")
                query[param["name"]] = value
                query_allowlist.add(param["name"])
        if re.search(r"\{[^{}]+\}", path):
            raise OpenAPICatalogError("A required OpenAPI path parameter was not mapped.")
        return await self._transport.request(
            "GET", path, query, context,
            reviewed_query_allowlist=frozenset(query_allowlist),
        )
