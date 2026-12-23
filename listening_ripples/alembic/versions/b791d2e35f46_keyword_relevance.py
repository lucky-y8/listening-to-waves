"""Classify existing search results without deleting posts, alerts, or read state."""
from alembic import op
import sqlalchemy as sa

from listening_ripples.monitoring.matching import keyword_level

revision = "b791d2e35f46"
down_revision = "a824df72135c"
branch_labels = None
depends_on = None


def upgrade():
    # Offline SQL can initialize empty databases. Existing content requires the
    # same Unicode checks as live collection, so never silently skip the backfill.
    if op.get_context().as_sql:
        op.execute("CREATE TEMPORARY TABLE require_online_keyword_upgrade (n INTEGER CHECK(n=0))")
        op.execute("INSERT INTO require_online_keyword_upgrade SELECT count(*) FROM mention")
        op.execute("DROP TABLE require_online_keyword_upgrade")
    op.add_column("mention", sa.Column("keyword_level", sa.SmallInteger(), nullable=False, server_default="0"))
    if op.get_context().as_sql:
        return

    connection = op.get_bind()
    last = 0
    while True:
        rows = connection.execute(sa.text(
            "SELECT m.id, m.origin, m.text, t.keyword FROM mention m JOIN monitor t ON t.id=m.monitor_id "
            "WHERE m.id > :last ORDER BY m.id LIMIT 250"
        ), {"last": last}).all()
        if not rows:
            break
        changes = [{"mid": mid, "level": keyword_level(keyword, text, origin)}
                   for mid, origin, text, keyword in rows]
        connection.execute(sa.text("UPDATE mention SET keyword_level=:level WHERE id=:mid"), changes)
        last = rows[-1].id


def downgrade():
    op.drop_column("mention", "keyword_level")
