"""Optional post interaction counters. Only synthetic demo rows have seed values."""
from alembic import op
import sqlalchemy as sa

from listening_ripples.monitoring.engagement import demo_counts

revision = "ab4dc931b7a0"
down_revision = "de9a318f7c26"
branch_labels = None
depends_on = None

COUNTERS = ("likes", "comments", "shares", "favorites")


def upgrade():
    for name in COUNTERS:
        op.add_column("mention", sa.Column(name, sa.BigInteger()))
    op.add_column("mention", sa.Column("interaction_at", sa.Integer()))
    if op.get_context().as_sql:
        return
    connection = op.get_bind()
    rows = connection.execute(sa.text(
        "SELECT m.id,m.external_id FROM mention m JOIN monitor t ON t.id=m.monitor_id "
        "WHERE t.demo AND m.origin='demo'"
    ))
    changes = [dict(mid=mid, **demo_counts(int(eid))) for mid, eid in rows
               if eid.isdecimal() and len(eid) <= 3]
    if changes:
        connection.execute(sa.text(
            "UPDATE mention SET likes=:likes, comments=:comments, shares=:shares, "
            "favorites=:favorites, interaction_at=collected_at WHERE id=:mid"
        ), changes)


def downgrade():
    op.drop_column("mention", "interaction_at")
    for name in COUNTERS:
        op.drop_column("mention", name)
