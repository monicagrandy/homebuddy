"""Shared lists, todos, and expiring household invitations.

Revision ID: 0007_household_collaboration
Revises: 0006_message_request_identity
"""
from alembic import op
import sqlalchemy as sa

revision = "0007_household_collaboration"
down_revision = "0006_message_request_identity"
branch_labels = None
depends_on = None


def _actor_columns():
    return [sa.Column(name, sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
            for name in ("created_by_user_id", "updated_by_user_id")]


def _metadata_columns():
    return [sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())]


def upgrade():
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table("household_invitations") as batch:
        batch.add_column(sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "todo_lists",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("household_id", sa.Integer(), sa.ForeignKey("households.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        *_actor_columns(), *_metadata_columns(),
        sa.UniqueConstraint("id", "household_id", name="uq_todo_list_household"),
        sa.CheckConstraint("version > 0", name="ck_todo_list_version"),
    )
    op.create_index("ix_todo_lists_household", "todo_lists", ["household_id", "id"])
    op.create_table(
        "todo_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("household_id", sa.Integer(), sa.ForeignKey("households.id", ondelete="CASCADE"), nullable=False),
        sa.Column("list_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("assignee_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("completed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        *_actor_columns(), *_metadata_columns(),
        sa.ForeignKeyConstraint(["list_id", "household_id"], ["todo_lists.id", "todo_lists.household_id"],
                                name="fk_todo_item_list_household", ondelete="CASCADE"),
        sa.CheckConstraint("version > 0", name="ck_todo_item_version"),
    )
    op.create_index("ix_todo_items_list", "todo_items", ["household_id", "list_id", "id"])


def downgrade():
    op.drop_table("todo_items")
    op.drop_table("todo_lists")
    with op.batch_alter_table("household_invitations") as batch:
        batch.drop_column("expires_at")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("email_verified")
