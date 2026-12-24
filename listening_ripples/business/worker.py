"""Durable leased worker. External requests always run outside the project lock."""

import asyncio
import logging
import statistics
import struct
from datetime import datetime, timedelta

import httpx
from fastapi import HTTPException
from sqlalchemy import case, delete, func, select, update

from listening_ripples.config import settings
from listening_ripples.models.monitoring import AccountSettings
from listening_ripples.models.users import User
from listening_ripples.monitoring import delivery, semantic, sources
from listening_ripples.monitoring.analysis import analyze, rules
from listening_ripples.monitoring.preferences import effective
from listening_ripples.users.dependencies import async_db

from .admin import suspend
from .cases import escalate, notify, trigger, visible
from .core import (
    audit,
    charge,
    enqueue,
    live,
    project_lock,
    require,
    schedule_at,
    usage,
    zone,
)
from .ingest import erase, evidence, ingest, queue_run, route_item
from .models import (
    Destination,
    Hit,
    Incident,
    Invitation,
    Item,
    Job,
    Member,
    Permit,
    Project,
    Report,
    Watch,
    now,
)
from .outbox import message, next_slot
from .reports import daily

log = logging.getLogger(__name__)
SEND = ("notify", "test", "digest")


async def allowed(db, p, row):
    if not row or not row.approver:
        return False
    ids = {row.author, row.approver}
    count = await db.scalar(
        select(func.count(Member.id))
        .join(User, User.id == Member.user_id)
        .where(
            Member.project_id == p.id,
            Member.user_id.in_(ids),
            User.is_active.is_(True),
            Member.role.in_(["lead", "admin"]),
        )
    )
    return count == len(ids)


async def fetch_grant(db, p, source):
    grant = await db.scalar(
        select(Permit)
        .where(
            Permit.project_id == p.id,
            Permit.source == source,
            Permit.approver.is_not(None),
            Permit.expires > now(),
        )
        .execution_options(populate_existing=True)
    )
    require(await allowed(db, p, grant), "source_not_approved")
    return grant


async def fenced(db, pid, key, seq):
    p = await project_lock(db, pid)
    j = await db.scalar(
        select(Job)
        .where(
            Job.project_id == pid,
            Job.id == key,
            Job.attempt == seq,
            Job.state == "running",
            Job.lease > now(),
        )
        .execution_options(populate_existing=True)
    )
    require(j and live(p), "lost_lease", 409)
    return p, j


