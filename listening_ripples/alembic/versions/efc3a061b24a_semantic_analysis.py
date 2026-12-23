"""Opt-in semantic grouping and daily reports."""
from alembic import op
import sqlalchemy as sa

revision = "efc3a061b24a"
down_revision = "b49f0d7c18ad"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("account_settings", sa.Column("semantic", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("push_channel", sa.Column("ai_daily", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "mention_vector",
        sa.Column("mention_id", sa.Integer(), sa.ForeignKey("mention.id"), primary_key=True, autoincrement=False),
        sa.Column("event_id", sa.String(32), index=True, nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=False),
        sa.Column("duplicate", sa.Boolean(), nullable=False),
    )


def downgrade():
    op.drop_table("mention_vector")
    op.drop_column("push_channel", "ai_daily")
    op.drop_column("account_settings", "semantic")
