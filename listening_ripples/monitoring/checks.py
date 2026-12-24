"""Read-only diagnostics for one personal monitor. No calls to providers or workers."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from listening_ripples.config import settings
from listening_ripples.models.monitoring import (
    AccountSettings, Alert, Connector, Feedback, Mention, MentionVector, Monitor,
    PendingPush, PendingReport, PushChannel,
)
from . import connectors, delivery
from .preferences import source_status
from .service import now


def source_state(grant, available, stamp):
    if not grant:
        return "configured" if available else "unconfigured"
    if grant.expires <= stamp:
        return "expired"
    if grant.status in connectors.STATUS_LOCK:
        return grant.status
    if grant.period == connectors.month() and grant.used >= grant.quota:
        return "budget_limit"
    return "configured"


async def pipeline_check(db: AsyncSession, monitor: Monitor):
    from listening_ripples.business.bridge import annotate

    mid, owner, stamp = monitor.id, monitor.owner_id, now()
    prefs = await db.get(AccountSettings, owner)
    available = source_status(prefs)
    grants = {r.source: r for r in await db.scalars(select(Connector).where(
        Connector.monitor_id == mid, Connector.status != "removed"
    ))}
    sources = {source: source_state(grants.get(source), available[source], stamp)
               for source in monitor.sources}
    if not monitor.enabled:
        schedule = "manual"
    elif not settings.SCHEDULER_ENABLED:
        schedule = "paused"
    elif not prefs or not prefs.scheduled:
        schedule = "accountPaused"
    else:
        schedule = "active"

    # Keep one row per visible post. Comments and the two queues have independent
    # cardinalities and must not multiply the alert or model counts.
    scope = (Mention.monitor_id == mid, Mention.relevant())
    counts = (await db.execute(
        select(
            func.count(Mention.id).label("posts"),
            func.count().filter(Mention.origin == "api").label("api"),
            func.count().filter(Mention.origin == "import").label("imports"),
            func.count().filter(Mention.method == "rules").label("rules"),
            func.count().filter(Mention.method == "fallback").label("fallback"),
            func.count(MentionVector.mention_id).label("vectors"),
            func.count(Alert.id).label("alerts"),
            func.count(Alert.id).filter(Alert.read_at.is_(None)).label("unread"),
        ).select_from(Mention).outerjoin(MentionVector).outerjoin(Alert).where(*scope)
    )).mappings().one()
    comments = await db.scalar(select(func.count(Feedback.id)).join(Mention).where(
        *scope, Feedback.expires > stamp
    ))

    async def queued(table):
        rows = await db.execute(select(table.channel_id, func.count()).join(Mention)
                                .where(*scope).group_by(table.channel_id))
        return dict(rows.all())

    pushes, reports = await queued(PendingPush), await queued(PendingReport)
    channels = []
    for row in await db.scalars(select(PushChannel).where(PushChannel.owner_id == owner)
                                .order_by(PushChannel.provider)):
        state = "briefOn"
        if not row.enabled:
            state = "briefOff"
        elif row.alerts_only and not any(level >= monitor.threshold for level in row.risk_levels):
            state = "riskConflict"
        elif row.provider == "email" and not delivery.smtp_ready():
            state = "smtp_missing"
        elif not settings.SCHEDULER_ENABLED:
            state = "paused"
        channels.append(dict(
            provider=row.provider, state=state, pending=pushes.get(row.id, 0),
            report_pending=reports.get(row.id, 0), instant=row.instant,
            report_at=row.report_at or (row.daily_at if row.ai_daily else None),
            last_status=row.status if row.enabled else None,
        ))

    linked = {"items": []}
    await annotate(db, owner, mid, linked)
    return dict(schedule=schedule, sources=sources, last_run=monitor.last_run,
                running=monitor.lease_until > stamp, results=monitor.results,
                counts=dict(counts, comments=comments), semantic=bool(prefs and prefs.semantic),
                channels=channels, team=linked.get("team", {}).get("state"))