async def collect_page(db, p, j, token):
    w = await db.scalar(select(Watch).where(Watch.project_id == p.id, Watch.id == j.ref))
    require(w and w.version == j.payload["version"], "updated_monitor", 409)
    spec = w.spec
    tasks = [
        (s, kw) for s in spec["sources"] for kw in dict.fromkeys([spec["keyword"], *spec["alternatives"]])
    ]
    progress = j.result
    index = progress.get("index", 0)
    source, term = tasks[index]
    cursor, page = progress.get("cursor", 0), progress.get("page", 1)
    try:
        grant = await fetch_grant(db, p, source)
        require(
            grant.policy["collect"] and spec["interval_minutes"] >= grant.policy["minimum"],
            "source_not_approved",
        )
    except HTTPException:
        # Do not let an expired source suppress other authorized sources in the batch.
        w.health = {**w.health, source: {"status": "authorization_expired", "at": now(), "partial": True}}
        audit(db, p.id, None, "source.blocked", w.id, source=source)
        j.result = {
            **progress,
            "index": index + 1,
            "cursor": 0,
            "page": 1,
            "errors": progress.get("errors", 0) + 1,
        }
        return "queued" if index + 1 < len(tasks) else "partial"
    require((await usage(db, p)).get("requests", 0) < p.contract.get("requests", 10000), "request_limit", 429)
    await charge(db, p, "requests", f"{j.id}:{j.attempt}")
    cfg = effective(AccountSettings(owner_id=p.id, **{source: grant.credentials}))
    secret = grant.credentials
    await db.commit()
    stamp = now()
    status, posts, nxt, complete = "ok", [], None, False
    try:
        async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
            if source == "douyin":
                posts, nxt, complete = await sources.douyin_page(client, term, cfg, cursor)
            else:
                posts = await sources.fetch(client, source, term, cfg)
    except sources.SourceError as exc:
        status = str(exc)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
        status = "network_error"
    p, j = await fenced(db, *token)
    await db.refresh(w)
    require(w.version == j.payload["version"], "updated_monitor", 409)
    grant = await fetch_grant(db, p, source)
    require(grant.credentials == secret and grant.policy["collect"], "source_changed", 409)
    result = await ingest(db, p, w, posts, {source: grant}, "api") if posts else {}
    more = nxt is not None and page < spec["pages"]
    health = w.health.get(source, {})
    failures = 0 if status == "ok" else health.get("failures", 0) + 1
    gap = not complete or (nxt is not None and not more) or status != "ok"
    state = dict(
        status=status,
        failures=failures,
        at=stamp,
        page=page,
        partial=gap,
        last_ok=stamp if not failures else health.get("last_ok"),
        **result,
    )
    if gap:
        state["gap_since"] = health.get("gap_since", stamp)
    w.health = {**w.health, source: state}
    if failures >= 2 or status in ("denied", "douyin_permission"):
        await trigger(db, p, w.id + "-" + source, "运维", 3, kind="outage")
    audit(db, p.id, None, "collect.page", j.id, source=source, term_index=index, **state)
    retry = status in ("quota", "network_error", "platform_error") and progress.get("retry", 0) < 2
    if retry:
        index2 = index
    else:
        index2 = index if more else index + 1
    j.result = {
        "index": index2,
        "cursor": cursor if retry else (nxt if more else 0),
        "page": page if retry else (page + 1 if more else 1),
        "retry": progress.get("retry", 0) + 1 if retry else 0,
        "partial": gap or progress.get("partial", False),
        "errors": progress.get("errors", 0) + int(bool(failures) and not retry),
        "added": progress.get("added", 0) + result.get("added", 0),
    }
    if index2 < len(tasks):
        j.due = now() + (60 * failures if retry else 0)
        return "queued"
    return "partial" if j.result["errors"] or j.result["partial"] else "done"


async def infer(db, p, j, token):
    item = await db.scalar(select(Item).where(*visible(p.id), Item.id == j.ref))
    if not item or item.manual or item.revision != j.payload["revision"]:
        return "held"
    g = await fetch_grant(db, p, item.source)
    mode = g.policy["model"]
    vec = g.policy["semantic"]
    count = int(mode != "rules") + int(vec)
    if count and (await usage(db, p)).get("models", 0) + count > p.contract.get("models", 0):
        item.analysis = {**item.analysis, "fallback": "budget"}
        return "held"
    # Reserve before releasing the lock. Billable successes are recorded separately.
    if count:
        await charge(db, p, "models", j.id, count)
    await db.commit()
    vector = None
    result, method = rules(item.body), "fallback"
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        try:
            if mode == "rules":
                result, method = rules(item.body), "rules"
            else:
                result, method = await asyncio.wait_for(
                    analyze(client, item.body, "zh", settings, deepseek=mode == "deepseek"), 45
                )
                if method == "rules":
                    method = "fallback"
            if vec:
                vector = (await semantic.embed(client, settings, [item.body]))[0]
        except (TimeoutError, ValueError, KeyError, IndexError, TypeError, httpx.HTTPError):
            # If embedding alone fails keep the completed classification.
            vector = None
    p, j = await fenced(db, *token)
    current = await fetch_grant(db, p, item.source)
    await db.refresh(item)
    if (
        current.policy["model"] != mode
        or current.policy["semantic"] != vec
        or item.manual
        or item.revision != j.payload["revision"]
        or item.expires <= now()
    ):
        return "held"
    item.risk, item.topic, item.sentiment = result.risk, result.topic, result.sentiment
    model = settings.WAVES_DEEPSEEK_MODEL if mode == "deepseek" else settings.WAVES_OLLAMA_MODEL
    item.analysis = {
        **evidence(item.body, result, method),
        "model": model if mode != "rules" else None,
        "embedding": settings.WAVES_EMBEDDING_MODEL if vector else None,
    }
    if vector:
        candidates = await db.scalars(
            select(Item)
            .where(
                *visible(p.id, "display"),
                Item.id != item.id,
                Item.vector.is_not(None),
                Item.created >= now() - 604800,
            )
            .order_by(Item.created.desc())
            .limit(200)
        )
        best = semantic.RELATED
        for other in candidates:
            if (
                len(other.vector) != len(vector) * 4
                or other.analysis.get("embedding") != settings.WAVES_EMBEDDING_MODEL
            ):
                continue
            score = sum(a * b for a, b in zip(vector, struct.unpack(f"<{len(vector)}f", other.vector)))
            if score >= best:
                best = score
                item.analysis = {**item.analysis, "similar": other.id, "score": round(score, 4)}
        item.vector = struct.pack(f"<{len(vector)}f", *vector)
    j.result = {"method": method, "semantic": bool(vector)}
    if count:
        if method not in ("rules", "fallback"):
            await charge(db, p, "successful_analysis", j.id)
        if vector:
            await charge(db, p, "successful_vector", j.id)
    if not j.payload.get("silent"):
        await route_item(db, p, item)
    return "partial" if method == "fallback" or vec and not vector else "done"


