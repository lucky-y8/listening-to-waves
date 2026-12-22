import asyncio
import time

import httpx
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from listening_ripples.models.monitoring import AccountSettings, Alert, Mention, Monitor, PendingPush, PushChannel
from listening_ripples.models.users import User
from . import sources
from .analysis import analyze, rules
from .demo import sample_rows
from .preferences import effective
from .schemas import Post


def now() -> int:
    return int(time.time())


async def owned(db: AsyncSession, owner_id: int, mid: int) -> Monitor:
    monitor = await db.scalar(select(Monitor).where(Monitor.id == mid, Monitor.owner_id == owner_id))
    if not monitor:
        raise HTTPException(404, "not_found")
    return monitor


async def store(db, monitor, prepared):
    mentions = []
    for post, timestamp, result, method, origin in prepared:
        mentions.append(Mention(
            monitor_id=monitor.id, origin=origin, collected_at=timestamp, method=method,
            **post.model_dump(mode="json"), **result.model_dump(),
        ))
    db.add_all(mentions)
    await db.flush()
    db.add_all([Alert(mention_id=item.id) for item in mentions if item.risk >= monitor.threshold])
    if monitor.demo or not mentions:
        return
    # Queue in the same transaction as the new mentions. Lock in a fixed order
    # so a concurrent destination change can discard the old queue atomically.
    channels = await db.execute(select(PushChannel.id, PushChannel.alerts_only).where(
        PushChannel.owner_id == monitor.owner_id, PushChannel.enabled
    ).order_by(PushChannel.id).with_for_update())
    for channel_id, alerts_only in channels:
        db.add_all([PendingPush(channel_id=channel_id, mention_id=item.id)
                    for item in mentions if not alerts_only or item.risk >= monitor.threshold])


async def create_demo(db: AsyncSession, owner_id: int, locale: str):
    existing = await db.scalar(select(Monitor).where(Monitor.owner_id == owner_id, Monitor.demo))
    if existing:
        return existing
    stamp = now()
    monitor = Monitor(owner_id=owner_id, keyword={"zh": "海岬耳机", "en": "Cape Audio",
                      "ja": "岬イヤホン"}[locale], sources=list(sources.configured()), demo=True,
                      enabled=False, locale=locale, interval_minutes=60, threshold=2,
                      next_run=stamp, last_run=stamp)
    db.add(monitor)
    await db.flush()
    await store(db, monitor, [(post, ts, rules(post.text), "rules", "demo")
                              for post, ts in sample_rows(stamp)])
    await db.commit()
    return monitor


async def prepare(db: AsyncSession, monitor: Monitor, imported: list[Post] | None, cfg):
    results = {}
    posts = []
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        if imported is None:
            for source in monitor.sources:
                try:
                    batch = await sources.fetch(client, source, monitor.keyword, cfg)
                    posts.extend(batch)
                    results[source] = {"status": "ok", "received": len(batch), "added": 0}
                except sources.SourceError as exc:
                    results[source] = {"status": str(exc), "received": 0, "added": 0}
        else:
            posts = imported
            results["import"] = {"status": "ok", "received": len(posts), "added": 0}

        # Don't pay for inference on an existing or repeated result.
        existing = await db.execute(select(Mention.source, Mention.external_id).where(
            Mention.monitor_id == monitor.id,
            Mention.external_id.in_([p.external_id for p in posts]),
        ))
        seen = set(existing.tuples().all())
        await db.commit()
        fresh = []
        for post in posts:
            key = (post.source, post.external_id)
            if key not in seen:
                seen.add(key)
                fresh.append(post)
                results["import" if imported is not None else post.source]["added"] += 1

        # Leave time for persistence even if the local model is slow or cold.
        deadline = time.monotonic() + 195
        limit = asyncio.Semaphore(3)

        async def process(post):
            async with limit:
                try:
                    result, method = await asyncio.wait_for(
                        analyze(client, post.text, monitor.locale, cfg),
                        timeout=max(0, deadline - time.monotonic()),
                    )
                except asyncio.TimeoutError:
                    result, method = rules(post.text), "fallback"
                return post, now(), result, method, "import" if imported is not None else "api"

        prepared = await asyncio.gather(*(process(post) for post in fresh))
        return results, prepared


async def collect(db: AsyncSession, owner_id: int, mid: int, *,
                  imported: list[Post] | None = None, scheduled=False) -> Monitor:
    stamp = now()
    lease = stamp + 360
    claim = update(Monitor).where(
        Monitor.id == mid, Monitor.owner_id == owner_id, ~Monitor.demo,
        Monitor.lease_until <= stamp,
        Monitor.owner_id.in_(select(User.id).where(User.is_active.is_(True))),
    )
    if scheduled:
        claim = claim.where(Monitor.enabled, Monitor.next_run <= stamp,
                            Monitor.owner_id.not_in(select(AccountSettings.owner_id).where(
                                ~AccountSettings.scheduled)))
    monitor = await db.scalar(claim.values(lease_until=lease).returning(Monitor)
                              .execution_options(populate_existing=True))
    if not monitor:
        await db.rollback()
        await owned(db, owner_id, mid)
        raise HTTPException(409, "busy")
    if imported and any(p.source not in monitor.sources for p in imported):
        await db.rollback()
        raise HTTPException(422, "source_mismatch")
    row = await db.get(AccountSettings, owner_id)
    await db.commit()

    try:
        cfg = effective(row)
        results, prepared = await asyncio.wait_for(prepare(db, monitor, imported, cfg), timeout=300)
        finished = now()
        values = dict(results=results, last_run=finished, lease_until=0)
        if imported is None:
            values["next_run"] = finished + monitor.interval_minutes * 60
        # Fence out a stale worker if its lease expired during a process pause.
        saved = await db.execute(update(Monitor).where(
            Monitor.id == mid, Monitor.lease_until == lease
        ).values(**values))
        if not saved.rowcount:
            raise HTTPException(409, "busy")
        await store(db, monitor, prepared)
        await db.commit()
        await db.refresh(monitor)
        return monitor
    except (Exception, asyncio.CancelledError) as exc:
        await db.rollback()
        await db.execute(update(Monitor).where(
            Monitor.id == mid, Monitor.lease_until == lease
        ).values(lease_until=0, next_run=now() + 900, results={"job": {"status": "failed"}}))
        await db.commit()
        if isinstance(exc, asyncio.TimeoutError):
            raise HTTPException(504, "timeout") from None
        raise
