"""Personal collection and analysis settings."""
import sqlalchemy as sa
from alembic import op

revision = "5a87b3e1c09f"
down_revision = "2d80473c28a1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "account_settings",
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("ab_user.id"), primary_key=True, autoincrement=False),
        sa.Column("douyin", sa.Text()),
        sa.Column("zhihu", sa.Text()),
        sa.Column("weibo", sa.Text()),
        sa.Column("model", sa.String(128)),
        sa.Column("scheduled", sa.Boolean(), nullable=False),
    )


def downgrade():
    op.drop_table("account_settings")