async def fallback(db, p, j):
    if j.kind == "notify" and not j.payload["backup"]:
        row = await db.scalar(
            select(Incident).where(
                Incident.project_id == p.id,
                Incident.id == j.payload["case"],
                Incident.active == 1,
                Incident.cycle == j.payload["cycle"],
            )
        )
        if row:
            await notify(db, p, row, j.payload["phase"], backup=True)


async def send(db, p, j, token):
    d = await db.get(Destination, j.ref)
    if not await allowed(db, p, d):
        await fallback(db, p, j)
        return "held"
    payload = await message(db, p, j)
    if not payload:
        return "skipped"
    await db.commit()
    status = await delivery.deliver(*payload)
    p, j = await fenced(db, *token)
    j.result = {"status": status}
    if status == "sent":
        return "sent"
    await fallback(db, p, j)
    if status == "push_unreachable":
        return "unknown"
    if status in ("quota", "temporary") and j.attempt < 4:
        j.due = now() + (30, 120, 600)[j.attempt - 1]
        return "queued"
    await db.execute(
        update(Destination)
        .where(
            Destination.project_id == p.id,
            Destination.id == j.ref,
            Destination.version == j.payload["version"],
        )
        .values(enabled=False)
    )
    return "failed"


async def execute(pid, key):
    async with async_db.AsyncSessionLocal() as db:
        p = await project_lock(db, pid)
        if not p or not live(p):
            return
        row = await db.scalar(
            select(Job)
            .where(Job.project_id == pid, Job.id == key, Job.state == "queued", Job.due <= now())
            .with_for_update(skip_locked=True)
        )
        if not row:
            return
        kind = row.kind
        row.state, row.lease, row.attempt = "running", now() + 100, row.attempt + 1
        token = (pid, key, row.attempt)
        audit(db, pid, None, "job.start", key, attempt=row.attempt, kind=kind)
        await db.commit()
        try:
            p, row = await fenced(db, *token)
            async with asyncio.timeout(80):
                from .bridge import synchronize

                handler = {
                    "collect": collect_page,
                    "analysis": infer,
                    "sync": synchronize,
                    "daily": daily,
                }.get(kind, send)
                state = await handler(db, p, row, token)
        except Exception as exc:  # noqa: BLE001 - fence the attempt after any adapter failure
            await db.rollback()
            log.warning("Job %s: %s", key, type(exc).__name__)
            try:
                p, row = await fenced(db, *token)
            except HTTPException:
                return
            state = "unknown" if kind in SEND else "failed"
            row.result = {"status": exc.detail if isinstance(exc, HTTPException) else "job_error"}
            if kind in SEND:
                await fallback(db, p, row)
        row.state, row.lease = state, 0
        audit(db, pid, None, "job." + state, key, attempt=row.attempt, result=row.result)
        await db.commit()


