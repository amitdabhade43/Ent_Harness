"""Add bounded specialist run and lifecycle event persistence.

Revision ID: 0005_specialist_runtime
Revises: 0004_specialist_workspace
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_specialist_runtime"
down_revision = "0004_specialist_workspace"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "specialist_runs",
        sa.Column("run_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("task_id", sa.String(128), nullable=False),
        sa.Column("owner_principal_id", sa.String(256), nullable=False),
        sa.Column("parent_run_id", sa.String(36), nullable=True),
        sa.Column("specialist_id", sa.String(96), nullable=False),
        sa.Column("grant_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("started_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("finished_at_epoch", sa.BigInteger(), nullable=True),
        sa.Column("result_json", sa.JSON(), nullable=True),
        sa.Column("failure_code", sa.String(128), nullable=True),
    )
    op.create_index("ix_specialist_runs_tenant_task", "specialist_runs", ["tenant_id", "task_id"])
    op.create_index("ix_specialist_runs_parent", "specialist_runs", ["tenant_id", "parent_run_id"])
    op.create_table(
        "specialist_lifecycle_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("task_id", sa.String(128), nullable=False),
        sa.Column("run_id", sa.String(36), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("occurred_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("data_json", sa.JSON(), nullable=False),
    )
    op.create_index(
        "ix_specialist_events_tenant_task_time",
        "specialist_lifecycle_events", ["tenant_id", "task_id", "occurred_at_epoch"],
    )
    op.create_index("ix_specialist_events_run", "specialist_lifecycle_events", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_specialist_events_run", table_name="specialist_lifecycle_events")
    op.drop_index("ix_specialist_events_tenant_task_time", table_name="specialist_lifecycle_events")
    op.drop_table("specialist_lifecycle_events")
    op.drop_index("ix_specialist_runs_parent", table_name="specialist_runs")
    op.drop_index("ix_specialist_runs_tenant_task", table_name="specialist_runs")
    op.drop_table("specialist_runs")
