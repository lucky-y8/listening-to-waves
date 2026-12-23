"""The project is the authorization boundary. Each belongs to exactly one tenant."""

import time
from uuid import uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped as M
from sqlalchemy.orm import mapped_column as col

from listening_ripples.extensions.db_extension import Base


def now():
    return int(time.time())


def uid():
    return uuid4().hex


class Entity:
    id: M[str] = col(String(32), primary_key=True, default=uid)
    created: M[int] = col(default=now)


class Security(Base):
    __tablename__ = "account_security"
    user_id: M[int] = col(ForeignKey("ab_user.id"), primary_key=True, autoincrement=False)
    version: M[int] = col(default=0)
    otp: M[str | None] = col(Text)
    last_step: M[int] = col(default=0)
    failures: M[int] = col(default=0)
    blocked_until: M[int] = col(default=0)


class Tenant(Entity, Base):
    __tablename__ = "tenant"
    owner: M[int] = col(ForeignKey("ab_user.id"))
    name: M[str]
    legacy: M[int | None] = col(unique=True)


class Project(Entity, Base):
    __tablename__ = "project"
    tenant_id: M[str] = col(ForeignKey("tenant.id"), index=True)
    name: M[str]
    timezone: M[str] = col(default="Asia/Shanghai")
    calendar: M[dict] = col(JSON, default=dict)
    contract: M[dict] = col(JSON, default=dict)
    active: M[bool] = col(default=True)
    maintenance: M[int] = col(default=0)
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)


class Scoped(Entity):
    project_id: M[str] = col(ForeignKey("project.id"), index=True)


class Member(Scoped, Base):
    __tablename__ = "project_member"
    user_id: M[int] = col(ForeignKey("ab_user.id"), index=True)
    role: M[str]
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)


class Invitation(Scoped, Base):
    __tablename__ = "project_invitation"
    digest: M[str] = col(unique=True)
    email: M[str]
    role: M[str]
    expires: M[int]
    by: M[int]


class Audit(Scoped, Base):
    __tablename__ = "project_audit"
    actor: M[int | None]
    verb: M[str]
    ref: M[str] = col(index=True)
    detail: M[dict] = col(JSON, default=dict)


class Permit(Scoped, Base):
    __tablename__ = "source_permit"
    source: M[str]
    policy: M[dict] = col(JSON)
    author: M[int]
    approver: M[int | None]
    expires: M[int]
    credentials: M[str | None] = col(Text)
    __table_args__ = (UniqueConstraint("project_id", "source"),)


class Watch(Scoped, Base):
    __tablename__ = "project_watch"
    version: M[int] = col(default=1)
    spec: M[dict] = col(JSON)
    enabled: M[bool]
    due: M[int] = col(index=True)
    health: M[dict] = col(JSON, default=dict)
    __table_args__ = (UniqueConstraint("project_id", "id"),)


class MonitorLink(Scoped, Base):
    """Optional bridge, never transfers ownership or schedules a second fetch."""

    __tablename__ = "monitor_link"
    monitor_id: M[int] = col(ForeignKey("monitor.id", ondelete="CASCADE"), unique=True)
    watch_id: M[str]
    owner_id: M[int] = col(ForeignKey("ab_user.id"))
    state: M[str]
    __table_args__ = (
        ForeignKeyConstraint(["project_id", "watch_id"], ["project_watch.project_id", "project_watch.id"]),
    )


class Item(Scoped, Base):
    __tablename__ = "project_item"
    source: M[str]
    external_id: M[str]
    origin: M[str]
    body: M[str] = col(Text)
    url: M[str | None]
    published: M[int | None]
    revision: M[int] = col(default=1)
    expires: M[int] = col(index=True)
    event: M[str] = col(index=True, default=uid)
    risk: M[int]
    sentiment: M[str]
    topic: M[str]
    language: M[str]
    analysis: M[dict] = col(JSON)
    manual: M[bool] = col(default=False)
    historical: M[bool] = col(default=False)
    vector: M[bytes | None]
    discussion_risk: M[int] = col(default=0, server_default="0")
    __table_args__ = (
        UniqueConstraint("project_id", "source", "external_id"),
        UniqueConstraint("project_id", "id"),
        Index("ix_item_time", "project_id", "created"),
    )


