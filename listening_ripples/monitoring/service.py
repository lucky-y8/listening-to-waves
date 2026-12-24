import asyncio
import time

import httpx
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from listening_ripples.models.monitoring import AccountSettings, Alert, Mention, Monitor, PendingPush, PendingReport, PushChannel
from listening_ripples.models.users import User
from . import connectors, discussion, semantic, sources
from listening_ripples.models.monitoring import Connector
from .analysis import analyze, rules
from .engagement import COUNTERS
from .matching import excerpt, keyword_level
from .preferences import effective
from .regions import mentioned_places
from .schemas import Post, Source


def now() -> int:
    return int(time.time())


async def owned(db: AsyncSession, owner_id: int, mid: int) -> Monitor:
    monitor = await db.scalar(select(Monitor).where(Monitor.id == mid, Monitor.owner_id == owner_id, ~Monitor.demo))
    if not monitor:
        raise HTTPException(404, "not_found")
    return monitor


async def store(db, monitor, prepared, vectors=(), threads=None, stamp=None):
    mentions = []
    for post, timestamp, result, method, origin in prepared:
        mentions.append(Mention(
            monitor_id=monitor.id, origin=origin, collected_at=timestamp, method=method,
            keyword_level=keyword_level(monitor.keyword, post.text, origin),
            places=mentioned_places(post.text),
            interaction_at=timestamp if any(getattr(post, k) is not None for k in COUNTERS) else None,
            **post.model_dump(mode="json", exclude={"comment_items"}), **result.model_dump(),
        ))
    db.add_all(mentions)
    await db.flush()
    if vectors:
        for item, vector in zip(mentions, vectors, strict=True):
            vector.mention_id = item.id
            db.add(vector)
    for item in mentions:
        discussion.snapshot(db, item, {}, item.collected_at, first=True)
        if threads and (item.source, item.external_id) in threads:
            await apply_comments(db, item, threads.pop((item.source, item.external_id)), stamp)
    if monitor.auto_brief and not monitor.demo:
        for item in mentions:
            if item.risk >= monitor.threshold:
                item.brief_due = stamp or now()
    db.add_all([Alert(mention_id=item.id) for item in mentions if item.risk >= monitor.threshold])
    if monitor.demo or not mentions:
        return
    # Only monitors explicitly linked by the owner create project sync work.
    from listening_ripples.business.bridge import queue_linked
    await queue_linked(db,monitor,mentions)
    await enqueue(db, monitor, mentions)


async def apply_comments(db, item, group, stamp):
    comments, expiry, origin, stats = group
    n, raised = await discussion.merge(db, item, comments, stamp, origin, expiry)
    stats["comments_added"] = stats.get("comments_added", 0) + n
    return raised


async def update_comments(db, monitor, item, group, stamp):
    """Merge into an existing post and reopen its alert only on a risk increase."""
    raised = await apply_comments(db, item, group, stamp)
    if not raised or item.risk < monitor.threshold:
        return False
    alert = await db.scalar(select(Alert).where(Alert.mention_id == item.id))
    if alert:
        alert.read_at = None
    else:
        db.add(Alert(mention_id=item.id))
    if monitor.auto_brief:
        item.brief_due = stamp
    return True


async def enqueue(db, monitor, mentions, *, escalation=False):
    # Queue in the same transaction as the new mentions. Lock in a fixed order
    # so a concurrent destination change can discard the old queue atomically.
    channels = await db.execute(select(PushChannel).where(
        PushChannel.owner_id == monitor.owner_id, PushChannel.enabled
    ).order_by(PushChannel.id).with_for_update())
    for channel in channels.scalars():
        for item in mentions:
            excluded = channel.alerts_only and (item.risk < monitor.threshold or item.risk not in channel.risk_levels)
            for queue in ([PendingPush, PendingReport] if channel.report_at else [PendingPush]):
                existing = await db.get(queue, (channel.id, item.id)) if escalation else None
                if excluded:
                    if existing:
                        await db.delete(existing)
                    continue
                if existing:
                    existing.batch = 0
                else:
                    db.add(queue(channel_id=channel.id, mention_id=item.id))


