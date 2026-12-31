"""Initial approval, execution, audit, and compliance schema.

Revision ID: 0001_enterprise_governance
Revises:
"""

from alembic import op
import sqlalchemy as sa

revision = "0001_enterprise_governance"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "approval_records",
        sa.Column("approval_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("requester_id", sa.String(128), nullable=False),
        sa.Column("delegated_identity_id", sa.String(128)),
        sa.Column("action_id", sa.String(128), nullable=False),
        sa.Column("tool_id", sa.String(128), nullable=False),
        sa.Column("operation_id", sa.String(128), nullable=False),
        sa.Column("resource_ref", sa.String(512)),
        sa.Column("parameters_hash", sa.String(64), nullable=False),
        sa.Column("policy_version", sa.String(128), nullable=False),
        sa.Column("action_summary", sa.Text(), nullable=False),
        sa.Column("required_approver_roles", sa.JSON(), nullable=False),
        sa.Column("expires_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("approver_id", sa.String(128)),
        sa.Column("decision_at_epoch", sa.BigInteger()),
        sa.Column("decision_reason", sa.Text()),
    )
    op.create_index("ix_approval_tenant_status", "approval_records", ["tenant_id", "status"])

    op.create_table(
        "execution_records",
        sa.Column("execution_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(256), nullable=False),
        sa.Column("action_id", sa.String(128), nullable=False),
        sa.Column("action_hash", sa.String(64), nullable=False),
        sa.Column("tool_id", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="running"),
        sa.Column("result_json", sa.JSON()),
        sa.Column("external_reference", sa.String(512)),
        sa.Column("failure_reason", sa.Text()),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_execution_tenant_idempotency"),
    )
    op.create_index("ix_execution_tenant_status", "execution_records", ["tenant_id", "status"])

    op.create_table(
        "audit_chain_heads",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("sequence_number", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("last_hash", sa.String(64), nullable=False),
    )

    op.create_table(
        "audit_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("sequence_number", sa.BigInteger(), nullable=False),
        sa.Column("occurred_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("event_type", sa.String(128), nullable=False),
        sa.Column("actor", sa.JSON(), nullable=False),
        sa.Column("correlation", sa.JSON(), nullable=False),
        sa.Column("source", sa.JSON(), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False),
        sa.Column("reason_code", sa.String(128)),
        sa.Column("resource_ref", sa.String(512)),
        sa.Column("parameters_hash", sa.String(64)),
        sa.Column("approval_id", sa.String(36)),
        sa.Column("external_reference", sa.String(512)),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("previous_hash", sa.String(64), nullable=False),
        sa.Column("event_hash", sa.String(64), nullable=False),
        sa.Column("signature_key_id", sa.String(128)),
        sa.UniqueConstraint("tenant_id", "sequence_number", name="uq_audit_tenant_sequence"),
    )
    op.create_index("ix_audit_tenant_time", "audit_events", ["tenant_id", "occurred_at_epoch"])
    op.create_index("ix_audit_tenant_type", "audit_events", ["tenant_id", "event_type"])

    op.create_table(
        "compliance_controls",
        sa.Column("framework", sa.String(64), primary_key=True),
        sa.Column("control_id", sa.String(128), primary_key=True),
        sa.Column("title", sa.String(512), nullable=False),
        sa.Column("owner", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("evidence_requirements", sa.JSON(), nullable=False),
    )

    op.create_table(
        "compliance_assessments",
        sa.Column("assessment_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("framework", sa.String(64), nullable=False),
        sa.Column("control_id", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("evidence_event_ids", sa.JSON(), nullable=False),
        sa.Column("assessed_by", sa.String(128), nullable=False),
        sa.Column("assessed_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("notes", sa.Text()),
    )
    op.create_index(
        "ix_compliance_tenant_control",
        "compliance_assessments",
        ["tenant_id", "framework", "control_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_compliance_tenant_control", table_name="compliance_assessments")
    op.drop_table("compliance_assessments")
    op.drop_table("compliance_controls")
    op.drop_index("ix_audit_tenant_type", table_name="audit_events")
    op.drop_index("ix_audit_tenant_time", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_table("audit_chain_heads")
    op.drop_index("ix_execution_tenant_status", table_name="execution_records")
    op.drop_table("execution_records")
    op.drop_index("ix_approval_tenant_status", table_name="approval_records")
    op.drop_table("approval_records")
