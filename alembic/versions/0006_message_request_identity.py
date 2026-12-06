"""Persist client request identity on both sides of a chat turn."""
from alembic import op
import sqlalchemy as sa
revision = "0006_message_request_identity"
down_revision = "0005_message_answer_details"
branch_labels = None
depends_on = None

def upgrade():
    with op.batch_alter_table("conversation_messages") as batch:
        batch.add_column(sa.Column("request_id", sa.String(128), nullable=True))

def downgrade():
    with op.batch_alter_table("conversation_messages") as batch:
        batch.drop_column("request_id")
