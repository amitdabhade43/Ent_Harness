from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from harness.integrations.base import ConnectorExecutionContext
from harness.integrations.ninjaone.adapter import NinjaOneConnector
from harness.integrations.ninjaone.openapi_catalog import (
    NinjaOneDynamicOpenAPIExecutor,
    NinjaOneOpenAPICatalogService,
    OpenAPICatalogError,
    OpenAPICatalogNotFound,
    parse_openapi_document,
)
from harness.integrations.ninjaone.transport import NinjaOneHTTPError, _validated_reviewed_query
from harness.persistence.models import (
    AdminIntegrationRow,
    AdminToolRow,
    Base,
    NinjaOneOpenAPIBindingRow,
)
from harness.security.models import PrincipalContext


def principal(tenant_id: str = "tenant-a") -> PrincipalContext:
    return PrincipalContext(
        principal_id="owner-1", tenant_id=tenant_id,
        principal_type="administrator", roles=("platform-owner",),
        identity_provider_roles=("platform-owner",), authenticated=True,
    )


def sample_spec() -> dict:
    return {
        "openapi": "3.0.3",
        "info": {"title": "NinjaOne Public API", "version": "2.0.9"},
        "paths": {
            "/v2/device/{deviceId}": {
                "parameters": [
                    {
                        "name": "deviceId", "in": "path", "required": True,
                        "schema": {"type": "integer", "minimum": 1},
                        "description": "NinjaOne device identifier.",
                    }
                ],
                "get": {
                    "operationId": "getDevice",
                    "summary": "Get device details",
                    "description": "Retrieve details for one device.",
                    "tags": ["Devices"],
                    "parameters": [{
                        "name": "expand", "in": "query", "required": False,
                        "schema": {"type": "string", "maxLength": 120},
                        "description": "Optional fields to expand.",
                    }],
                    "responses": {
                        "200": {
                            "description": "Device result",
                            "content": {"application/json": {
                                "schema": {"$ref": "#/components/schemas/Device"},
                            }},
                        }
                    },
                },
                "delete": {
                    "operationId": "deleteDevice",
                    "summary": "Delete device",
                    "responses": {"204": {"description": "Deleted"}},
                },
            },
            "/v2/device": {
                "post": {
                    "operationId": "createDevice",
                    "summary": "Create device",
                    "requestBody": {
                        "required": True,
                        "content": {"application/json": {
                            "schema": {"$ref": "#/components/schemas/Device"},
                        }},
                    },
                    "responses": {"201": {"description": "Created"}},
                }
            },
            "/v2/device/delete-history": {
                "get": {
                    "operationId": "getDeleteHistory",
                    "summary": "Get device delete history",
                    "responses": {"200": {"description": "History"}},
                }
            },
            "/v2/devices": {
                "get": {
                    "operationId": "listDevices",
                    "summary": "List devices",
                    "tags": ["Devices"],
                    "parameters": [{
                        "name": "pageSize", "in": "query", "required": False,
                        "schema": {"type": "integer", "minimum": 1, "maximum": 1000},
                    }],
                    "responses": {"200": {"description": "List"}},
                }
            },
        },
        "components": {
            "schemas": {
                "Device": {
                    "type": "object",
                    "required": ["id", "name"],
                    "properties": {
                        "id": {"type": "integer", "description": "Device ID."},
                        "name": {"type": "string", "description": "Friendly device name."},
                        "serialNumber": {"type": "string", "description": "Device serial number."},
                        "organization": {
                            "type": "object",
                            "required": ["id"],
                            "properties": {
                                "id": {"type": "integer", "description": "Organization ID."},
                            },
                        },
                    },
                },
                "RecursiveNode": {
                    "type": "object",
                    "properties": {
                        "children": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/RecursiveNode"},
                        },
                    },
                },
            },
        },
    }


@pytest.fixture
async def sessions():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


async def add_ninjaone_integration(sessions, *, tenant_id="tenant-a", enabled=True):
    async with sessions() as session, session.begin():
        session.add(AdminIntegrationRow(
            tenant_id=tenant_id, integration_id="ninjaone",
            display_name="NinjaOne", vendor="NinjaOne", product="RMM",
            base_url="https://eu.ninjarmm.com", auth_mode="application",
            credential_ref="env://NINJAONE_CLIENT_SECRET",
            config_json={"client_id": "ninjaone-client", "scopes": ["monitoring"]},
            enabled=enabled, created_by="owner-1", created_at_epoch=1,
            updated_at_epoch=1,
        ))


def runtime_id_for(spec, method, path):
    operations, _ = parse_openapi_document(spec)
    return next(
        item["runtime_operation_id"] for item in operations
        if item["method"] == method and item["path"] == path
    )


