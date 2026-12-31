"""Add encrypted, per-session NinjaOne delegated OAuth credentials.

Revision ID: 0003_ninjaone_oauth
Revises: 0002_admin_control_plane
"""

from alembic import op
import sqlalchemy as sa

revision = "0003_ninjaone_oauth"
down_revision = "0002_admin_control_plane"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ninjaone_oauth_states",
        sa.Column("state_hash", sa.String(64), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("principal_id", sa.String(256), nullable=False),
        sa.Column("session_id", sa.String(256), nullable=False),
        sa.Column("integration_id", sa.String(128), nullable=False),
        sa.Column("redirect_uri", sa.String(1024), nullable=False),
        sa.Column("code_verifier_ciphertext", sa.Text(), nullable=False),
        sa.Column("expires_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("consumed_at_epoch", sa.BigInteger(), nullable=True),
        sa.Column("created_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_index(
        "ix_ninjaone_oauth_states_expires",
        "ninjaone_oauth_states",
        ["expires_at_epoch"],
    )
    op.create_table(
        "ninjaone_oauth_credentials",
        sa.Column("tenant_id", sa.String(128), primary_key=True),
        sa.Column("principal_id", sa.String(256), primary_key=True),
        sa.Column("session_id", sa.String(256), primary_key=True),
        sa.Column("integration_id", sa.String(128), primary_key=True),
        sa.Column("access_token_ciphertext", sa.Text(), nullable=False),
        sa.Column("refresh_token_ciphertext", sa.Text(), nullable=True),
        sa.Column("expires_at_epoch", sa.BigInteger(), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("updated_at_epoch", sa.BigInteger(), nullable=False),
    )
    op.create_index(
        "ix_ninjaone_oauth_credentials_expiry",
        "ninjaone_oauth_credentials",
        ["tenant_id", "expires_at_epoch"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_ninjaone_oauth_credentials_expiry",
        table_name="ninjaone_oauth_credentials",
    )
    op.drop_table("ninjaone_oauth_credentials")
    op.drop_index(
        "ix_ninjaone_oauth_states_expires",
        table_name="ninjaone_oauth_states",
    )
    op.drop_table("ninjaone_oauth_states")
