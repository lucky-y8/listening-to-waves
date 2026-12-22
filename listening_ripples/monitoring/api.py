from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from listening_ripples.config import settings
from listening_ripples.models.monitoring import AccountSettings, Alert, Mention, Monitor, PendingPush
from listening_ripples.models.users import User
from listening_ripples.users.dependencies import get_current_active_user, get_db
from . import report, sources
from .schemas import Locale, MonitorInput, MonitorOut, Post
from .service import collect, create_demo, now, owned

router = APIRouter(prefix="/monitors", tags=["monitoring"])
DB = Annotated[AsyncSession, Depends(get_db)]
Owner = Annotated[User, Depends(get_current_active_user)]
Selection = Annotated[tuple, Depends(report.filters)]


@router.get("")
async def dashboard(db: DB, user: Owner):
    monitors = await db.scalars(select(Monitor).where(Monitor.owner_id == user.id)
                                .order_by(Monitor.demo, Monitor.id.desc()))
    unread = await db.execute(
        select(Mention.monitor_id, func.count(Alert.id))
        .join(Alert, Alert.mention_id == Mention.id)
        .join(Monitor, Monitor.id == Mention.monitor_id)
        .where(Monitor.owner_id == user.id, Alert.read_at.is_(None),
               Mention.collected_at >= (now() // report.DAY - 89) * report.DAY)
        .group_by(Mention.monitor_id)
    )
    prefs = await db.get(AccountSettings, user.id)
    status = sources.configured()
    if prefs:
        status["douyin"] |= bool(prefs.douyin)
        status["zhihu"] |= bool(prefs.zhihu)
    return dict(unread=dict(unread.all()), sources=status,
                scheduler=settings.SCHEDULER_ENABLED and (not prefs or prefs.scheduled),
                model=bool(prefs.model if prefs and prefs.model is not None else settings.WAVES_OLLAMA_MODEL),
                monitors=[MonitorOut.model_validate(m) for m in monitors])


@router.post("", response_model=MonitorOut, status_code=201)
async def create(data: MonitorInput, db: DB, user: Owner):
    monitor = Monitor(**data.model_dump(), owner_id=user.id, next_run=now())
    db.add(monitor)
    await db.commit()
    return monitor


@router.post("/demo", response_model=MonitorOut)
async def demo(db: DB, user: Owner, locale: Locale = "zh"):
    return await create_demo(db, user.id, locale)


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
    ids = select(Mention.id).where(Mention.monitor_id == mid)
    await db.execute(delete(PendingPush).where(PendingPush.mention_id.in_(ids)))
    await db.execute(delete(Alert).where(Alert.mention_id.in_(ids)))
    await db.execute(delete(Mention).where(Mention.monitor_id == mid))
    await db.execute(delete(Monitor).where(Monitor.id == mid))
    await db.commit()


@router.post("/{mid}/run", response_model=MonitorOut)
async def run(mid: int, db: DB, user: Owner):
    return await collect(db, user.id, mid)


@router.post("/{mid}/import", response_model=MonitorOut)
async def upload(mid: int, posts: Annotated[list[Post], Body(min_length=1, max_length=30)],
                 db: DB, user: Owner):
    return await collect(db, user.id, mid, imported=posts)


@router.get("/{mid}/overview")
async def overview(mid: int, db: DB, user: Owner, selection: Selection,
                   offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)):
    await owned(db, user.id, mid)
    return await report.overview(db, mid, selection, offset, limit)


@router.post("/{mid}/alerts/{aid}/read", status_code=204)
async def acknowledge(mid: int, aid: int, db: DB, user: Owner):
    await owned(db, user.id, mid)
    alert = await db.scalar(select(Alert).join(Mention).where(
        Mention.monitor_id == mid, Alert.id == aid))
    if not alert:
        raise HTTPException(404, "not_found")
    if alert.read_at is None:
        alert.read_at = now()
        await db.commit()


@router.get("/{mid}/report.csv")
async def download(mid: int, db: DB, user: Owner, selection: Selection, locale: Locale = "zh"):
    monitor = await owned(db, user.id, mid)
    data = await report.export(db, monitor, selection, locale)
    return Response(data, media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="waves-{mid}.csv"',
        "Cache-Control": "no-store",
    })