def spike_detect(current, history):
    if len(history) < 5:
        return None
    base = max(1, statistics.median(history))
    return {
        "count": current,
        "base": base,
        "trigger": current >= 20 and current >= 3 * base,
        "low": current < 2 * base,
    }


async def spike(db, p, w, stamp):
    slot = stamp // 900 * 900
    last = w.health.get("spike", {})
    if last.get("slot") == slot:
        return
    # A missing or truncated source cannot establish a baseline.
    if any(
        w.health.get(s, {}).get("partial", True)
        or w.health[s]["at"] < stamp - 120 - w.spec["interval_minutes"] * 60
        for s in w.spec["sources"]
    ):
        w.health = {**w.health, "spike": {"slot": slot, "status": "gap"}}
        return
    n = await db.scalar(
        select(func.count(Hit.id))
        .join(Item, Item.id == Hit.item_id)
        .where(
            Hit.project_id == p.id,
            Hit.watch_id == w.id,
            *visible(p.id),
            ~Item.historical,
            Hit.created >= slot - 3600,
            Hit.created < slot,
        )
    )
    history = (
        await db.scalars(
            select(Job).where(
                Job.project_id == p.id,
                Job.kind == "window",
                Job.ref == w.id,
                Job.due.in_([slot - i * 86400 for i in range(1, 8)]),
            )
        )
    ).all()
    sample = spike_detect(n, [j.result["count"] for j in history if j.payload["version"] == w.version])
    window = await enqueue(db, p.id, "window", f"window:{w.id}:{slot}", w.id, {"version": w.version}, slot)
    window.result, window.state = {"count": n}, "done"
    low = last.get("low_streak", 0) + 1 if sample and sample["low"] and last.get("slot") == slot - 900 else 0
    active = last.get("active", False) and low < 2
    if sample and sample["trigger"] and not active:
        await trigger(db, p, w.id + "-spike", w.spec["team"], 2, kind="spike")
        active = True
    w.health = {
        **w.health,
        "spike": {
            "slot": slot,
            "active": active,
            "low_streak": low,
            "status": "ok" if sample else "insufficient",
            "sample": sample,
        },
    }


