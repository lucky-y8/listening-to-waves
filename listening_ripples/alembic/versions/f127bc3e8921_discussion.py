"""Per-post discussion, interaction history and project accounting."""

import sqlalchemy as sa
from alembic import op

revision = "f127bc3e8921"
down_revision = "ab4dc931b7a0"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("monitor", sa.Column("auto_brief", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("mention", sa.Column("briefing", sa.JSON()))
    op.add_column("mention", sa.Column("brief_due", sa.Integer()))
    op.create_index("ix_mention_brief_due", "mention", ["brief_due"])
    op.add_column("mention", sa.Column("heat_delta", sa.BigInteger(), nullable=True))
    op.add_column("mention", sa.Column("post_risk", sa.Integer(), nullable=True))
    op.add_column("mention", sa.Column("signal_at", sa.Integer(), nullable=True))
    op.add_column("mention", sa.Column("surge_at", sa.Integer(), nullable=True))
    op.add_column("mention", sa.Column("discussion_risk", sa.Integer(), server_default="0", nullable=False))
    op.add_column("mention", sa.Column("negative_count", sa.Integer(), server_default="0", nullable=False))
    op.add_column("mention", sa.Column("sampled", sa.Integer(), server_default="0", nullable=False))
    op.add_column(
        "project_item", sa.Column("discussion_risk", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column("project_usage", sa.Column("unit_cost", sa.Integer(), nullable=True))
    op.create_table(
        "mention_feedback",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("mention_id", sa.Integer(), nullable=False),
        sa.Column("external_id", sa.String(length=200), nullable=False),
        sa.Column("parent_id", sa.String(length=200), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("author", sa.String(length=160), nullable=True),
        sa.Column("published_at", sa.Integer(), nullable=True),
        sa.Column("collected_at", sa.Integer(), nullable=False),
        sa.Column("likes", sa.BigInteger(), nullable=True),
        sa.Column("sentiment", sa.String(length=12), nullable=False),
        sa.Column("risk", sa.Integer(), nullable=False),
        sa.Column("topic", sa.String(length=16), nullable=False),
        sa.Column("expires", sa.Integer(), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.ForeignKeyConstraint(["mention_id"], ["mention.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mention_id", "external_id"),
    )
    op.create_index(op.f("ix_mention_feedback_expires"), "mention_feedback", ["expires"], unique=False)
    op.create_table(
        "interaction_snapshot",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("mention_id", sa.Integer(), nullable=False),
        sa.Column("stamp", sa.Integer(), nullable=False),
        sa.Column("counts", sa.JSON(), nullable=False),
        sa.Column("delta", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(["mention_id"], ["mention.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_interaction_history", "interaction_snapshot", ["mention_id", "id"], unique=False)
    op.create_table(
        "monitor_connector",
        sa.Column("monitor_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("credentials", sa.Text(), nullable=True),
        sa.Column("evidence", sa.String(length=160), nullable=False),
        sa.Column("expires", sa.Integer(), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("quota", sa.Integer(), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("checked", sa.Integer(), nullable=True),
        sa.Column("last_ok", sa.Integer(), nullable=True),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["monitor_id"], ["monitor.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("monitor_id", "source"),
    )
    op.create_table(
        "project_feedback",
        sa.Column("item_id", sa.String(), nullable=False),
        sa.Column("external_id", sa.String(length=200), nullable=False),
        sa.Column("parent_id", sa.String(length=200), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("published", sa.Integer(), nullable=True),
        sa.Column("likes", sa.BigInteger(), nullable=True),
        sa.Column("sentiment", sa.String(), nullable=False),
        sa.Column("topic", sa.String(), nullable=False),
        sa.Column("risk", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id", "item_id"], ["project_item.project_id", "project_item.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "item_id", "external_id"),
    )
    op.create_index(op.f("ix_project_feedback_project_id"), "project_feedback", ["project_id"], unique=False)
    if op.get_context().dialect.name == "postgresql":
        op.execute("ALTER TABLE project_feedback ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE project_feedback FORCE ROW LEVEL SECURITY")
        scope = "project_id = current_setting('waves.project_id', true)"
        op.execute(f"CREATE POLICY project_scope ON project_feedback USING ({scope}) WITH CHECK ({scope})")
    if not op.get_context().as_sql:
        seed_history(op.get_bind())


def seed_history(conn):
    # Backfill a single real observation only where an exact count was recorded.
    from listening_ripples.monitoring.discussion import seed_history

    seed_history(conn)


def downgrade():
    op.drop_index("ix_mention_brief_due", table_name="mention")
    op.drop_column("mention", "brief_due")
    op.drop_column("mention", "briefing")
    op.drop_column("monitor", "auto_brief")
    op.drop_index(op.f("ix_project_feedback_project_id"), table_name="project_feedback")
    op.drop_table("project_feedback")
    op.drop_table("monitor_connector")
    op.drop_index("ix_interaction_history", table_name="interaction_snapshot")
    op.drop_table("interaction_snapshot")
    op.drop_index(op.f("ix_mention_feedback_expires"), table_name="mention_feedback")
    op.drop_table("mention_feedback")
    op.drop_column("project_usage", "unit_cost")
    op.drop_column("project_item", "discussion_risk")
    op.drop_column("mention", "sampled")
    op.drop_column("mention", "negative_count")
    op.drop_column("mention", "discussion_risk")
    op.drop_column("mention", "surge_at")
    op.drop_column("mention", "signal_at")
    op.drop_column("mention", "post_risk")
    op.drop_column("mention", "heat_delta")
