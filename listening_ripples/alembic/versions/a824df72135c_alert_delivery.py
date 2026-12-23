"""Precision matching, personal models, and independent alert and report schedules."""
from alembic import op
import sqlalchemy as sa

revision = "a824df72135c"
down_revision = "7a342cf021bc"
branch_labels = None
depends_on = None


def upgrade():
    for table, name in (("monitor", "exact_match"), ("push_channel", "instant")):
        op.add_column(table, sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false()))
    for name in ("xiaohongshu", "llm"):
        op.add_column("account_settings", sa.Column(name, sa.Text()))
    for name, default in (("risk_levels", "[1,2,3]"), ("weekdays", "[1,2,3,4,5,6,7]")):
        op.add_column("push_channel", sa.Column(name, sa.JSON(), nullable=False, server_default=default))
    op.add_column("push_channel", sa.Column("report_at", sa.String(5)))
    op.add_column("push_channel", sa.Column("next_report", sa.Integer()))
    op.create_table(
        "pending_report",
        sa.Column("channel_id", sa.Integer(), sa.ForeignKey("push_channel.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("mention_id", sa.Integer(), sa.ForeignKey("mention.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("batch", sa.Integer(), nullable=False),
    )
    op.create_index("ix_pending_report_mention_id", "pending_report", ["mention_id"])
    op.create_table(
        "push_receipt",
        sa.Column("channel_id", sa.Integer(), sa.ForeignKey("push_channel.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("stream", sa.String(8), primary_key=True),
        sa.Column("source", sa.String(16), primary_key=True),
        sa.Column("external_id", sa.String(200), primary_key=True),
        sa.Column("claim", sa.String(32), nullable=False),
    )


def downgrade():
    op.drop_table("push_receipt")
    op.drop_table("pending_report")
    for name in ("next_report", "report_at", "weekdays", "risk_levels", "instant"):
        op.drop_column("push_channel", name)
    for name in ("llm", "xiaohongshu"):
        op.drop_column("account_settings", name)
    op.drop_column("monitor", "exact_match")
