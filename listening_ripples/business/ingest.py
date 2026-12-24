"""Audited source grants, deterministic matching, canonical items and monitor hits."""

from typing import Literal

from fastapi import APIRouter, Header, Query
from pydantic import Field, model_validator
from sqlalchemy import delete, func, select, update

from listening_ripples.monitoring.analysis import COMPLAINT, CRITICAL, NEGATIVE, rules
from listening_ripples.monitoring.discussion import anonymize, labels
from listening_ripples.monitoring.matching import contains, normalize
from listening_ripples.monitoring.preferences import (
    Changes,
    PrivateInput,
    PrivateRoute,
    encrypt,
)
from listening_ripples.monitoring.schemas import MonitorInput, Post, Source

from .cases import available, item_view, trigger, visible
from .core import Ctx, charge, enqueue, fingerprint, public, require, usage
from .models import (
    Hit,
    Incident,
    Item,
    Job,
    Permit,
    ProjectFeedback,
    Report,
    Tombstone,
    Watch,
    now,
    uid,
)

router = APIRouter(prefix="/projects/{pid}", route_class=PrivateRoute)


class Grant(PrivateInput):
    evidence: str = Field(min_length=2, max_length=160)
    expires: int = Field(gt=0, le=2147483647)
    days: int = Field(default=30, ge=1, le=365)
    minimum: int = Field(default=15, ge=15, le=1440)
    comments: bool = False
    collect: bool = False
    ingest: bool = True
    display: bool = False
    notify: bool = False
    export: bool = False
    model: Literal["rules", "ollama", "deepseek"] = "rules"
    semantic: bool = False
    credentials: Changes | None = None


async def invalidate(db, pid):
    await db.execute(delete(Report).where(Report.project_id == pid))


@router.get("/permits")
async def grants(c: Ctx):
    c.allow("admin", "lead", "auditor", inactive=True)
    return [
        public(g, "source", "policy", "expires", "author", "approver")
        for g in await c.db.scalars(select(Permit).where(Permit.project_id == c.pid))
    ]


@router.put("/permits/{source}")
async def propose(source: Source, data: Grant, c: Ctx):
    c.allow("admin")
    require(data.expires > now(), "expired", 422)
    obj = await c.db.scalar(select(Permit).where(Permit.project_id == c.pid, Permit.source == source))
    if not obj:
        obj = Permit(id=uid(), project_id=c.pid, source=source)
        c.db.add(obj)
    obj.credentials = None
    if data.collect:
        key = data.credentials.model_dump().get(source) if data.credentials else None
        require(key, "source_credentials_required", 422)
        obj.credentials = encrypt(c.pid, source, key)
    obj.policy = data.model_dump(exclude={"credentials"})
    obj.expires, obj.author, obj.approver = data.expires, c.actor, None
    # Renewing a permit must never extend the retention window of existing posts.
    for item in await c.db.scalars(select(Item).where(Item.project_id == c.pid, Item.source == source)):
        item.expires = min(item.expires, data.expires, item.created + data.days * 86400)
        if not data.semantic:
            item.vector = None
    if not data.comments:
        items = select(Item.id).where(Item.project_id == c.pid, Item.source == source)
        await c.db.execute(delete(ProjectFeedback).where(ProjectFeedback.project_id == c.pid,
                                                         ProjectFeedback.item_id.in_(items)))
        await c.db.execute(update(Item).where(Item.project_id == c.pid, Item.source == source)
                           .values(discussion_risk=0))
    await invalidate(c.db, c.pid)
    c.audit("permit.propose", obj.id, policy=obj.policy, source=source)
    await c.db.commit()
    return public(obj, "source", "policy")


@router.post("/permits/{key}/approve")
async def approve(key: str, c: Ctx):
    c.allow("lead", "admin")
    g = await c.get(Permit, key)
    require(g.author != c.actor, "independent_review")
    require(g.expires > now(), "expired", 409)
    g.approver = c.actor
    g.policy = {**g.policy, "approval_id": uid()}
    c.audit("permit.approve", key, source=g.source)
    await c.db.commit()
    return {"approved": True}


