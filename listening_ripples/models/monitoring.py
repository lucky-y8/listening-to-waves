"""Timestamps in the monitoring domain are UTC Unix seconds."""
from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column

from listening_ripples.extensions.db_extension import Base


class Monitor(Base):
    __tablename__ = "monitor"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("ab_user.id"), index=True)
    keyword: Mapped[str] = mapped_column(String(100))
    sources: Mapped[list[str]] = mapped_column(JSON)
    locale: Mapped[str] = mapped_column(String(8))
    interval_minutes: Mapped[int]
    threshold: Mapped[int]
    enabled: Mapped[bool]
    demo: Mapped[bool] = mapped_column(default=False)
    next_run: Mapped[int] = mapped_column(index=True)
    last_run: Mapped[int | None]
    results: Mapped[dict] = mapped_column(JSON, default=dict)
    lease_until: Mapped[int] = mapped_column(default=0)


class Mention(Base):
    __tablename__ = "mention"
    __table_args__ = (
        UniqueConstraint("monitor_id", "source", "external_id"),
        Index("ix_mention_monitor_time", "monitor_id", "collected_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    monitor_id: Mapped[int] = mapped_column(ForeignKey("monitor.id"))
    source: Mapped[str] = mapped_column(String(16))
    external_id: Mapped[str] = mapped_column(String(200))
    origin: Mapped[str] = mapped_column(String(12))
    text: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(160))
    published_at: Mapped[int | None]
    collected_at: Mapped[int]
    language: Mapped[str] = mapped_column(String(12))
    summary: Mapped[str] = mapped_column(Text)
    sentiment: Mapped[str] = mapped_column(String(12))
    topic: Mapped[str] = mapped_column(String(16))
    risk: Mapped[int]
    method: Mapped[str] = mapped_column(String(16))


class Alert(Base):
    __tablename__ = "alert"
    id: Mapped[int] = mapped_column(primary_key=True)
    mention_id: Mapped[int] = mapped_column(ForeignKey("mention.id"), unique=True)
    read_at: Mapped[int | None]


class AccountSettings(Base):
    __tablename__ = "account_settings"
    owner_id: Mapped[int] = mapped_column(ForeignKey("ab_user.id"), primary_key=True, autoincrement=False)
    douyin: Mapped[str | None] = mapped_column(Text)
    zhihu: Mapped[str | None] = mapped_column(Text)
    weibo: Mapped[str | None] = mapped_column(Text)
    # None inherits the server model. Empty string explicitly selects local rules.
    model: Mapped[str | None] = mapped_column(String(128))
    scheduled: Mapped[bool] = mapped_column(default=True)


class PushChannel(Base):
    __tablename__ = "push_channel"
    __table_args__ = (UniqueConstraint("owner_id", "provider"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("ab_user.id"))
    provider: Mapped[str] = mapped_column(String(16))
    credentials: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool]
    alerts_only: Mapped[bool]
    locale: Mapped[str] = mapped_column(String(8))
    interval_minutes: Mapped[int]
    daily_at: Mapped[str | None] = mapped_column(String(5))
    next_run: Mapped[int] = mapped_column(index=True)
    lease_until: Mapped[int] = mapped_column(default=0)
    last_test: Mapped[int | None]
    last_run: Mapped[int | None]
    status: Mapped[str | None] = mapped_column(String(32))


class PendingPush(Base):
    """A reference to a new mention, retained until its channel accepts the digest."""
    __tablename__ = "pending_push"
    channel_id: Mapped[int] = mapped_column(ForeignKey("push_channel.id"), primary_key=True)
    mention_id: Mapped[int] = mapped_column(ForeignKey("mention.id"), primary_key=True, index=True)
    batch: Mapped[int] = mapped_column(default=0)