async def plan(pid, urgent=False):
    stamp = now()
    async with async_db.AsyncSessionLocal() as db:
        p = await project_lock(db, pid)
        if not p:
            return []
        if not urgent and p.maintenance <= stamp:
            expired = (
                await db.scalars(select(Item).where(Item.project_id == pid, Item.expires <= stamp).limit(100))
            ).all()
            for item in expired:
                await erase(db, pid, item, False)
            if expired:
                audit(db, pid, None, "retention.purge", pid, count=len(expired))
            await db.execute(delete(Report).where(Report.project_id == pid, Report.expires <= stamp))
            await db.execute(
                delete(Invitation).where(Invitation.project_id == pid, Invitation.expires <= stamp)
            )
            for g in await db.scalars(select(Permit).where(Permit.project_id == pid)):
                if g.expires <= stamp:
                    g.approver = None
                    g.credentials = None
                elif g.approver:
                    for days in (14, 3):
                        if g.expires - stamp <= days * 86400:
                            key = f"expiry:{g.id}:{g.expires}:{days}"
                            if not await db.scalar(
                                select(Job.id).where(Job.project_id == pid, Job.key == key)
                            ):
                                db.add(
                                    Job(
                                        project_id=pid,
                                        kind="expiry",
                                        ref=g.id,
                                        key=key,
                                        state="done",
                                        result={"source": g.source, "days": days},
                                    )
                                )
                                audit(db, pid, None, "permit.expiring", g.id, days=days)
            midnight = schedule_at(p, stamp, "00:00")
            if live(p) and p.created < midnight and stamp >= schedule_at(p, stamp, "09:00"):
                await enqueue(db, pid, "daily", f"daily:{midnight}", pid, {"end": midnight})
            p.maintenance = stamp + 300
        if not live(p):
            if p.active:
                await suspend(db, pid)
                p.active = False
                audit(db, pid, None, "contract.expired", pid)
            await db.commit()
            return []
        kinds = SEND if urgent else ("analysis", "collect", "sync", "daily")
        for job in await db.scalars(
            select(Job).where(
                Job.project_id == pid, Job.kind.in_(kinds), Job.state == "running", Job.lease <= stamp
            )
        ):
            if job.kind in SEND:
                job.state = "unknown"
                await fallback(db, p, job)
            else:
                job.state = "failed" if job.attempt > 30 else "queued"
            audit(db, pid, None, "lease.expired", job.id, state=job.state)
        if urgent:
            await escalate(db, p, stamp)
            for delayed in await db.scalars(
                select(Job).where(
                    Job.project_id == pid,
                    Job.kind == "notify",
                    Job.state.in_(["running", "queued"]),
                    Job.due <= stamp - 60,
                )
            ):
                await fallback(db, p, delayed)
        else:
            for w in await db.scalars(select(Watch).where(Watch.project_id == pid, Watch.enabled)):
                if w.due <= stamp:
                    interval = w.spec["interval_minutes"] * 60
                    missed = (stamp - w.due) // interval
                    await queue_run(db, p, w, f"slot:{w.id}:{w.version}:{w.due}")
                    if missed:
                        audit(db, pid, None, "schedule.gap", w.id, missed=missed)
                    w.due += (missed + 1) * interval
                if w.spec["spike"]:
                    await spike(db, p, w, stamp)
            for d in await db.scalars(
                select(Destination).where(
                    Destination.project_id == pid, Destination.enabled, Destination.due <= stamp
                )
            ):
                if d.policy["mode"] == "digest":
                    interval = d.policy["interval"]
                    if interval:
                        start, end = d.due - interval * 60, d.due
                    else:
                        end = schedule_at(p, d.due, "00:00")
                        start = int((datetime.fromtimestamp(end, zone(p)) - timedelta(days=1)).timestamp())
                    await enqueue(
                        db,
                        pid,
                        "digest",
                        f"digest:{d.id}:{d.version}:{end}",
                        d.id,
                        {"start": max(start, d.verified), "end": end, "version": d.version},
                    )
                d.due = next_slot(p, d, d.due)
        result = (
            await db.scalars(
                select(Job.id)
                .where(Job.project_id == pid, Job.state == "queued", Job.kind.in_(kinds), Job.due <= stamp)
                .order_by(case((Job.kind == "notify", 0), else_=1), Job.due, Job.created)
                .limit(8)
            )
        ).all()
        await db.commit()
        return result


async def tick(urgent=False):
    async with async_db.AsyncSessionLocal() as db:
        ids = (await db.scalars(select(Project.id))).all()
    # SQLite only has one writer. Concurrent project locks cause spurious failures there.
    limit = asyncio.Semaphore(1 if async_db.engine.dialect.name == "sqlite" else 8)

    async def run(pid):
        try:
            async with limit:
                keys = await plan(pid, urgent)

            async def one(key):
                async with limit:
                    await execute(pid, key)

            await asyncio.gather(*(one(k) for k in keys))
        except Exception as exc:  # noqa: BLE001 - isolate per-project failures
            log.error("Project task %s failed: %s", pid, type(exc).__name__)

    await asyncio.gather(*(run(pid) for pid in ids))


async def loop(urgent):
    while True:
        try:
            await tick(urgent)
        except Exception as exc:  # noqa: BLE001 - keep the scheduler alive after transient outages
            log.error("Workspace scheduler: %s", type(exc).__name__)
        await asyncio.sleep(5 if urgent else 15)


async def run():
    try:
        await asyncio.gather(loop(True), loop(False))
    finally:
        await async_db.engine.dispose()


if __name__ == "__main__":
    import sys

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(run())
