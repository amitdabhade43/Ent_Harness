"""Create persisted, tenant-owned automation script batches.

Revision ID: 0008_automation_script_batches
Revises: 0007_agui_task_events
"""
from alembic import op
import sqlalchemy as sa

revision = "0008_automation_script_batches"
down_revision = "0007_agui_task_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "automation_script_batches",
        sa.Column("batch_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("owner_principal_id", sa.String(256), nullable=False),
        sa.Column("script_id", sa.BigInteger(), nullable=False),
        sa.Column("script_name", sa.String(200), nullable=False),
        sa.Column("parameters_hash", sa.String(64), nullable=False),
        sa.Column("task_id", sa.String(128), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending_approval"),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_index(
        "ix_automation_batches_tenant_owner",
        "automation_script_batches", ["tenant_id", "owner_principal_id"],
    )
    op.create_table(
        "automation_script_batch_items",
        sa.Column("item_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("batch_id", sa.String(36), nullable=False),
        sa.Column("device_id", sa.BigInteger(), nullable=False),
        sa.Column("run_as", sa.String(256), nullable=False),
        sa.Column("approval_id", sa.String(36), nullable=False),
        sa.Column("action_id", sa.String(36), nullable=False),
        sa.Column("idempotency_key", sa.String(36), nullable=False),
        sa.Column("execution_id", sa.String(36), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending_approval"),
        sa.Column("activity_result", sa.String(64), nullable=True),
        sa.Column("verification_summary", sa.Text(), nullable=True),
        sa.Column("exit_code", sa.Integer(), nullable=True),
        sa.Column("stdout_available", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("tenant_id", "batch_id", "device_id", name="uq_automation_batch_device"),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_automation_batch_idempotency"),
    )
    op.create_index(
        "ix_automation_batch_items_tenant_batch",
        "automation_script_batch_items", ["tenant_id", "batch_id"],
    )
    op.create_index(
        "ix_automation_batch_items_execution",
        "automation_script_batch_items", ["tenant_id", "execution_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_automation_batch_items_execution", table_name="automation_script_batch_items")
    op.drop_index("ix_automation_batch_items_tenant_batch", table_name="automation_script_batch_items")
    op.drop_table("automation_script_batch_items")
    op.drop_index("ix_automation_batches_tenant_owner", table_name="automation_script_batches")
    op.drop_table("automation_script_batches")