def test_parser_indexes_methods_and_classifies_only_safe_get_candidates():
    operations, digest = parse_openapi_document(sample_spec())
    by_key = {(item["method"], item["path"]): item for item in operations}
    get_device = by_key[("GET", "/v2/device/{deviceId}")]
    assert get_device["execution_class"] == "read_only_candidate"
    assert get_device["request_schema_json"]["required"] == ["path_deviceId"]
    assert get_device["response_schema_json"]["properties"]["name"]["type"] == "string"
    assert by_key[("DELETE", "/v2/device/{deviceId}")]["execution_class"] == "discovery_only"
    assert by_key[("POST", "/v2/device")]["execution_class"] == "discovery_only"
    assert "delete_or_destructive_semantics" in by_key[
        ("GET", "/v2/device/delete-history")
    ]["discovery_reasons_json"]
    assert len(digest) == 64


def test_parser_rejects_external_and_unresolved_references():
    document = sample_spec()
    document["paths"]["/v2/devices"]["get"]["responses"]["200"] = {
        "description": "External",
        "content": {"application/json": {"schema": {"$ref": "https://example.invalid/schema.json"}}},
    }
    with pytest.raises(OpenAPICatalogError, match="External"):
        parse_openapi_document(document)

    document = sample_spec()
    document["paths"]["/v2/devices"]["get"]["responses"]["200"] = {
        "description": "Unresolved",
        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Missing"}}},
    }
    with pytest.raises(OpenAPICatalogError, match="could not be resolved"):
        parse_openapi_document(document)


@pytest.mark.asyncio
async def test_catalog_import_search_fields_pagination_and_tenant_isolation(sessions):
    service = NinjaOneOpenAPICatalogService(sessions)
    imported = await service.import_document(principal=principal(), spec=sample_spec())
    assert imported["catalog_version"] == 1
    assert imported["operation_count"] == 5
    assert imported["read_only_candidates"] >= 2
    assert imported["discovery_only"] >= 3

    page = await service.search_operations(
        tenant_id="tenant-a", query="device", method="GET", tag="Devices", limit=1,
    )
    assert page["total"] >= 1
    assert len(page["items"]) == 1
    assert page["limit"] == 1

    fields = await service.search_fields(tenant_id="tenant-a", query="friendly device name")
    assert fields["total"] >= 1
    assert any(item["field_name"] == "name" for item in fields["items"])

    component_fields = await service.search_fields(
        tenant_id="tenant-a", query="Organization ID", operation_key="component:Device",
    )
    assert component_fields["total"] >= 1
    assert any(item["field_name"] == "id" and item["field_path"].endswith(".organization.id") for item in component_fields["items"])

    body_fields = await service.search_fields(
        tenant_id="tenant-a", query="serial number", operation_key="POST:/v2/device",
    )
    assert body_fields["total"] == 1
    assert body_fields["items"][0]["field_name"] == "serialNumber"

    recursive_fields = await service.search_fields(
        tenant_id="tenant-a", query="children",
        operation_key="component:RecursiveNode",
    )
    assert recursive_fields["total"] >= 1
    assert any(item["field_name"] == "children" for item in recursive_fields["items"])

    with pytest.raises(OpenAPICatalogNotFound):
        await service.search_operations(tenant_id="tenant-b")


class FakeTransport:
    def __init__(self):
        self.calls = []

    async def request(self, method, path, payload, context, *, reviewed_query_allowlist=None):
        self.calls.append({
            "method": method, "path": path, "payload": payload,
            "allowlist": reviewed_query_allowlist,
            "context_tenant": context.principal.tenant_id,
        })
        return {"id": 42, "name": "Lab device"}


@pytest.mark.asyncio
async def test_review_creates_disabled_tool_and_dynamic_get_uses_reviewed_binding(sessions):
    await add_ninjaone_integration(sessions)
    service = NinjaOneOpenAPICatalogService(sessions)
    await service.import_document(principal=principal(), spec=sample_spec())
    runtime_operation_id = runtime_id_for(sample_spec(), "GET", "/v2/device/{deviceId}")

    reviewed = await service.review_operation(
        principal=principal(), runtime_operation_id=runtime_operation_id,
        permission="device:read", resource_scope_required=True,
    )
    assert reviewed["enabled"] is False
    assert reviewed["tool"]["enabled"] is False
    assert reviewed["tool"]["resource_scope_required"] is True
    assert reviewed["tool"]["resource_ref_field"] == "path_deviceId"

    async with sessions() as session, session.begin():
        tool = await session.get(AdminToolRow, {
            "tenant_id": "tenant-a", "tool_id": runtime_operation_id,
        })
        binding = await session.get(NinjaOneOpenAPIBindingRow, {
            "tenant_id": "tenant-a", "runtime_operation_id": runtime_operation_id,
        })
        assert tool is not None and not tool.enabled
        assert binding is not None
        tool.enabled = True

    transport = FakeTransport()
    executor = NinjaOneDynamicOpenAPIExecutor(sessions, transport)
    context = ConnectorExecutionContext(
        principal=principal(), trace_id="trace-1", action_id="action-1",
        integration_id="ninjaone",
    )
    result = await executor.invoke(
        operation_id=runtime_operation_id,
        payload={"path_deviceId": 42, "query_expand": "name,organization"},
        context=context,
    )
    assert result["id"] == 42
    assert transport.calls == [{
        "method": "GET", "path": "/v2/device/42",
        "payload": {"expand": "name,organization"},
        "allowlist": frozenset({"expand"}), "context_tenant": "tenant-a",
    }]


