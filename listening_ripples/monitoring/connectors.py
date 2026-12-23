"""Optional per-monitor replacement for a platform's normal search adapter."""

from datetime import UTC, datetime
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import Field
from sqlalchemy import case, select, update

from listening_ripples.config import settings
from listening_ripples.models.monitoring import Connector, Feedback, Mention, Monitor

from . import sources
from .discussion import clear
from .engagement import counter_fields, exact_count
from .preferences import DB, Key, Owner, PrivateInput, PrivateRoute, decrypt, encrypt
from .schemas import Comment, Post, Source

router = APIRouter(prefix="/monitors", route_class=PrivateRoute)
STATUS_LOCK = ("denied", "quota", "suspended", "expired", "feed_changed", "config_key_invalid")


def month():
    return datetime.now(UTC).strftime("%Y-%m")


class Approval(PrivateInput):
    mode: Literal["partner", "keyword"]
    token: Key
    user_token: Key | None = None
    evidence: str = Field(min_length=2, max_length=160)
    days: int = Field(30, ge=1, le=365)
    quota: int = Field(1000, ge=1, le=10000000)
    expires: int = Field(gt=0, le=2147483647)


@router.get("/{mid}/connectors")
async def listing(mid: int, db: DB, user: Owner):
    from .service import now, owned

    monitor = await owned(db, user.id, mid)
    result = []
    for r in await db.scalars(select(Connector).where(Connector.monitor_id == mid)):
        if r.status == "removed":
            continue
        result.append(
            {
                "source": r.source,
                "mode": r.mode,
                "evidence": r.evidence,
                "days": r.days,
                "quota": r.quota,
                "used": r.used if r.period == month() else 0,
                "expires": r.expires,
                "status": "expired" if r.expires <= now() else r.status,
                "last_ok": r.last_ok,
                "checked": r.checked,
                "failures": r.failures,
            }
        )
    return {
        "auto_brief": monitor.auto_brief,
        "partner": settings.WAVES_FEED_URL.host if settings.WAVES_FEED_URL else None,
        "sources": monitor.sources,
        "connectors": result,
    }


@router.put("/{mid}/briefs")
async def schedule_briefs(mid: int, enabled: bool, db: DB, user: Owner):
    from .api import lock_idle

    m = await lock_idle(db, user.id, mid)
    if m.demo:
        raise HTTPException(409, "immutable")
    m.auto_brief = enabled
    if not enabled:
        await db.execute(
            update(Mention).where(Mention.monitor_id == mid).values(brief_due=None, briefing=None)
        )
    await db.commit()
    return {"auto_brief": enabled}


@router.put("/{mid}/connectors/{source}")
async def configure(mid: int, source: Source, data: Approval, db: DB, user: Owner):
    from .api import lock_idle
    from .service import now

    m = await lock_idle(db, user.id, mid)
    if (
        m.demo
        or source not in m.sources
        or data.expires <= now()
        or (data.mode == "keyword" and (source != "douyin" or not data.user_token))
        or (data.mode == "partner" and (data.user_token or not settings.WAVES_FEED_URL))
    ):
        raise HTTPException(422, "invalid_settings")
    r = await db.get(Connector, (mid, source))
    if not r:
        r = Connector(monitor_id=mid, source=source, period=month(), used=0)
        db.add(r)
    if r.period != month():
        r.period, r.used = month(), 0
    secret = {
        "token": data.token,
        "user": data.user_token,
        "endpoint": str(settings.WAVES_FEED_URL) if data.mode == "partner" else None,
    }
    r.credentials = encrypt(user.id, f"connector:{mid}:{source}", secret)
    r.mode, r.days, r.quota, r.evidence = data.mode, data.days, data.quota, data.evidence
    r.expires, r.status, r.failures, r.checked, r.last_ok = data.expires, "ready", 0, None, None
    ids = select(Mention.id).where(Mention.monitor_id == mid, Mention.source == source)
    for limit in (r.expires, Feedback.collected_at + r.days * 86400):
        await db.execute(
            update(Feedback)
            .where(Feedback.mention_id.in_(ids), Feedback.origin == "feed")
            .values(expires=case((Feedback.expires > limit, limit), else_=Feedback.expires))
        )
    await db.commit()
    return {"saved": True}


@router.delete("/{mid}/connectors/{source}", status_code=204)
async def remove(mid: int, source: Source, db: DB, user: Owner):
    from .api import lock_idle
    from .service import now

    await lock_idle(db, user.id, mid)
    row = await db.get(Connector, (mid, source))
    if not row:
        raise HTTPException(404, "not_found")
    row.status, row.credentials, row.evidence = "removed", None, ""
    ids = select(Feedback.mention_id).where(Feedback.origin == "feed")
    for item in await db.scalars(
        select(Mention).where(Mention.id.in_(ids), Mention.monitor_id == mid, Mention.source == source)
    ):
        await clear(db, item, now(), Feedback.origin == "feed")
    await db.commit()