@router.delete("/permits/{key}")
async def revoke(key: str, c: Ctx):
    c.allow("admin", "lead", inactive=True)
    g = await c.get(Permit, key)
    g.expires, g.credentials, g.approver = now(), None, None
    await invalidate(c.db, c.pid)
    await c.db.execute(
        update(Item).where(Item.project_id == c.pid, Item.source == g.source).values(expires=now())
    )
    c.audit("permit.revoke", key, source=g.source)
    await c.db.commit()
    return {"revoked": True}


class Spec(MonitorInput):
    alternatives: list[str] = Field(default=[], max_length=4)
    required: list[str] = Field(default=[], max_length=10)
    excluded: list[str] = Field(default=[], max_length=10)
    team: str = Field(default="值班组", min_length=1, max_length=40)
    spike: bool = False
    pages: int = Field(1, ge=1, le=5)

    @model_validator(mode="after")
    def terms(self):
        if any(not x.strip() or len(x) > 100 for x in self.alternatives + self.required + self.excluded):
            raise ValueError("invalid_terms")
        return self


class Preview(PrivateInput):
    spec: Spec
    samples: list[Post] = Field(default=[], max_length=30)


def match(spec, text):
    value = normalize(text)
    def has(k):
        return contains(value, normalize(k), spec.get("exact_match", False))

    found = [k for k in [spec["keyword"], *spec["alternatives"]] if has(k)]
    missing = [k for k in spec["required"] if not has(k)]
    excluded = [k for k in spec["excluded"] if has(k)]
    return {
        "matches": bool(found and not missing and not excluded),
        "found": found,
        "missing": missing,
        "excluded": excluded,
    }


async def gaps(db, pid, spec):
    grant = {
        g.source: g
        for g in await db.scalars(
            select(Permit).where(
                Permit.project_id == pid, Permit.approver.is_not(None), Permit.expires > now()
            )
        )
    }
    return [
        s
        for s in spec["sources"]
        if s not in grant
        or not grant[s].policy["collect"]
        or spec["interval_minutes"] < grant[s].policy["minimum"]
    ]