@pytest.mark.asyncio
async def test_new_catalog_import_invalidates_binding_and_allows_explicit_rereview(sessions):
    await add_ninjaone_integration(sessions)
    service = NinjaOneOpenAPICatalogService(sessions)
    spec = sample_spec()
    await service.import_document(principal=principal(), spec=spec)
    operation_id = runtime_id_for(spec, "GET", "/v2/device/{deviceId}")
    await service.review_operation(
        principal=principal(), runtime_operation_id=operation_id,
        permission="device:read", resource_scope_required=True,
    )
    async with sessions() as session, session.begin():
        tool = await session.get(AdminToolRow, {
            "tenant_id": "tenant-a", "tool_id": operation_id,
        })
        assert tool is not None
        tool.enabled = True

    await service.import_document(principal=principal(), spec=spec)
    async with sessions() as session:
        tool = await session.get(AdminToolRow, {
            "tenant_id": "tenant-a", "tool_id": operation_id,
        })
        binding = await session.get(NinjaOneOpenAPIBindingRow, {
            "tenant_id": "tenant-a", "runtime_operation_id": operation_id,
        })
        assert tool is not None and tool.enabled is False
        assert binding is None

    transport = FakeTransport()
    executor = NinjaOneDynamicOpenAPIExecutor(sessions, transport)
    context = ConnectorExecutionContext(
        principal=principal(), trace_id="trace-2", action_id="action-2",
        integration_id="ninjaone",
    )
    with pytest.raises(OpenAPICatalogError, match="missing or stale"):
        await executor.invoke(
            operation_id=operation_id, payload={"path_deviceId": 42}, context=context,
        )
    assert transport.calls == []

    rereviewed = await service.review_operation(
        principal=principal(), runtime_operation_id=operation_id,
        permission="device:read", resource_scope_required=True,
    )
    assert rereviewed["catalog_version"] == 2
    async with sessions() as session, session.begin():
        tool = await session.get(AdminToolRow, {
            "tenant_id": "tenant-a", "tool_id": operation_id,
        })
        tool.enabled = True
    result = await executor.invoke(
        operation_id=operation_id,
        payload={"path_deviceId": 42},
        context=context,
    )
    assert result["id"] == 42


def test_reviewed_query_transport_rejects_unreviewed_names_and_complex_values():
    assert _validated_reviewed_query(
        {"filter": "name eq 'test'", "active": True},
        frozenset({"filter", "active"}),
    ) == {"filter": "name eq 'test'", "active": True}
    with pytest.raises(NinjaOneHTTPError):
        _validated_reviewed_query({"url": "https://example.invalid"}, frozenset({"filter"}))
    with pytest.raises(NinjaOneHTTPError):
        _validated_reviewed_query({"filter": {"nested": "no"}}, frozenset({"filter"}))

@pytest.mark.asyncio
async def test_review_refuses_non_get_and_semantically_destructive_operations(sessions):
    await add_ninjaone_integration(sessions)
    service = NinjaOneOpenAPICatalogService(sessions)
    spec = sample_spec()
    await service.import_document(principal=principal(), spec=spec)
    delete_id = runtime_id_for(spec, "DELETE", "/v2/device/{deviceId}")
    post_id = runtime_id_for(spec, "POST", "/v2/device")
    semantic_delete_id = runtime_id_for(spec, "GET", "/v2/device/delete-history")
    for operation_id in (delete_id, post_id, semantic_delete_id):
        with pytest.raises(OpenAPICatalogError):
            await service.review_operation(
                principal=principal(), runtime_operation_id=operation_id,
                permission="device:read", resource_scope_required=True,
            )


def test_openapi_v2_and_oversized_documents_are_rejected():
    with pytest.raises(OpenAPICatalogError, match=r"OpenAPI 3\.0"):
        parse_openapi_document({"swagger": "2.0", "paths": {}})
    oversized = sample_spec()
    oversized["x-large"] = "x" * (8 * 1024 * 1024)
    with pytest.raises(OpenAPICatalogError, match="8 MiB"):
        parse_openapi_document(oversized)



@pytest.mark.asyncio
async def test_connector_dispatches_only_dynamic_openapi_operation_ids():
    class CapturingExecutor:
        def __init__(self):
            self.calls = []

        async def invoke(self, **kwargs):
            self.calls.append(kwargs)
            return {"ok": True}

    executor = CapturingExecutor()
    connector = NinjaOneConnector(object(), operation_bindings={}, dynamic_executor=executor)
    context = ConnectorExecutionContext(
        principal=principal(), trace_id="trace-connector", action_id="action-connector",
        integration_id="ninjaone",
    )
    operation_id = "ninjaone.openapi." + ("a" * 24)
    assert await connector.invoke(operation_id, {"query_pageSize": 5}, context) == {"ok": True}
    assert executor.calls[0]["operation_id"] == operation_id
    with pytest.raises(LookupError):
        await connector.invoke("ninjaone.unknown.operation", {}, context)
    assert len(executor.calls) == 1