async def prepare(db: AsyncSession, monitor: Monitor, imported: list[Post] | None, cfg, prefs,
                  run_sources: list[Source]):
    results = {}
    posts = []
    grants = {}
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        if imported is None:
            for source in run_sources:
                try:
                    grant = await db.get(Connector, (monitor.id, source))
                    partial = False
                    if grant and grant.status != "removed":
                        grants[source] = grant
                        batch, partial = await connectors.pull(db, client, monitor, grant)
                    else:
                        await db.commit()
                        batch = await sources.fetch(client, source, monitor.keyword, cfg)
                    posts.extend(batch)
                    results[source] = {"status": "ok", "received": len(batch), "added": 0}
                    if partial:
                        results[source]["partial"] = True
                except sources.SourceError as exc:
                    results[source] = {"status": str(exc), "received": 0, "added": 0}
        else:
            posts = imported
            results["import"] = {"status": "ok", "received": len(posts), "added": 0}

        # Don't pay for inference on an existing or repeated result.
        existing = await db.execute(select(Mention.source, Mention.external_id, Mention.id).where(
            Mention.monitor_id == monitor.id,
            Mention.external_id.in_([p.external_id for p in posts]),
        ))
        seen = {(source, eid): mid for source, eid, mid in existing}
        await db.commit()
        updates = {}
        threads = {}
        fresh = {}
        origin = "import" if imported is not None else "api"
        required_level = 2 if monitor.exact_match else int(origin == "api")
        for post in posts:
            if required_level and keyword_level(monitor.keyword, post.text, origin) < required_level:
                info = results["import" if imported is not None else post.source]
                info["filtered"] = info.get("filtered", 0) + 1
                continue
            key = (post.source, post.external_id)
            if post.comment_items:
                grant = grants.get(post.source)
                expiry = min(grant.expires, now() + grant.days * 86400) if grant else now() + 90 * 86400
                group = threads.setdefault(key, ([], expiry, "feed" if grant else origin,
                                                  results["import" if imported is not None else post.source]))
                group[0].extend(post.comment_items)
            counters = {k: getattr(post, k) for k in COUNTERS if getattr(post, k) is not None}
            if key in seen:
                if counters or post.comment_items:
                    updates.setdefault(seen[key], {}).update(counters)
            elif key in fresh:
                fresh[key] = fresh[key].model_copy(update=counters)
            else:
                fresh[key] = post
                results["import" if imported is not None else post.source]["added"] += 1

        # Leave time for persistence even if the local model is slow or cold.
        deadline = time.monotonic() + 195
        limit = asyncio.Semaphore(3)

        async def process(post):
            async with limit:
                try:
                    result, method = await asyncio.wait_for(
                        analyze(client, post.text, monitor.locale, cfg,
                                deepseek=bool(prefs and prefs.model in ("@deepseek", "@custom"))),
                        timeout=max(0, deadline - time.monotonic()),
                    )
                except asyncio.TimeoutError:
                    result, method = rules(post.text), "fallback"
                if prefs and prefs.model == "@custom":
                    method = method.replace("deepseek", "custom")
                if method in ("rules", "fallback"):
                    context = excerpt(post.text, monitor.keyword, monitor.exact_match)
                    if context:
                        result.summary = " ".join("".join(context.values()).split())[:400]
                return post, now(), result, method, origin

        prepared = await asyncio.gather(*(process(post) for post in fresh.values()))
        vectors = []
        if fresh and prefs and prefs.semantic:
            vectors = await semantic.group(db, client, cfg, monitor.id, [p.text for p in fresh.values()], now())
            for result in results.values():
                if result["added"]:
                    result["semantic"] = "ok" if vectors else "unavailable"
        return results, prepared, vectors, updates, threads


async def collect(db: AsyncSession, owner_id: int, mid: int, *,
                  imported: list[Post] | None = None, scheduled=False,
                  selected: list[Source] | None = None) -> Monitor:
    stamp = now()
    lease = stamp + 360
    claim = update(Monitor).where(
        Monitor.id == mid, Monitor.owner_id == owner_id, ~Monitor.demo,
        Monitor.lease_until <= stamp,
        Monitor.owner_id.in_(select(User.id).where(User.is_active.is_(True))),
    )
    if scheduled:
        claim = claim.where(Monitor.enabled, Monitor.next_run <= stamp,
                            Monitor.owner_id.in_(select(AccountSettings.owner_id).where(
                                AccountSettings.scheduled)))
    monitor = await db.scalar(claim.values(lease_until=lease).returning(Monitor)
                              .execution_options(populate_existing=True))
    if not monitor:
        await db.rollback()
        await owned(db, owner_id, mid)
        raise HTTPException(409, "busy")
    if (imported and any(p.source not in monitor.sources for p in imported)) or (
        selected is not None and (not selected or not set(selected).issubset(monitor.sources))
    ):
        await db.rollback()
        raise HTTPException(422, "source_mismatch")
    row = await db.get(AccountSettings, owner_id)
    await db.commit()

    try:
        run_sources = [s for s in monitor.sources if selected is None or s in selected]
        cfg = effective(row) if selected is None else effective(row, run_sources)
        results, prepared, vectors, updates, threads = await asyncio.wait_for(
            prepare(db, monitor, imported, cfg, row, run_sources), timeout=300
        )
        finished = now()
        values = dict(results=results, last_run=finished, lease_until=0)
        if imported is None and selected is None:
            values["next_run"] = finished + monitor.interval_minutes * 60
        # Fence out a stale worker if its lease expired during a process pause.
        saved = await db.execute(update(Monitor).where(
            Monitor.id == mid, Monitor.lease_until == lease
        ).values(**values))
        if not saved.rowcount:
            raise HTTPException(409, "busy")
        raised = []
        if updates:
            for item in await db.scalars(select(Mention).where(
                    Mention.monitor_id == mid, Mention.id.in_(updates)).order_by(Mention.id).with_for_update()):
                discussion.snapshot(db, item, updates[item.id], finished)
                group = threads.pop((item.source, item.external_id), None)
                if group and await update_comments(db, monitor, item, group, finished):
                    raised.append(item)
        await store(db, monitor, prepared, vectors, threads, finished)
        if raised:
            await enqueue(db, monitor, raised, escalation=True)
        await db.execute(update(Monitor).where(Monitor.id == mid).values(results=results))
        await db.commit()
        await db.refresh(monitor)
        return monitor
    except (Exception, asyncio.CancelledError) as exc:
        await db.rollback()
        failure = dict(lease_until=0, results={"job": {"status": "failed"}})
        if selected is None:
            failure["next_run"] = now() + 900
        await db.execute(update(Monitor).where(
            Monitor.id == mid, Monitor.lease_until == lease
        ).values(**failure))
        await db.commit()
        if isinstance(exc, asyncio.TimeoutError):
            raise HTTPException(504, "timeout") from None
        raise
