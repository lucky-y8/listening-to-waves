"""Timestamps in the monitoring domain are UTC Unix seconds."""
from sqlalchemy import BigInteger, JSON, ForeignKey, String, Text, UniqueConstraint, Index, false, SmallInteger, select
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
    auto_brief: Mapped[bool] = mapped_column(default=False, server_default=false())
    exact_match: Mapped[bool] = mapped_column(default=False, server_default=false())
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
    keyword_level: Mapped[int] = mapped_column(SmallInteger, server_default="0")

    text: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(160))
    published_at: Mapped[int | None]
    collected_at: Mapped[int]
    likes: Mapped[int | None] = mapped_column(BigInteger)
    comments: Mapped[int | None] = mapped_column(BigInteger)
    shares: Mapped[int | None] = mapped_column(BigInteger)
    favorites: Mapped[int | None] = mapped_column(BigInteger)
    interaction_at: Mapped[int | None]
    brief_due: Mapped[int | None] = mapped_column(index=True)
    briefing: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    heat_delta: Mapped[int | None] = mapped_column(BigInteger)
    post_risk: Mapped[int | None]
    signal_at: Mapped[int | None]
    surge_at: Mapped[int | None]
    discussion_risk: Mapped[int] = mapped_column(default=0, server_default="0")
    negative_count: Mapped[int] = mapped_column(default=0, server_default="0")
    sampled: Mapped[int] = mapped_column(default=0, server_default="0")
    region: Mapped[str | None] = mapped_column(String(8))
    places: Mapped[str] = mapped_column(String(160), default="", server_default="")
    language: Mapped[str] = mapped_column(String(12))
    summary: Mapped[str] = mapped_column(Text)
    sentiment: Mapped[str] = mapped_column(String(12))
    topic: Mapped[str] = mapped_column(String(16))
    risk: Mapped[int]
    method: Mapped[str] = mapped_column(String(16))

    @classmethod
    def relevant(cls):
        relaxed = select(Monitor.id).where(~Monitor.exact_match).correlate(None)
        # In relaxed mode an explicit import may supply context outside the search phrase.
        contextual = (cls.keyword_level == 1) | (cls.origin == "import")
        return (cls.keyword_level == 2) | (contextual & cls.monitor_id.in_(relaxed))


class Feedback(Base):
    __tablename__ = "mention_feedback"
    __table_args__ = (UniqueConstraint("mention_id", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mention_id: Mapped[int] = mapped_column(ForeignKey("mention.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String(200))
    parent_id: Mapped[str | None] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(160))
    published_at: Mapped[int | None]
    collected_at: Mapped[int]
    likes: Mapped[int | None] = mapped_column(BigInteger)
    sentiment: Mapped[str] = mapped_column(String(12))
    risk: Mapped[int]
    topic: Mapped[str] = mapped_column(String(16))
    expires: Mapped[int] = mapped_column(index=True)
    origin: Mapped[str] = mapped_column(String(16))


class Snapshot(Base):
    __tablename__ = "interaction_snapshot"
    __table_args__ = (Index("ix_interaction_history", "mention_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mention_id: Mapped[int] = mapped_column(ForeignKey("mention.id", ondelete="CASCADE"))
    stamp: Mapped[int]
    counts: Mapped[dict] = mapped_column(JSON)
    delta: Mapped[int | None] = mapped_column(BigInteger)


class Connector(Base):
    __tablename__ = "monitor_connector"
    monitor_id: Mapped[int] = mapped_column(ForeignKey("monitor.id", ondelete="CASCADE"), primary_key=True)
    source: Mapped[str] = mapped_column(String(16), primary_key=True)
    mode: Mapped[str] = mapped_column(String(16))
    credentials: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[str] = mapped_column(String(160))
    expires: Mapped[int]
    days: Mapped[int]
    quota: Mapped[int]
    period: Mapped[str] = mapped_column(String(7))
    used: Mapped[int]
    status: Mapped[str] = mapped_column(String(32))
    checked: Mapped[int | None]
    last_ok: Mapped[int | None]
    failures: Mapped[int] = mapped_column(default=0)


class MentionVector(Base):
    __tablename__ = "mention_vector"
    mention_id: Mapped[int] = mapped_column(ForeignKey("mention.id"), primary_key=True, autoincrement=False)
    event_id: Mapped[str] = mapped_column(String(32), index=True)
    model: Mapped[str] = mapped_column(String(128))
    vector: Mapped[bytes]
    duplicate: Mapped[bool]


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
    xiaohongshu: Mapped[str | None] = mapped_column(Text)
    llm: Mapped[str | None] = mapped_column(Text)
    embedding: Mapped[str | None] = mapped_column(Text)
    # Only accounts that predate the personal-only policy may use shared defaults.
    inherit_server: Mapped[bool] = mapped_column(default=False, server_default=false())
    # None inherits the server model, "" selects rules and @deepseek opts into cloud analysis.
    model: Mapped[str | None] = mapped_column(String(128))
    semantic: Mapped[bool] = mapped_column(default=False, server_default=false())
    scheduled: Mapped[bool] = mapped_column(default=False)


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
    instant: Mapped[bool] = mapped_column(default=False, server_default=false())
    risk_levels: Mapped[list[int]] = mapped_column(JSON, server_default="[1,2,3]")
    weekdays: Mapped[list[int]] = mapped_column(JSON, server_default="[1,2,3,4,5,6,7]")
    report_at: Mapped[str | None] = mapped_column(String(5))
    next_report: Mapped[int | None]
    ai_daily: Mapped[bool] = mapped_column(default=False, server_default=false())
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


class PendingReport(Base):
    """Daily summary references survive immediate alert delivery."""
    __tablename__ = "pending_report"
    channel_id: Mapped[int] = mapped_column(ForeignKey("push_channel.id", ondelete="CASCADE"), primary_key=True)
    mention_id: Mapped[int] = mapped_column(ForeignKey("mention.id", ondelete="CASCADE"), primary_key=True, index=True)
    batch: Mapped[int] = mapped_column(default=0)


class PushReceipt(Base):
    """A content identity, scoped to a delivery stream. No post text or credentials."""
    __tablename__ = "push_receipt"
    channel_id: Mapped[int] = mapped_column(ForeignKey("push_channel.id", ondelete="CASCADE"), primary_key=True)
    stream: Mapped[str] = mapped_column(String(8), primary_key=True)
    source: Mapped[str] = mapped_column(String(16), primary_key=True)
    external_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    claim: Mapped[str] = mapped_column(String(32))
