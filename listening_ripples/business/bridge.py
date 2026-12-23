"""Opt-in collaboration on existing personal monitors. No transfer of credentials or ownership."""

from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import func, select

from listening_ripples.models.monitoring import Alert, Mention, Monitor
from listening_ripples.models.users import User
from listening_ripples.monitoring.api import lock_idle
from listening_ripples.monitoring.preferences import (
    DB,
    Owner,
    PrivateInput,
    PrivateRoute,
)
from listening_ripples.monitoring.schemas import Post

from .cases import available
from .core import audit, bind, live, privileged, project_lock, require
from .ingest import Spec, ingest
from .models import (
    Hit,
    Incident,
    Item,
    Job,
    Member,
    MonitorLink,
    Permit,
    Project,
    Watch,
    now,
    uid,
)

router = APIRouter(prefix="/monitors", route_class=PrivateRoute, tags=["collaboration"])


class Link(PrivateInput):
    project_id: str
    team: str = Field(min_length=1, max_length=40, default="值班组")


async def connection(db, owner, mid):
    return await db.scalar(
        select(MonitorLink).where(MonitorLink.monitor_id == mid, MonitorLink.owner_id == owner)
    )


async def permitted(db, pid, owner):
    return await db.scalar(
        select(Member.id)
        .join(User, User.id == Member.user_id)
        .where(
            Member.project_id == pid,
            Member.user_id == owner,
            Member.role.in_(["lead", "admin"]),
            User.is_active.is_(True),
        )
    )


def spec(m, team):
    return {
        **Spec(
            keyword=m.keyword,
            team=team,
            sources=m.sources,
            exact_match=m.exact_match,
            locale=m.locale,
            interval_minutes=m.interval_minutes,
            threshold=m.threshold,
            enabled=False,
        ).model_dump(),
        "linked": True,
    }


@router.put("/{mid}/team")
async def connect(mid: int, data: Link, db: DB, user: Owner):
    m = await lock_idle(db, user.id, mid)
    require(not m.demo, "immutable", 409)
    require(not await connection(db, user.id, mid), "already_linked", 409)
    await privileged(db, user.id)
    require(await permitted(db, data.project_id, user.id), "not_found", 404)
    p = await project_lock(db, data.project_id)
    require(live(p) and await permitted(db, p.id, user.id), "project_paused", 409)
    approved = set(await db.scalars(available(p.id, "ingest")))
    require(set(m.sources) <= approved, "source_not_approved", 409)
    # A re-link uses the same project watch so history stays associated and quota is not consumed twice.
    from .core import fingerprint

    watch_id = fingerprint(["linked", p.id, mid, user.id])[:32]
    w = await db.get(Watch, watch_id)
    if w is None:
        total = await db.scalar(select(func.count(Watch.id)).where(Watch.project_id == p.id))
        require(total < p.contract.get("watches", 5), "watch_limit", 429)
        w = Watch(id=watch_id, project_id=p.id, enabled=False, due=now(), spec=spec(m, data.team))
        db.add(w)
    else:
        w.spec = spec(m, data.team)
        w.version += 1
    await db.flush()
    link = MonitorLink(
        id=uid(), project_id=p.id, watch_id=w.id, monitor_id=mid, owner_id=user.id, state="ready"
    )
    db.add(link)
    audit(db, p.id, user.id, "monitor.link", w.id, team=data.team)
    await db.commit()
    return {"linked": True}


async def detach(db, owner, mid):
    link = await connection(db, owner, mid)
    if link:
        await project_lock(db, link.project_id)
        audit(db, link.project_id, owner, "monitor.unlink", link.watch_id)
        await db.delete(link)
        await db.flush()


@router.delete("/{mid}/team", status_code=204)
async def unlink(mid: int, db: DB, user: Owner):
    await lock_idle(db, user.id, mid)
    await detach(db, user.id, mid)
    await db.commit()


async def queue_linked(db, m, mentions):
    link = await connection(db, m.owner_id, m.id)
    if link:
        p = await db.get(Project, link.project_id)
        if not p or not live(p) or not await permitted(db, link.project_id, m.owner_id):
            link.state = "blocked"
            return
        await bind(db, link.project_id)
        approvals = await approval_ids(db, p.id, {item.source for item in mentions})
        if not approvals:
            link.state = "blocked"
            return
        db.add(sync_job(link, mentions, approvals))
        link.state = "pending"


async def approval_ids(db, pid, sources):
    policies = await db.scalars(
        select(Permit).where(
            Permit.project_id == pid,
            Permit.source.in_(sources),
            Permit.approver.is_not(None),
            Permit.expires > now(),
            Permit.policy["ingest"].as_boolean().is_(True),
        )
    )
    approvals = {g.source: g.policy["approval_id"] for g in policies}
    return approvals if set(approvals) == sources else {}


