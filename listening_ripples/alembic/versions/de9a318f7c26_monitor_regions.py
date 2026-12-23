"""Keep the explicit publishing region separate from place names in the text."""
from alembic import op
import sqlalchemy as sa

from listening_ripples.monitoring.regions import demo_region, mentioned_places

revision = "de9a318f7c26"
down_revision = "c49d1f3aee83"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_context().as_sql:
        op.execute("CREATE TEMPORARY TABLE require_online_regions (n INTEGER CHECK(n=0))")
        op.execute("INSERT INTO require_online_regions SELECT count(*) FROM mention")
        op.execute("DROP TABLE require_online_regions")
    op.add_column("mention", sa.Column("region", sa.String(8)))
    op.add_column("mention", sa.Column("places", sa.String(160), nullable=False, server_default=""))
    if op.get_context().as_sql:
        return
    connection = op.get_bind()
    last = 0
    while True:
        rows = connection.execute(sa.text(
            "SELECT m.id,m.text,m.external_id,m.origin,t.demo FROM mention m JOIN monitor t "
            "ON m.monitor_id=t.id WHERE m.id>:last ORDER BY m.id LIMIT 250"
        ), {"last": last}).all()
        if not rows:
            break
        changes = []
        for mid, text, external_id, origin, demo in rows:
            places = mentioned_places(text)
            region = demo_region(external_id) if demo and origin == "demo" else None
            if places or region:
                changes.append(dict(mid=mid, places=places, region=region))
        if changes:
            connection.execute(sa.text(
                "UPDATE mention SET places=:places, region=:region WHERE id=:mid"
            ), changes)
        last = rows[-1].id


def downgrade():
    op.drop_column("mention", "places")
    op.drop_column("mention", "region")
