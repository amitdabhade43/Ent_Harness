"""Add persistence-backed tenant administration resources.

Revision ID: 0002_admin_control_plane
Revises: 0001_enterprise_governance
"""

from alembic import op
import sqlalchemy as sa

revision = "0002_admin_control_plane"
down_revision = "0001_enterprise_governance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_users",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("principal_id", sa.String(256), primary_key=True),
        sa.Column("display_name", sa.String(256), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("created_by", sa.String(256), nullable=False),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("tenant_id", "email", name="uq_admin_user_tenant_email"),
    )
    op.create_index("ix_admin_users_tenant_status", "admin_users", ["tenant_id", "status"])

    op.create_table(
        "admin_roles",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("role_id", sa.String(96), primary_key=True),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.String(256), nullable=False),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_admin_roles_tenant_enabled", "admin_roles", ["tenant_id", "enabled"])

    op.create_table(
        "admin_user_roles",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("principal_id", sa.String(256), primary_key=True),
        sa.Column("role_id", sa.String(96), primary_key=True),
        sa.Column("assigned_by", sa.String(256), nullable=False),
        sa.Column("assigned_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_table(
        "admin_role_permissions",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("role_id", sa.String(96), primary_key=True),
        sa.Column("permission_id", sa.String(160), primary_key=True),
        sa.Column("granted_by", sa.String(256), nullable=False),
        sa.Column("granted_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_table(
        "admin_user_permissions",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("principal_id", sa.String(256), primary_key=True),
        sa.Column("permission_id", sa.String(160), primary_key=True),
        sa.Column("effect", sa.String(12), nullable=False),
        sa.Column("granted_by", sa.String(256), nullable=False),
        sa.Column("granted_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_table(
        "admin_resource_scopes",
        sa.Column("scope_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("subject_type", sa.String(12), nullable=False),
        sa.Column("subject_id", sa.String(256), nullable=False),
        sa.Column("resource_ref", sa.String(512), nullable=False),
        sa.Column("created_by", sa.String(256), nullable=False),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_index(
        "ix_admin_scopes_tenant_subject",
        "admin_resource_scopes",
        ["tenant_id", "subject_type", "subject_id"],
    )

    op.create_table(
        "admin_tools",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("tool_id", sa.String(128), primary_key=True),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("integration_id", sa.String(128), nullable=False),
        sa.Column("operation_id", sa.String(160), nullable=False),
        sa.Column("risk", sa.String(24), nullable=False),
        sa.Column("permission", sa.String(160), nullable=False),
        sa.Column("input_schema", sa.JSON(), nullable=False),
        sa.Column("output_schema", sa.JSON(), nullable=False),
        sa.Column("resource_scope_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("resource_ref_field", sa.String(128)),
        sa.Column("idempotency", sa.String(32), nullable=False, server_default="never_retry"),
        sa.Column("verification_tool_id", sa.String(128)),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.String(256), nullable=False),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_admin_tools_tenant_enabled", "admin_tools", ["tenant_id", "enabled"])

    op.create_table(
        "admin_specialists",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("specialist_id", sa.String(96), primary_key=True),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("responsibility", sa.Text(), nullable=False),
        sa.Column("execution_mode", sa.String(24), nullable=False),
        sa.Column("allowed_tool_ids", sa.JSON(), nullable=False),
        sa.Column("can_delegate", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("max_delegation_depth", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_tool_calls", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("max_model_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_by", sa.String(256), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_index(
        "ix_admin_specialists_tenant_enabled",
        "admin_specialists",
        ["tenant_id", "enabled"],
    )

    op.create_table(
        "admin_integrations",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("integration_id", sa.String(128), primary_key=True),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("vendor", sa.String(96), nullable=False),
        sa.Column("product", sa.String(96), nullable=False),
        sa.Column("base_url", sa.String(1024), nullable=False),
        sa.Column("auth_mode", sa.String(32), nullable=False),
        sa.Column("credential_ref", sa.String(512)),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.String(256), nullable=False),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_index(
        "ix_admin_integrations_tenant_enabled",
        "admin_integrations",
        ["tenant_id", "enabled"],
    )

    op.create_table(
        "admin_policies",
        sa.Column("policy_row_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("policy_id", sa.String(128), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("definition_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("created_by", sa.String(256), nullable=False),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("tenant_id", "policy_id", "version", name="uq_admin_policy_version"),
    )
    op.create_index("ix_admin_policies_tenant_status", "admin_policies", ["tenant_id", "status"])

    op.create_table(
        "admin_model_providers",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("provider_id", sa.String(128), primary_key=True),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("provider_type", sa.String(48), nullable=False),
        sa.Column("base_url", sa.String(1024), nullable=False),
        sa.Column("model_name", sa.String(160), nullable=False),
        sa.Column("credential_ref", sa.String(512)),
        sa.Column("settings_json", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_by", sa.String(256), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_index(
        "ix_admin_models_tenant_enabled",
        "admin_model_providers",
        ["tenant_id", "enabled"],
    )

    op.create_table(
        "admin_settings",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("setting_key", sa.String(160), primary_key=True),
        sa.Column("value_json", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.String(256), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("admin_settings")
    op.drop_index("ix_admin_models_tenant_enabled", table_name="admin_model_providers")
    op.drop_table("admin_model_providers")
    op.drop_index("ix_admin_policies_tenant_status", table_name="admin_policies")
    op.drop_table("admin_policies")
    op.drop_index("ix_admin_integrations_tenant_enabled", table_name="admin_integrations")
    op.drop_table("admin_integrations")
    op.drop_index("ix_admin_specialists_tenant_enabled", table_name="admin_specialists")
    op.drop_table("admin_specialists")
    op.drop_index("ix_admin_tools_tenant_enabled", table_name="admin_tools")
    op.drop_table("admin_tools")
    op.drop_index("ix_admin_scopes_tenant_subject", table_name="admin_resource_scopes")
    op.drop_table("admin_resource_scopes")
    op.drop_table("admin_user_permissions")
    op.drop_table("admin_role_permissions")
    op.drop_table("admin_user_roles")
    op.drop_index("ix_admin_roles_tenant_enabled", table_name="admin_roles")
    op.drop_table("admin_roles")
    op.drop_index("ix_admin_users_tenant_status", table_name="admin_users")
    op.drop_table("admin_users")