@router.post("/monitors/preview")
async def preview(data: Preview, c: Ctx):
    c.allow("admin", "lead", "analyst")
    spec = data.spec.model_dump()
    pages = sum(spec["pages"] if s == "douyin" else 1 for s in spec["sources"])
    return {
        "missing": await gaps(c.db, c.pid, spec),
        "max_daily_queries": pages * (1 + len(spec["alternatives"])) * (1 + 1439 // spec["interval_minutes"]),
        "samples": [match(spec, row.text) for row in data.samples],
    }


@router.get("/monitors")
async def list_watches(c: Ctx):
    c.allow("lead", "admin", "analyst", "agent", inactive=True)
    rows = await c.db.scalars(select(Watch).where(Watch.project_id == c.pid).order_by(Watch.created.desc()))
    return [public(w, "version", "spec", "enabled", "due", "health") for w in rows]


@router.post("/monitors", status_code=201)
@router.put("/monitors/{mid}")
async def save_watch(data: Spec, c: Ctx, mid: str | None = None):
    c.allow("admin", "lead")
    spec = data.model_dump()
    if data.enabled:
        require(not await gaps(c.db, c.pid, spec), "source_not_approved", 409)
    if mid:
        w = await c.get(Watch, mid)
        require(not w.spec.get("linked"), "edit_original_monitor", 409)
        w.version += 1
    else:
        total = await c.db.scalar(select(func.count(Watch.id)).where(Watch.project_id == c.pid))
        require(total < c.project.contract.get("watches", 5), "watch_limit", 429)
        w = Watch(id=uid(), project_id=c.pid, version=1)
        c.db.add(w)
    w.due, w.spec, w.enabled, w.health = now(), spec, data.enabled, {}
    c.audit("monitor.save", w.id, spec=spec, version=w.version)
    await c.db.commit()
    return public(w, "version", "spec", "enabled")


async def queue_run(db, p, w, key):
    previous = await db.scalar(select(Job).where(Job.project_id == p.id, Job.key == key))
    if previous:
        require(previous.ref == w.id, "key_conflict", 409)
        return previous
    current = await db.scalar(
        select(Job).where(
            Job.project_id == p.id,
            Job.ref == w.id,
            Job.kind == "collect",
            Job.state.in_(["queued", "running"]),
        )
    )
    if current:
        return current
    return await enqueue(db, p.id, "collect", key, w.id, {"version": w.version, "slot": w.due})


@router.post("/monitors/{mid}/runs", status_code=202)
async def run(mid: str, c: Ctx, key: str = Header(alias="Idempotency-Key", min_length=8, max_length=128)):
    c.allow("admin", "lead")
    w = await c.get(Watch, mid)
    require(not w.spec.get("linked"), "edit_original_monitor", 409)
    require(not await gaps(c.db, c.pid, w.spec), "source_not_approved", 409)
    job = await queue_run(c.db, c.project, w, f"manual:{c.actor}:{key}")
    c.audit("monitor.run", w.id, job=job.id)
    await c.db.commit()
    return {"id": job.id, "state": job.state}


def evidence(body, result, method="rules"):
    value = normalize(body)
    terms = {3: CRITICAL, 2: COMPLAINT, 1: NEGATIVE}.get(result.risk, ())
    return {
        "summary": result.summary,
        "method": method,
        "rules": "2026.12",
        "truncated": len(body) > 5000,
        "evidence": [{"term": t, "offset": value.index(t)} for t in terms if t in value][:8],
    }


async def route_item(db, p, item, silent=False):
    if item.historical:
        return
    watches = await db.scalars(
        select(Watch)
        .join(Hit, Watch.id == Hit.watch_id)
        .where(Watch.project_id == p.id, Hit.project_id == p.id, Hit.item_id == item.id)
    )
    level = max(item.risk, item.discussion_risk)
    teams = {w.spec["team"] for w in watches if level >= w.spec["threshold"]}
    for team in teams:
        await trigger(db, p, item.event, team, level, evidence=item.id, silent=silent)


async def import_discussion(db, p, item, incoming, *, collection=None):
    existing = {v.external_id: v for v in await db.scalars(select(ProjectFeedback).where(
        ProjectFeedback.project_id == p.id, ProjectFeedback.item_id == item.id,
        ProjectFeedback.external_id.in_([r.external_id for r in incoming])))}
    remaining = p.contract.get("comments", 10000) - (await usage(db, p)).get("comments", 0)
    previous = item.discussion_risk
    for key, row in {r.external_id: r for r in incoming}.items():
        if key in existing:
            if row.likes is not None:
                existing[key].likes = row.likes
            continue
        # A search may include optional snippets even at the project limit.
        # Keep the post; explicit imports still fail atomically on overage.
        if remaining <= 0 and collection is not None:
            collection["comments_skipped"] = collection.get("comments_skipped", 0) + 1
            continue
        require(remaining > 0, "comment_limit", 429)
        remaining -= 1
        await charge(db, p, "comments", fingerprint([item.id, key]))
        body = anonymize(row.text)
        info = labels(body)
        db.add(ProjectFeedback(project_id=p.id, item_id=item.id, external_id=key, parent_id=row.parent_id,
                               body=body, published=row.published_at, likes=row.likes, **info))
        item.discussion_risk = max(item.discussion_risk, info["risk"])
    await db.flush()
    return previous < item.discussion_risk


async def ingest(db, p, w, posts, grants, origin, historical=False, *, linked=False):
    quota = p.contract.get("items", 10000) - (await usage(db, p)).get("items", 0)
    stats = {"received": len(posts), "added": 0, "hits": 0, "duplicates": 0, "rejected": 0, "updated": 0}
    for post in posts:
        grant = grants.get(post.source)
        require(
            grant
            and grant.expires > now()
            and grant.approver
            and post.source in w.spec["sources"]
            and grant.policy["ingest" if origin == "import" else "collect"],
            "source_not_approved",
        )
        reason = {"matches": True, "linked": True} if linked else match(w.spec, post.text)
        key = fingerprint([post.source, post.external_id])
        if not reason["matches"] or await db.scalar(
            select(Tombstone.id).where(Tombstone.project_id == p.id, Tombstone.key == key)
        ):
            stats["rejected"] += 1
            continue
        item = await db.scalar(
            select(Item).where(
                Item.project_id == p.id, Item.source == post.source, Item.external_id == post.external_id
            )
        )
        if item and item.expires <= now():
            stats["rejected"] += 1
            continue
        new = item is None
        if new:
            require(quota > 0, "item_limit", 429)
            item = Item(
                id=uid(),
                project_id=p.id,
                source=post.source,
                external_id=post.external_id,
                origin=origin,
                historical=historical,
                revision=1,
                event=uid(),
                expires=min(grant.expires, now() + grant.policy["days"] * 86400),
            )
            stats["added"] += 1
            quota -= 1
            await charge(db, p, "items", key)
        elif historical and not item.historical:
            stats["duplicates"] += 1
            continue
        changed = new or item.body != post.text or (item.historical and not historical)
        if changed:
            if not new:
                stats["updated"] += 1
                item.revision += 1
                item.vector = None
                await invalidate(db, p.id)
            item.body, item.url, item.published = (
                post.text,
                str(post.url) if post.url else None,
                post.published_at,
            )
            item.historical = historical
            result = rules(post.text)
            item.language = result.language
            if not item.manual:
                item.risk, item.sentiment, item.topic = result.risk, result.sentiment, result.topic
                item.analysis = evidence(post.text, result)
            elif result.risk == 3:
                item.risk = 3
                item.analysis = evidence(post.text, result, "manual_review")
            else:
                item.analysis = {**item.analysis, "summary": "", "evidence": [], "review": True}
            db.add(item)
            await db.flush()
            if not item.manual and (grant.policy["model"] != "rules" or grant.policy["semantic"]):
                await enqueue(
                    db,
                    p.id,
                    "analysis",
                    f"item:{item.id}:{item.revision}",
                    item.id,
                    {"revision": item.revision},
                )
        if post.comment_items:
            if origin == "api" and not grant.policy.get("comments"):
                stats["comments_skipped"] = stats.get("comments_skipped", 0) + len(post.comment_items)
            else:
                require(grant.policy.get("comments"), "comments_not_approved")
                if await import_discussion(db, p, item, post.comment_items,
                                           collection=stats if origin == "api" else None):
                    changed = True
        hit = await db.scalar(
            select(Hit).where(Hit.project_id == p.id, Hit.item_id == item.id, Hit.watch_id == w.id)
        )
        if not hit:
            db.add(Hit(project_id=p.id, watch_id=w.id, item_id=item.id, version=w.version, reason=reason))
            stats["hits"] += 1
        elif not changed:
            stats["duplicates"] += 1
            continue
        await route_item(db, p, item)
    return stats


@router.post("/monitors/{mid}/import")
async def upload(mid: str, data: list[Post], c: Ctx, historical: bool = True):
    c.allow("lead", "admin", "analyst")
    require(0 < len(data) <= 30 and sum(len(x.comment_items) for x in data) <= 500, "batch_limit", 422)
    w = await c.get(Watch, mid)
    grants = {g.source: g for g in await c.db.scalars(select(Permit).where(Permit.project_id == c.pid))}
    result = await ingest(c.db, c.project, w, data, grants, "import", historical)
    c.audit("monitor.import", mid, historical=historical, **result)
    await c.db.commit()
    return result


@router.get("/items")
async def items(
    c: Ctx,
    source: str = "",
    before: int = 0,
    watch: str = "",
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    c.allow("lead", "agent", "analyst")
    q = select(Item).where(*visible(c.pid))
    if source:
        q = q.where(Item.source == source)
    if before:
        q = q.where(Item.created < before)
    if watch:
        q = q.join(Hit, Item.id == Hit.item_id).where(Hit.project_id == c.pid, Hit.watch_id == watch)
    raw = set(await c.db.scalars(available(c.pid, "display")))
    approved = set(await c.db.scalars(available(c.pid, "comments")))
    return [
        dict(item_view(r, r.source in raw), discussion=r.source in approved and r.source in raw)
        for r in await c.db.scalars(q.order_by(Item.created.desc(), Item.id).offset(offset).limit(limit))
    ]


@router.get("/items/{key}/comments")
async def comments(key: str, c: Ctx, offset: int = Query(0, ge=0)):
    c.allow("lead", "agent", "analyst")
    item = await editable(c, key)
    require(item.source in set(await c.db.scalars(available(c.pid, "comments"))), "not_found", 404)
    rows = await c.db.scalars(select(ProjectFeedback).where(
        ProjectFeedback.project_id == c.pid, ProjectFeedback.item_id == key)
        .order_by(ProjectFeedback.risk.desc(), ProjectFeedback.likes.desc().nulls_last(), ProjectFeedback.id)
        .offset(offset).limit(51))
    items = [public(v, "body", "sentiment", "topic", "risk", "published", "likes", "parent_id") for v in rows]
    return {"items": items[:50], "more": len(items) > 50}


class Correction(PrivateInput):
    risk: int = Field(ge=0, le=3)
    sentiment: Literal["negative", "positive", "neutral"]
    topic: Literal["product", "service", "safety", "price", "other"]
    reason: str = Field(min_length=1, max_length=200)


async def editable(c, key):
    row = await c.get(Item, key)
    require(
        await c.db.scalar(select(Item.id).where(*visible(c.pid, "display"), Item.id == key)), "not_found", 404
    )
    return row


@router.post("/items/{key}/review")
async def review(key: str, data: Correction, c: Ctx):
    c.allow("lead", "analyst")
    item = await editable(c, key)
    c.audit("item.review", key, prior=[item.risk, item.sentiment, item.topic], **data.model_dump())
    item.manual = True
    item.risk, item.sentiment, item.topic = data.risk, data.sentiment, data.topic
    item.analysis = {**item.analysis, "method": "manual"}
    await route_item(c.db, c.project, item)
    await c.db.commit()
    return item_view(item, True)


@router.post("/items/{key}/reanalyze")
async def reanalyze(key: str, c: Ctx, confirm: bool = False):
    c.allow("lead", "analyst")
    item = await editable(c, key)
    require(not item.manual, "manual_locked", 409)
    if not confirm:
        return {"characters": min(len(item.body), 5000), "calls": 1, "notify": False}
    job = await enqueue(
        c.db, c.pid, "analysis", "recheck:" + uid(), key, {"revision": item.revision, "silent": True}
    )
    c.audit("item.reanalyze", key, job=job.id)
    await c.db.commit()
    return {"id": job.id}


class Regroup(PrivateInput):
    target: str | None = None
    reason: str = Field(min_length=1, max_length=200)


@router.post("/items/{key}/group")
async def regroup(key: str, data: Regroup, c: Ctx):
    c.allow("lead")
    item = await editable(c, key)
    target = await editable(c, data.target) if data.target else None
    old = item.event
    item.event = target.event if target else uid()
    require(old != item.event, "same_event", 409)
    remaining = await c.db.scalar(select(Item.id).where(Item.project_id == c.pid, Item.event == old))
    for row in await c.db.scalars(
        select(Incident).where(Incident.project_id == c.pid, Incident.event == old, Incident.active == 1)
    ):
        other = await c.db.scalar(
            select(Incident).where(
                Incident.project_id == c.pid,
                Incident.event == item.event,
                Incident.active == 1,
                Incident.team == row.team,
            )
        )
        if other:
            other.deadline = min(other.deadline, row.deadline)
            other.follow_due = min(other.follow_due, row.follow_due)
            other.remind = min(other.remind, row.remind)
            other.version += 1
            if not remaining:
                require(not row.owner, "finish_active_case", 409)
                row.status, row.closed, row.active, row.outcome = "closed", now(), None, "merged"
        elif not remaining:
            row.event = item.event
        row.version += 1
        c.audit("case.group", row.id, event=item.event, old=old, reason=data.reason)
    await route_item(c.db, c.project, item, silent=True)
    c.audit("item.group", key, old=old, event=item.event, reason=data.reason)
    await c.db.commit()
    return {"event": item.event}


async def erase(db, pid, item, permanent):
    if permanent:
        db.add(Tombstone(project_id=pid, key=fingerprint([item.source, item.external_id])))
    await db.execute(delete(ProjectFeedback).where(ProjectFeedback.project_id == pid, ProjectFeedback.item_id == item.id))
    await db.execute(delete(Hit).where(Hit.project_id == pid, Hit.item_id == item.id))
    await db.execute(
        update(Job)
        .where(Job.project_id == pid, Job.ref == item.id, Job.state == "queued")
        .values(state="held")
    )
    await db.delete(item)
    await invalidate(db, pid)


@router.delete("/items/{key}")
async def remove_item(key: str, c: Ctx):
    c.allow("admin", "lead", inactive=True)
    item = await c.get(Item, key)
    await erase(c.db, c.pid, item, True)
    c.audit("item.erase", key)
    await c.db.commit()
    return {"deleted": key}
