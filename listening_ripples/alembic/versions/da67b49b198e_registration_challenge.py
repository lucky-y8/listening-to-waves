"""Email verification for public and invited registrations."""

import sqlalchemy as sa
from alembic import op

revision = "da67b49b198e"
down_revision = "f127bc3e8921"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "registration_challenge",
        sa.Column("bucket", sa.String(64), primary_key=True),
        sa.Column("window_start", sa.Integer(), nullable=False),
        sa.Column("sends", sa.Integer(), nullable=False),
        sa.Column("last_sent", sa.Integer(), nullable=False),
        sa.Column("nonce", sa.String(32)),
        sa.Column("digest", sa.String(64)),
        sa.Column("expires", sa.Integer()),
        sa.Column("remaining", sa.Integer()),
    )
    op.create_index("ix_registration_challenge_last_sent", "registration_challenge", ["last_sent"])


def downgrade():
    op.drop_table("registration_challenge")
