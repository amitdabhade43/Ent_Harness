"""Add tenant-scoped NinjaOne OpenAPI discovery and review bindings.

Revision ID: 0006_ninjaone_openapi_catalog
Revises: 0005_specialist_runtime
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_ninjaone_openapi_catalog"
down_revision = "0005_specialist_runtime"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ninjaone_openapi_catalogs",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("catalog_version", sa.Integer(), primary_key=True),
        sa.Column("catalog_sha256", sa.String(64), nullable=False),
        sa.Column("openapi_version", sa.String(32), nullable=False),
        sa.Column("spec_version", sa.String(128), nullable=False),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("imported_by", sa.String(256), nullable=False),
        sa.Column("imported_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("spec_json", sa.JSON(), nullable=False),
    )
    op.create_index(
        "ix_ninjaone_openapi_catalog_tenant_version",
        "ninjaone_openapi_catalogs", ["tenant_id", "catalog_version"],
    )
    op.create_table(
        "ninjaone_openapi_operations",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("catalog_version", sa.Integer(), primary_key=True),
        sa.Column("operation_key", sa.String(1200), primary_key=True),
        sa.Column("runtime_operation_id", sa.String(96), nullable=False),
        sa.Column("method", sa.String(12), nullable=False),
        sa.Column("path", sa.String(1024), nullable=False),
        sa.Column("upstream_operation_id", sa.String(256), nullable=False),
        sa.Column("summary", sa.String(2000), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("tags_json", sa.JSON(), nullable=False),
        sa.Column("parameters_json", sa.JSON(), nullable=False),
        sa.Column("request_schema_json", sa.JSON(), nullable=False),
        sa.Column("request_body_schema_json", sa.JSON(), nullable=True),
        sa.Column("response_schema_json", sa.JSON(), nullable=False),
        sa.Column("deprecated", sa.Boolean(), nullable=False),
        sa.Column("execution_class", sa.String(32), nullable=False),
        sa.Column("discovery_reasons_json", sa.JSON(), nullable=False),
        sa.Column("searchable_text", sa.Text(), nullable=False),
    )
    op.create_index(
        "ix_ninjaone_openapi_ops_tenant_version",
        "ninjaone_openapi_operations", ["tenant_id", "catalog_version"],
    )
    op.create_index(
        "ix_ninjaone_openapi_ops_runtime_id",
        "ninjaone_openapi_operations", ["tenant_id", "runtime_operation_id"],
    )
    op.create_index(
        "ix_ninjaone_openapi_ops_method_class",
        "ninjaone_openapi_operations", ["tenant_id", "catalog_version", "method", "execution_class"],
    )
    op.create_table(
        "ninjaone_openapi_fields",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("catalog_version", sa.Integer(), primary_key=True),
        sa.Column("field_id", sa.String(36), primary_key=True),
        sa.Column("operation_key", sa.String(1200), nullable=False),
        sa.Column("runtime_operation_id", sa.String(96), nullable=False),
        sa.Column("field_name", sa.String(160), nullable=False),
        sa.Column("field_path", sa.String(1024), nullable=False),
        sa.Column("field_type", sa.String(64), nullable=True),
        sa.Column("format", sa.String(64), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("schema_json", sa.JSON(), nullable=False),
    )
    op.create_index(
        "ix_ninjaone_openapi_fields_tenant_version",
        "ninjaone_openapi_fields", ["tenant_id", "catalog_version"],
    )
    op.create_index(
        "ix_ninjaone_openapi_fields_name",
        "ninjaone_openapi_fields", ["tenant_id", "catalog_version", "field_name"],
    )
    op.create_index(
        "ix_ninjaone_openapi_fields_operation",
        "ninjaone_openapi_fields", ["tenant_id", "catalog_version", "operation_key"],
    )
    op.create_table(
        "ninjaone_openapi_reviewed_bindings",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("runtime_operation_id", sa.String(96), primary_key=True),
        sa.Column("catalog_version", sa.Integer(), nullable=False),
        sa.Column("catalog_sha256", sa.String(64), nullable=False),
        sa.Column("tool_id", sa.String(128), nullable=False),
        sa.Column("reviewed_by", sa.String(256), nullable=False),
        sa.Column("reviewed_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_index(
        "ix_ninjaone_openapi_binding_tool",
        "ninjaone_openapi_reviewed_bindings", ["tenant_id", "tool_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_ninjaone_openapi_binding_tool", table_name="ninjaone_openapi_reviewed_bindings")
    op.drop_table("ninjaone_openapi_reviewed_bindings")
    op.drop_index("ix_ninjaone_openapi_fields_operation", table_name="ninjaone_openapi_fields")
    op.drop_index("ix_ninjaone_openapi_fields_name", table_name="ninjaone_openapi_fields")
    op.drop_index("ix_ninjaone_openapi_fields_tenant_version", table_name="ninjaone_openapi_fields")
    op.drop_table("ninjaone_openapi_fields")
    op.drop_index("ix_ninjaone_openapi_ops_method_class", table_name="ninjaone_openapi_operations")
    op.drop_index("ix_ninjaone_openapi_ops_runtime_id", table_name="ninjaone_openapi_operations")
    op.drop_index("ix_ninjaone_openapi_ops_tenant_version", table_name="ninjaone_openapi_operations")
    op.drop_table("ninjaone_openapi_operations")
    op.drop_index("ix_ninjaone_openapi_catalog_tenant_version", table_name="ninjaone_openapi_catalogs")
    op.drop_table("ninjaone_openapi_catalogs")
