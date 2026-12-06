"""Private, scoped agent connections and verified document chunks."""
from alembic import op
import sqlalchemy as sa

revision = "0008_agent_connections"
down_revision = "0007_household_collaboration"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("agent_connections",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("household_id", sa.Integer(), sa.ForeignKey("households.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("last_used_at", sa.DateTime(timezone=True)))
    op.create_index("ix_agent_connections_household_id", "agent_connections", ["household_id"])
    op.create_index("ix_agent_connections_user_id", "agent_connections", ["user_id"])
    op.create_table("agent_receipts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("connection_id", sa.String(36), sa.ForeignKey("agent_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("connection_id", "request_id", name="uq_agent_receipt_request"))
    op.create_table("agent_activity",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("household_id", sa.Integer(), sa.ForeignKey("households.id", ondelete="CASCADE"), nullable=False),
        sa.Column("connection_id", sa.String(36), sa.ForeignKey("agent_connections.id", ondelete="SET NULL")),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("tool", sa.String(60), nullable=False),
        sa.Column("status", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_agent_activity_household_id", "agent_activity", ["household_id"])
    with op.batch_alter_table("document_chunks") as batch:
        batch.add_column(sa.Column("redaction_version", sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table("document_chunks") as batch:
        batch.drop_column("redaction_version")
    op.drop_table("agent_activity")
    op.drop_table("agent_receipts")
    op.drop_table("agent_connections")
