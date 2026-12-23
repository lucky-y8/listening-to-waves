"""Personal embedding credentials and explicit eligibility for legacy server defaults."""
from alembic import op
import sqlalchemy as sa

revision = "c49d1f3aee83"
down_revision = "b791d2e35f46"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("account_settings", sa.Column("embedding", sa.Text()))
    op.add_column("account_settings", sa.Column(
        "inherit_server", sa.Boolean(), nullable=False, server_default=sa.false()
    ))
    # Before this migration a missing settings row also enabled server defaults.
    op.execute("""
        INSERT INTO account_settings (owner_id, scheduled, semantic)
        SELECT u.id, TRUE, FALSE FROM ab_user u
        WHERE NOT EXISTS (SELECT 1 FROM account_settings s WHERE s.owner_id = u.id)
    """)
    op.execute("UPDATE account_settings SET inherit_server = TRUE")


def downgrade():
    op.drop_column("account_settings", "inherit_server")
    op.drop_column("account_settings", "embedding")
