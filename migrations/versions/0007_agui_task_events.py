"""Add durable, replayable AG-UI task event streams.

Revision ID: 0007_agui_task_events
Revises: 0006_ninjaone_openapi_catalog
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_agui_task_events"
down_revision = "0006_ninjaone_openapi_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "task_event_heads",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("task_id", sa.String(128), primary_key=True),
        sa.Column("owner_principal_id", sa.String(256), nullable=False),
        sa.Column("last_sequence", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_table(
        "agent_task_events",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("task_id", sa.String(128), primary_key=True),
        sa.Column("sequence", sa.BigInteger(), primary_key=True),
        sa.Column("event_id", sa.String(36), nullable=False),
        sa.Column("run_id", sa.String(36), nullable=True),
        sa.Column("event_type", sa.String(48), nullable=False),
        sa.Column("occurred_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("event_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("tenant_id", "task_id", "sequence", name="uq_agent_task_event_sequence"),
        sa.UniqueConstraint("event_id", name="uq_agent_task_event_id"),
    )
    op.create_index(
        "ix_agent_task_events_tenant_task_sequence",
        "agent_task_events", ["tenant_id", "task_id", "sequence"],
    )
    op.create_index(
        "ix_agent_task_events_tenant_task_time",
        "agent_task_events", ["tenant_id", "task_id", "occurred_at_epoch"],
    )


def downgrade() -> None:
    op.drop_index("ix_agent_task_events_tenant_task_time", table_name="agent_task_events")
    op.drop_index("ix_agent_task_events_tenant_task_sequence", table_name="agent_task_events")
    op.drop_table("agent_task_events")
    op.drop_table("task_event_heads")
