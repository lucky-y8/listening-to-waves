from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from listening_ripples.config import settings
from listening_ripples.models.monitoring import AccountSettings, Alert, Mention, MentionVector, Monitor, PendingPush, PendingReport
from listening_ripples.models.users import User
from listening_ripples.users.dependencies import get_current_active_user, get_db
from . import report
from .checks import pipeline_check
from .preferences import inherits, source_status
from .schemas import CollectionRequest, Locale, MonitorInput, MonitorOut, Post
from .service import collect, now, owned

router = APIRouter(prefix="/monitors", tags=["monitoring"])
DB = Annotated[AsyncSession, Depends(get_db)]
Owner = Annotated[User, Depends(get_current_active_user)]
Selection = Annotated[tuple, Depends(report.filters)]
FeedOrder = Literal["recent", "heat", "growth", "negative", "risk"]


@router.get("")
async def dashboard(db: DB, user: Owner):
    monitors = await db.scalars(select(Monitor).where(Monitor.owner_id == user.id, ~Monitor.demo)
                                .order_by(Monitor.id.desc()))
    unread = await db.execute(
        select(Mention.monitor_id, func.count(Alert.id))
        .join(Alert, Alert.mention_id == Mention.id)
        .join(Monitor, Monitor.id == Mention.monitor_id)
        .where(Monitor.owner_id == user.id, ~Monitor.demo, Mention.relevant(), Alert.read_at.is_(None),
               func.coalesce(Mention.signal_at, Mention.collected_at) >= (now() // report.DAY - 89) * report.DAY)
        .group_by(Mention.monitor_id)
    )
    prefs = await db.get(AccountSettings, user.id)
    status = source_status(prefs)
    return dict(unread=dict(unread.all()), sources=status,
                semantic=bool(prefs and prefs.semantic),
                scheduler=bool(settings.SCHEDULER_ENABLED and prefs and prefs.scheduled),
                scheduler_available=settings.SCHEDULER_ENABLED,
                model=bool(prefs.model if prefs and prefs.model is not None
                           else inherits(prefs) and settings.WAVES_OLLAMA_MODEL),
                monitors=[MonitorOut.model_validate(m) for m in monitors])


@router.post("", response_model=MonitorOut, status_code=201)
async def create(data: MonitorInput, db: DB, user: Owner):
    monitor = Monitor(**data.model_dump(), owner_id=user.id, next_run=now())
    db.add(monitor)
    await db.commit()
    return monitor


async def lock_idle(db, owner_id, mid):
    # A conditional write serializes edits and deletion with job claims on SQLite and PostgreSQL.
    monitor = await db.scalar(update(Monitor).where(
        Monitor.id == mid, Monitor.owner_id == owner_id, Monitor.lease_until <= now()
    ).values(lease_until=0).returning(Monitor))
    if not monitor:
        await owned(db, owner_id, mid)
        raise HTTPException(409, "busy")
    return monitor


@router.put("/{mid}", response_model=MonitorOut)
async def edit(mid: int, data: MonitorInput, db: DB, user: Owner):
    monitor = await lock_idle(db, user.id, mid)
    if monitor.demo or data.keyword != monitor.keyword:
        raise HTTPException(409, "immutable")
    if data.enabled and not monitor.enabled:
        monitor.next_run = now()
    elif data.interval_minutes != monitor.interval_minutes:
        monitor.next_run = now() + data.interval_minutes * 60
    for field, value in data.model_dump().items():
        setattr(monitor, field, value)
    await db.commit()
    return monitor


@router.delete("/{mid}", status_code=204)
async def remove(mid: int, db: DB, user: Owner):
    await lock_idle(db, user.id, mid)
    from listening_ripples.business.bridge import detach
    await detach(db,user.id,mid)
    ids = select(Mention.id).where(Mention.monitor_id == mid)
    await db.execute(delete(PendingReport).where(PendingReport.mention_id.in_(ids)))
    await db.execute(delete(PendingPush).where(PendingPush.mention_id.in_(ids)))
    from listening_ripples.models.monitoring import Feedback, Snapshot, Connector
    for table in (Feedback, Snapshot):
        await db.execute(delete(table).where(table.mention_id.in_(ids)))
    await db.execute(delete(Connector).where(Connector.monitor_id == mid))
    await db.execute(delete(MentionVector).where(MentionVector.mention_id.in_(ids)))
    await db.execute(delete(Alert).where(Alert.mention_id.in_(ids)))
    await db.execute(delete(Mention).where(Mention.monitor_id == mid))
    await db.execute(delete(Monitor).where(Monitor.id == mid))
    await db.commit()


@router.get("/{mid}/checks")
async def checks(mid: int, db: DB, user: Owner):
    return await pipeline_check(db, await owned(db, user.id, mid))


@router.post("/{mid}/run", response_model=MonitorOut)
async def run(mid: int, db: DB, user: Owner, data: CollectionRequest | None = None):
    return await collect(db, user.id, mid, selected=data.sources if data else None)


@router.post("/{mid}/import", response_model=MonitorOut)
async def upload(mid: int, posts: Annotated[list[Post], Body(min_length=1, max_length=30)],
                 db: DB, user: Owner):
    if sum(len(p.comment_items) for p in posts) > 500:
        raise HTTPException(422, "batch_limit")
    return await collect(db, user.id, mid, imported=posts)


@router.get("/{mid}/overview")
async def overview(mid: int, db: DB, user: Owner, selection: Selection,
                   offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                   hour: int | None = Query(None, ge=0, le=253402300799, multiple_of=3600),
                   heat_metric: Literal["total", "negative", "alerts"] = "total", sort: FeedOrder = "recent"):
    monitor = await owned(db, user.id, mid)
    result = await report.overview(db, monitor, selection, offset, limit, hour=hour, heat_metric=heat_metric, sort=sort)
    from listening_ripples.business.bridge import annotate
    await annotate(db,user.id,mid,result)
    return result


@router.post("/{mid}/alerts/{aid}/read", status_code=204)
async def acknowledge(mid: int, aid: int, db: DB, user: Owner):
    await owned(db, user.id, mid)
    alert = await db.scalar(select(Alert).join(Mention).where(
        Mention.monitor_id == mid, Mention.relevant(), Alert.id == aid))
    if not alert:
        raise HTTPException(404, "not_found")
    if alert.read_at is None:
        alert.read_at = now()
        await db.commit()


@router.get("/{mid}/report.csv")
async def download(mid: int, db: DB, user: Owner, selection: Selection, locale: Locale = "zh",
                   sort: FeedOrder = "recent"):
    monitor = await owned(db, user.id, mid)
    data = await report.export(db, monitor, selection, locale, sort)
    return Response(data, media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="waves-{mid}.csv"',
        "Cache-Control": "no-store",
    })
