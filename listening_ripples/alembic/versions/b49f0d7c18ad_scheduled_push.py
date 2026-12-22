"""Per-account push schedules and pending digest entries."""
import sqlalchemy as sa
from alembic import op

revision = "b49f0d7c18ad"
down_revision = "5a87b3e1c09f"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "push_channel",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("ab_user.id"), nullable=False),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("credentials", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("alerts_only", sa.Boolean(), nullable=False),
        sa.Column("locale", sa.String(8), nullable=False),
        sa.Column("interval_minutes", sa.Integer(), nullable=False),
        sa.Column("daily_at", sa.String(5)),
        sa.Column("next_run", sa.Integer(), nullable=False, index=True),
        sa.Column("lease_until", sa.Integer(), nullable=False),
        sa.Column("last_test", sa.Integer()),
        sa.Column("last_run", sa.Integer()),
        sa.Column("status", sa.String(32)),
        sa.UniqueConstraint("owner_id", "provider"),
    )
    op.create_table(
        "pending_push",
        sa.Column("channel_id", sa.Integer(), sa.ForeignKey("push_channel.id"), primary_key=True),
        sa.Column("mention_id", sa.Integer(), sa.ForeignKey("mention.id"), primary_key=True, index=True),
        sa.Column("batch", sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table("pending_push")
    op.drop_table("push_channel")