async def keyword_posts(get, keyword):
    # These IDs belong to /video/search/, never to the existing device search.
    rows = await get("/video/search/", {"keyword": keyword, "cursor": 0, "count": 5}, True)
    posts = []
    for row in rows["list"][:5]:
        key = row["sec_item_id"]
        if not isinstance(key, str) or not key:
            raise ValueError()
        post = Post(
            source="douyin",
            external_id=key,
            author=row.get("nickname"),
            published_at=row.get("create_time"),
            url=row.get("share_url") or None,
            text=row["title"],
            **counter_fields(row),
        )
        params = {"sec_item_id": key, "count": 20, "cursor": 0}

        def adapt(c, parent=None):
            return Comment(
                external_id=str(c["comment_id"] or ""),
                parent_id=parent,
                text=c["content"],
                published_at=c.get("create_time"),
                likes=exact_count(c.get("digg_count")),
            )

        page = await get("/video/search/comment/list/", params)
        replies = 0
        for entry in page["list"][:20]:
            root = adapt(entry)
            post.comment_items.append(root)
            if replies < 2 and (exact_count(entry.get("reply_comment_total")) or 0) > 0:
                data = await get(
                    "/video/search/comment/reply/list/", {**params, "comment_id": root.external_id}
                )
                post.comment_items.extend(adapt(child, root.external_id) for child in data["list"][:20])
                replies += 1
        posts.append(post)
    return posts


async def pull(db, client, monitor, row):
    from .service import now

    if row.expires <= now() or row.status in STATUS_LOCK:
        raise sources.SourceError("expired" if row.expires <= now() else row.status)
    if row.period != month():
        row.used, row.period = 0, month()
    partial = False

    async def get(path, params, owner=False):
        nonlocal partial
        if row.expires <= now():
            raise sources.SourceError("expired")
        if row.used >= row.quota:
            raise sources.SourceError("budget_limit")
        # Reserve before I/O. A stale worker must never use the successor's budget.
        lease = await db.execute(
            update(Monitor)
            .where(
                Monitor.id == monitor.id,
                Monitor.lease_until == monitor.lease_until,
                Monitor.lease_until > now(),
            )
            .values(lease_until=monitor.lease_until)
        )
        if not lease.rowcount:
            raise HTTPException(409, "busy")
        row.used += 1
        row.checked = now()
        await db.commit()
        if path:
            url = sources.DOUYIN + path
            headers = {"access-token": secret["user" if owner else "token"]}
        else:
            url = secret["endpoint"]
            headers = {"Authorization": "Bearer " + secret["token"]}
        response = await client.get(url, headers=headers, params=params, timeout=6, follow_redirects=False)
        payload = sources.body(response)
        if path:
            obj = payload["data"]
            sources.checked(obj["error_code"])
            partial |= bool(obj.get("has_more"))
            return obj
        if payload.get("code") not in (None, 200, "200"):
            sources.checked(payload["code"])
        partial |= bool(payload.get("has_more"))
        return payload

    try:
        secret = decrypt(monitor.owner_id, f"connector:{monitor.id}:{row.source}", row.credentials)
        if row.mode == "keyword":
            posts = await keyword_posts(get, monitor.keyword)
            partial = True  # This bounded recent sample never promises exhaustive replies.
        else:
            if not settings.WAVES_FEED_URL or str(settings.WAVES_FEED_URL) != secret["endpoint"]:
                raise sources.SourceError("feed_changed")
            data = await get("", {"source": row.source, "keyword": monitor.keyword, "limit": 10})
            if not isinstance(data["items"], list) or len(data["items"]) > 10:
                raise ValueError()
            posts = [Post.model_validate(x) for x in data["items"]]
            if any(x.source != row.source for x in posts):
                raise ValueError()
        if row.expires <= now():
            raise sources.SourceError("expired")
    except HTTPException as exc:
        if exc.status_code != 503:
            raise
        status = "config_key_invalid"
    except sources.SourceError as exc:
        status = str(exc)
    except httpx.HTTPError:
        status = "network_error"
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError):
        status = "invalid_data"
    else:
        row.last_ok, row.status, row.failures = now(), "ok", 0
        await db.commit()
        return posts, partial
    row.failures += 1
    row.status = "suspended" if row.failures >= 3 and status not in (*STATUS_LOCK, "budget_limit") else status
    await db.commit()
    raise sources.SourceError(row.status)