class ProjectFeedback(Scoped, Base):
    __tablename__ = "project_feedback"
    item_id: M[str]
    external_id: M[str] = col(String(200))
    parent_id: M[str | None] = col(String(200))
    body: M[str] = col(Text)
    published: M[int | None]
    likes: M[int | None] = col(BigInteger)
    sentiment: M[str]
    topic: M[str]
    risk: M[int]
    __table_args__ = (
        UniqueConstraint("project_id", "item_id", "external_id"),
        ForeignKeyConstraint(["project_id", "item_id"], ["project_item.project_id", "project_item.id"], ondelete="CASCADE"),
    )


class Hit(Scoped, Base):
    __tablename__ = "project_hit"
    watch_id: M[str]
    item_id: M[str]
    version: M[int]
    reason: M[dict] = col(JSON)
    __table_args__ = (
        UniqueConstraint("project_id", "watch_id", "item_id"),
        ForeignKeyConstraint(["project_id", "watch_id"], ["project_watch.project_id", "project_watch.id"]),
        ForeignKeyConstraint(["project_id", "item_id"], ["project_item.project_id", "project_item.id"]),
    )


class Incident(Scoped, Base):
    __tablename__ = "incident"
    event: M[str]
    team: M[str]
    kind: M[str] = col(default="risk")
    risk: M[int]
    status: M[str] = col(default="open")
    version: M[int] = col(default=1)
    cycle: M[int] = col(default=1)
    owner: M[int | None]
    nominee: M[int | None]
    started: M[int]
    remind: M[int]
    deadline: M[int]
    follow_due: M[int]
    claimed: M[int | None]
    updated: M[int | None]
    closed: M[int | None]
    outcome: M[str | None]
    active: M[int | None] = col(default=1)
    __table_args__ = (
        UniqueConstraint("project_id", "event", "team", "active"),
        Index("ix_incident_queue", "project_id", "status", "deadline"),
    )


class Action(Scoped, Base):
    __tablename__ = "project_action"
    actor: M[int]
    key: M[str]
    fingerprint: M[str]
    response: M[dict] = col(JSON)
    __table_args__ = (UniqueConstraint("project_id", "actor", "key"),)


class Destination(Scoped, Base):
    __tablename__ = "project_destination"
    name: M[str]
    provider: M[str]
    credentials: M[str | None] = col(Text)
    policy: M[dict] = col(JSON)
    version: M[int] = col(default=1)
    author: M[int]
    approver: M[int | None]
    tested: M[int | None]
    verified: M[int | None]
    enabled: M[bool] = col(default=False)
    due: M[int]


class Job(Scoped, Base):
    __tablename__ = "project_job"
    kind: M[str]
    key: M[str]
    ref: M[str] = col(index=True)
    payload: M[dict] = col(JSON, default=dict)
    state: M[str] = col(default="queued")
    due: M[int] = col(default=now)
    attempt: M[int] = col(default=0)
    lease: M[int] = col(default=0)
    result: M[dict] = col(JSON, default=dict)
    __table_args__ = (
        UniqueConstraint("project_id", "key"),
        Index("ix_project_due", "project_id", "state", "due"),
    )


class Usage(Scoped, Base):
    __tablename__ = "project_usage"
    period: M[str]
    kind: M[str]
    key: M[str]
    amount: M[int]
    unit_cost: M[int | None]  # Cost per 1000 units, in fen. Missing means not priced.
    __table_args__ = (
        UniqueConstraint("project_id", "kind", "key"),
        Index("ix_usage_month", "project_id", "period"),
    )


class Statement(Scoped, Base):
    __tablename__ = "project_statement"
    period: M[str]
    data: M[dict] = col(JSON)
    __table_args__ = (UniqueConstraint("project_id", "period"),)


class Report(Scoped, Base):
    __tablename__ = "project_report"
    # Only explicitly requested exports have an author. System reports stay in the app.
    author: M[int | None]
    approver: M[int | None]
    snapshot: M[dict] = col(JSON)
    expires: M[int]
    downloads: M[int] = col(default=0)
    purpose: M[str]


class Tombstone(Scoped, Base):
    __tablename__ = "project_erasure"
    key: M[str]
    __table_args__ = (UniqueConstraint("project_id", "key"),)


# These carry project data. Directory/membership lookup is needed before a context exists.
PROTECTED = [
    cls.__tablename__
    for cls in (
        Permit,
        ProjectFeedback,
        Audit,
        Watch,
        Item,
        Hit,
        Incident,
        Action,
        Destination,
        Job,
        Usage,
        Statement,
        Report,
        Tombstone,
    )
]
