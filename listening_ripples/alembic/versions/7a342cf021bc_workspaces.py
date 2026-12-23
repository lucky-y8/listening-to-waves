"""Enterprise workspaces, incidents, usage and durable jobs."""

import sqlalchemy as sa
from alembic import op

revision = "7a342cf021bc"
down_revision = "efc3a061b24a"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "account_security",
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("otp", sa.Text(), nullable=True),
        sa.Column("last_step", sa.Integer(), nullable=False),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("blocked_until", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["ab_user.id"],
        ),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "tenant",
        sa.Column("owner", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("legacy", sa.Integer(), nullable=True),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner"],
            ["ab_user.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("legacy"),
    )
    op.create_table(
        "project",
        sa.Column("tenant_id", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("timezone", sa.String(), nullable=False),
        sa.Column("calendar", sa.JSON(), nullable=False),
        sa.Column("contract", sa.JSON(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("maintenance", sa.Integer(), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenant.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "name"),
    )
    op.create_index(op.f("ix_project_tenant_id"), "project", ["tenant_id"], unique=False)
    op.create_table(
        "incident",
        sa.Column("event", sa.String(), nullable=False),
        sa.Column("team", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("risk", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("cycle", sa.Integer(), nullable=False),
        sa.Column("owner", sa.Integer(), nullable=True),
        sa.Column("nominee", sa.Integer(), nullable=True),
        sa.Column("started", sa.Integer(), nullable=False),
        sa.Column("remind", sa.Integer(), nullable=False),
        sa.Column("deadline", sa.Integer(), nullable=False),
        sa.Column("follow_due", sa.Integer(), nullable=False),
        sa.Column("claimed", sa.Integer(), nullable=True),
        sa.Column("updated", sa.Integer(), nullable=True),
        sa.Column("closed", sa.Integer(), nullable=True),
        sa.Column("outcome", sa.String(), nullable=True),
        sa.Column("active", sa.Integer(), nullable=True),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "event", "team", "active"),
    )
    op.create_index(op.f("ix_incident_project_id"), "incident", ["project_id"], unique=False)
    op.create_index("ix_incident_queue", "incident", ["project_id", "status", "deadline"], unique=False)
    op.create_table(
        "project_action",
        sa.Column("actor", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("response", sa.JSON(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "actor", "key"),
    )
    op.create_index(op.f("ix_project_action_project_id"), "project_action", ["project_id"], unique=False)
    op.create_table(
        "project_audit",
        sa.Column("actor", sa.Integer(), nullable=True),
        sa.Column("verb", sa.String(), nullable=False),
        sa.Column("ref", sa.String(), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_project_audit_project_id"), "project_audit", ["project_id"], unique=False)
    op.create_index(op.f("ix_project_audit_ref"), "project_audit", ["ref"], unique=False)
    op.create_table(
        "project_destination",
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("credentials", sa.Text(), nullable=True),
        sa.Column("policy", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("author", sa.Integer(), nullable=False),
        sa.Column("approver", sa.Integer(), nullable=True),
        sa.Column("tested", sa.Integer(), nullable=True),
        sa.Column("verified", sa.Integer(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("due", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_project_destination_project_id"), "project_destination", ["project_id"], unique=False
    )
    op.create_table(
        "project_erasure",
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "key"),
    )
    op.create_index(op.f("ix_project_erasure_project_id"), "project_erasure", ["project_id"], unique=False)
    op.create_table(
        "project_invitation",
        sa.Column("digest", sa.String(), nullable=False),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("expires", sa.Integer(), nullable=False),
        sa.Column("by", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("digest"),
    )
    op.create_index(
        op.f("ix_project_invitation_project_id"), "project_invitation", ["project_id"], unique=False
    )
    op.create_table(
        "project_item",
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("external_id", sa.String(), nullable=False),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("url", sa.String(), nullable=True),
        sa.Column("published", sa.Integer(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("expires", sa.Integer(), nullable=False),
        sa.Column("event", sa.String(), nullable=False),
        sa.Column("risk", sa.Integer(), nullable=False),
        sa.Column("sentiment", sa.String(), nullable=False),
        sa.Column("topic", sa.String(), nullable=False),
        sa.Column("language", sa.String(), nullable=False),
        sa.Column("analysis", sa.JSON(), nullable=False),
        sa.Column("manual", sa.Boolean(), nullable=False),
        sa.Column("historical", sa.Boolean(), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=True),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id"),
        sa.UniqueConstraint("project_id", "source", "external_id"),
    )
    op.create_index("ix_item_time", "project_item", ["project_id", "created"], unique=False)
    op.create_index(op.f("ix_project_item_event"), "project_item", ["event"], unique=False)
    op.create_index(op.f("ix_project_item_expires"), "project_item", ["expires"], unique=False)
    op.create_index(op.f("ix_project_item_project_id"), "project_item", ["project_id"], unique=False)
    op.create_table(
        "project_job",
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("ref", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("due", sa.Integer(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("lease", sa.Integer(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "key"),
    )
    op.create_index("ix_project_due", "project_job", ["project_id", "state", "due"], unique=False)
    op.create_index(op.f("ix_project_job_project_id"), "project_job", ["project_id"], unique=False)
    op.create_index(op.f("ix_project_job_ref"), "project_job", ["ref"], unique=False)
    op.create_table(
        "project_member",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["ab_user.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "user_id"),
    )
    op.create_index(op.f("ix_project_member_project_id"), "project_member", ["project_id"], unique=False)
    op.create_index(op.f("ix_project_member_user_id"), "project_member", ["user_id"], unique=False)
    op.create_table(
        "project_report",
        sa.Column("author", sa.Integer(), nullable=True),
        sa.Column("approver", sa.Integer(), nullable=True),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("expires", sa.Integer(), nullable=False),
        sa.Column("downloads", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_project_report_project_id"), "project_report", ["project_id"], unique=False)
    op.create_table(
        "project_statement",
        sa.Column("period", sa.String(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "period"),
    )
    op.create_index(
        op.f("ix_project_statement_project_id"), "project_statement", ["project_id"], unique=False
    )
    op.create_table(
        "project_usage",
        sa.Column("period", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "kind", "key"),
    )
    op.create_index(op.f("ix_project_usage_project_id"), "project_usage", ["project_id"], unique=False)
    op.create_index("ix_usage_month", "project_usage", ["project_id", "period"], unique=False)
    op.create_table(
        "project_watch",
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("due", sa.Integer(), nullable=False),
        sa.Column("health", sa.JSON(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "id"),
    )
    op.create_index(op.f("ix_project_watch_due"), "project_watch", ["due"], unique=False)
    op.create_index(op.f("ix_project_watch_project_id"), "project_watch", ["project_id"], unique=False)
    op.create_table(
        "source_permit",
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("policy", sa.JSON(), nullable=False),
        sa.Column("author", sa.Integer(), nullable=False),
        sa.Column("approver", sa.Integer(), nullable=True),
        sa.Column("expires", sa.Integer(), nullable=False),
        sa.Column("credentials", sa.Text(), nullable=True),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "source"),
    )
    op.create_index(op.f("ix_source_permit_project_id"), "source_permit", ["project_id"], unique=False)
    op.create_table(
        "project_hit",
        sa.Column("watch_id", sa.String(), nullable=False),
        sa.Column("item_id", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("reason", sa.JSON(), nullable=False),
        sa.Column("project_id", sa.String(length=32), nullable=False),
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id", "item_id"],
            ["project_item.project_id", "project_item.id"],
        ),
        sa.ForeignKeyConstraint(
            ["project_id", "watch_id"],
            ["project_watch.project_id", "project_watch.id"],
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "watch_id", "item_id"),
    )
    op.create_index(op.f("ix_project_hit_project_id"), "project_hit", ["project_id"], unique=False)
    op.create_table(
        "monitor_link",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.String(32), sa.ForeignKey("project.id"), nullable=False),
        sa.Column(
            "monitor_id",
            sa.Integer(),
            sa.ForeignKey("monitor.id", ondelete="CASCADE"),
            unique=True,
            nullable=False,
        ),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("ab_user.id"), nullable=False),
        sa.Column("watch_id", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["project_id", "watch_id"], ["project_watch.project_id", "project_watch.id"]),
    )
    op.create_index("ix_monitor_link_project_id", "monitor_link", ["project_id"])
    if op.get_bind().dialect.name == "postgresql":
        for table in [
            "source_permit",
            "project_audit",
            "project_watch",
            "project_item",
            "project_hit",
            "incident",
            "project_action",
            "project_destination",
            "project_job",
            "project_usage",
            "project_statement",
            "project_report",
            "project_erasure",
        ]:
            op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
            scope = "project_id = current_setting('waves.project_id', true)"
            op.execute(f'CREATE POLICY project_scope ON "{table}" USING ({scope}) WITH CHECK ({scope})')


def downgrade():
    op.drop_table("monitor_link")
    op.drop_index(op.f("ix_project_hit_project_id"), table_name="project_hit")
    op.drop_table("project_hit")
    op.drop_index(op.f("ix_source_permit_project_id"), table_name="source_permit")
    op.drop_table("source_permit")
    op.drop_index(op.f("ix_project_watch_project_id"), table_name="project_watch")
    op.drop_index(op.f("ix_project_watch_due"), table_name="project_watch")
    op.drop_table("project_watch")
    op.drop_index("ix_usage_month", table_name="project_usage")
    op.drop_index(op.f("ix_project_usage_project_id"), table_name="project_usage")
    op.drop_table("project_usage")
    op.drop_index(op.f("ix_project_statement_project_id"), table_name="project_statement")
    op.drop_table("project_statement")
    op.drop_index(op.f("ix_project_report_project_id"), table_name="project_report")
    op.drop_table("project_report")
    op.drop_index(op.f("ix_project_member_user_id"), table_name="project_member")
    op.drop_index(op.f("ix_project_member_project_id"), table_name="project_member")
    op.drop_table("project_member")
    op.drop_index(op.f("ix_project_job_ref"), table_name="project_job")
    op.drop_index(op.f("ix_project_job_project_id"), table_name="project_job")
    op.drop_index("ix_project_due", table_name="project_job")
    op.drop_table("project_job")
    op.drop_index(op.f("ix_project_item_project_id"), table_name="project_item")
    op.drop_index(op.f("ix_project_item_expires"), table_name="project_item")
    op.drop_index(op.f("ix_project_item_event"), table_name="project_item")
    op.drop_index("ix_item_time", table_name="project_item")
    op.drop_table("project_item")
    op.drop_index(op.f("ix_project_invitation_project_id"), table_name="project_invitation")
    op.drop_table("project_invitation")
    op.drop_index(op.f("ix_project_erasure_project_id"), table_name="project_erasure")
    op.drop_table("project_erasure")
    op.drop_index(op.f("ix_project_destination_project_id"), table_name="project_destination")
    op.drop_table("project_destination")
    op.drop_index(op.f("ix_project_audit_ref"), table_name="project_audit")
    op.drop_index(op.f("ix_project_audit_project_id"), table_name="project_audit")
    op.drop_table("project_audit")
    op.drop_index(op.f("ix_project_action_project_id"), table_name="project_action")
    op.drop_table("project_action")
    op.drop_index("ix_incident_queue", table_name="incident")
    op.drop_index(op.f("ix_incident_project_id"), table_name="incident")
    op.drop_table("incident")
    op.drop_index(op.f("ix_project_tenant_id"), table_name="project")
    op.drop_table("project")
    op.drop_table("tenant")
    op.drop_table("account_security")