def sync_job(link, mentions, approvals):
    return Job(
        project_id=link.project_id,
        kind="sync",
        ref=link.id,
        key="sync:" + uid(),
        payload={"mentions": [x.id for x in mentions], "approvals": approvals},
    )


async def share(db, p, link, ids):
    require(await permitted(db, p.id, link.owner_id), "project_access_revoked")
    w = await db.scalar(select(Watch).where(Watch.id == link.watch_id, Watch.project_id == p.id))
    m = await db.scalar(
        select(Monitor).where(Monitor.owner_id == link.owner_id, Monitor.id == link.monitor_id, ~Monitor.demo)
    )
    require(w and m, "not_found", 404)
    latest = spec(m, w.spec["team"])
    if w.spec != latest:
        w.spec = latest
        w.version += 1
    posts = []
    for item in await db.scalars(
        select(Mention).where(Mention.monitor_id == m.id, Mention.id.in_(ids), Mention.relevant(), Mention.origin != "demo")
    ):
        posts.append(
            Post(
                source=item.source,
                external_id=item.external_id,
                text=item.text,
                url=item.url,
                published_at=item.published_at,
            )
        )
    require(len(posts) == len(ids), "source_removed", 409)
    grants = {g.source: g for g in await db.scalars(select(Permit).where(Permit.project_id == p.id))}
    result = await ingest(db, p, w, posts, grants, "import", linked=True)
    audit(db, p.id, link.owner_id, "monitor.share", w.id, **result)
    link.state = "synced"
    return result


async def synchronize(db, p, j, token):
    link = await db.scalar(select(MonitorLink).where(MonitorLink.project_id == p.id, MonitorLink.id == j.ref))
    if not link:
        return "held"
    from fastapi import HTTPException

    try:
        async with db.begin_nested():
            approvals = j.payload["approvals"]
            require(
                approvals and await approval_ids(db, p.id, set(approvals)) == approvals, "approval_changed"
            )
            j.result = await share(db, p, link, j.payload["mentions"])
    except HTTPException as exc:
        link.state = "blocked"
        j.result = {"status": exc.detail}
        return "held"
    return "done"


@router.post("/{mid}/team/alerts/{aid}")
async def submit(mid: int, aid: int, db: DB, user: Owner):
    await lock_idle(db, user.id, mid)
    link = await connection(db, user.id, mid)
    require(link, "not_found", 404)
    await privileged(db, user.id)
    p = await project_lock(db, link.project_id)
    require(live(p), "project_paused", 409)
    item = await db.scalar(select(Mention.id).join(Alert).where(Mention.monitor_id == mid, Mention.relevant(), Alert.id == aid))
    require(item, "not_found", 404)
    result = await share(db, p, link, [item])
    await db.commit()
    return result


async def annotate(db, owner, mid, result):
    link = await connection(db, owner, mid)
    if not link:
        return
    meta = {"project_id": link.project_id, "cases": {}, "states": {}, "state": "已暂停", "name": "团队协作"}
    result["team"] = meta
    p = await db.get(Project, link.project_id)
    if not live(p) or not await permitted(db, p.id, owner):
        return
    await bind(db, p.id)
    meta["name"] = p.name
    meta["state"] = {
        "pending": "等待同步",
        "ready": "已关联",
        "blocked": "授权或额度受限",
        "synced": "已同步",
    }[link.state]
    ids = [x["alert_id"] for x in result["items"] if x["alert_id"]]
    if not ids:
        return
    watch = await db.get(Watch, link.watch_id)
    q = (
        select(Alert.id, Incident)
        .select_from(Alert)
        .join(Mention, Alert.mention_id == Mention.id)
        .join(Item, (Item.external_id == Mention.external_id) & (Item.source == Mention.source))
        .join(Hit, Hit.item_id == Item.id)
        .join(Incident, Incident.event == Item.event)
        .where(
            Alert.id.in_(ids),
            Mention.monitor_id == mid,
            Item.project_id == p.id,
            Item.expires > now(),
            Item.source.in_(available(p.id)),
            Hit.project_id == p.id,
            Hit.watch_id == link.watch_id,
            Incident.project_id == p.id,
            Incident.team == watch.spec["team"],
        )
        .order_by(Incident.started)
    )
    for aid, row in await db.execute(q):
        meta["cases"][aid] = row.id
        meta["states"][aid] = {"open": "待认领", "working": "处理中", "review": "待复核", "closed": "已结案"}[
            row.status
        ]
