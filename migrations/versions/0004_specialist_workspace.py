"""Add tenant-scoped specialist skills and persistent task workspace.

Revision ID: 0004_specialist_workspace
Revises: 0003_ninjaone_oauth
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_specialist_workspace"
down_revision = "0003_ninjaone_oauth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "specialist_skills",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("skill_id", sa.String(96), primary_key=True),
        sa.Column("specialist_id", sa.String(96), nullable=False),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_by", sa.String(256), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_index(
        "ix_specialist_skills_tenant_specialist_enabled",
        "specialist_skills", ["tenant_id", "specialist_id", "enabled"],
    )
    op.create_table(
        "specialist_skill_versions",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("skill_id", sa.String(96), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("updated_by", sa.String(256), nullable=False),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_table(
        "task_workspace_artifacts",
        sa.Column("artifact_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("task_id", sa.String(128), nullable=False),
        sa.Column("owner_principal_id", sa.String(256), nullable=False),
        sa.Column("path", sa.String(240), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(256), nullable=False),
        sa.Column("updated_by", sa.String(256), nullable=False),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("tenant_id", "task_id", "path", name="uq_task_workspace_tenant_path"),
    )
    op.create_index(
        "ix_task_workspace_tenant_task",
        "task_workspace_artifacts", ["tenant_id", "task_id"],
    )
    op.create_table(
        "task_context_summaries",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("task_id", sa.String(128), primary_key=True),
        sa.Column("owner_principal_id", sa.String(256), nullable=False),
        sa.Column("summary_json", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("task_context_summaries")
    op.drop_index("ix_task_workspace_tenant_task", table_name="task_workspace_artifacts")
    op.drop_table("task_workspace_artifacts")
    op.drop_table("specialist_skill_versions")
    op.drop_index(
        "ix_specialist_skills_tenant_specialist_enabled",
        table_name="specialist_skills",
    )
    op.drop_table("specialist_skills")
