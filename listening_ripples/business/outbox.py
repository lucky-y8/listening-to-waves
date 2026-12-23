"""Destination authorization and delivery. Payloads never contain raw posts or secrets."""

from typing import Literal

from fastapi import APIRouter, Query
from pydantic import Field, ValidationError
from sqlalchemy import func, select, update

from listening_ripples.config import settings
from listening_ripples.monitoring.delivery import CREDENTIALS, Provider
from listening_ripples.monitoring.preferences import (
    PrivateInput,
    PrivateRoute,
    decrypt,
    encrypt,
)

from .admin import CLOCK
from .cases import visible
from .core import Ctx, enqueue, public, require, schedule_at
from .models import Audit, Destination, Incident, Item, Job, now, uid

router = APIRouter(prefix="/projects/{pid}", route_class=PrivateRoute)


class Channel(PrivateInput):
    name: str = Field(min_length=1, max_length=60)
    provider: Provider
    credentials: dict = Field(repr=False)
    mode: Literal["urgent", "backup", "digest"] = "urgent"
    minimum: int = Field(3, ge=0, le=3)
    team: str = Field("", max_length=40)
    always: bool = False
    at: str = Field("09:00", pattern=CLOCK)
    interval: int = Field(0, ge=0, le=1440)
    approval: str = Field(min_length=2, max_length=120)


def view(d):
    return public(
        d,
        "name",
        "provider",
        "version",
        "policy",
        "enabled",
        "approver",
        "author",
        "tested",
        "verified",
        "due",
    )


@router.get("/destinations")
async def destinations(c: Ctx):
    c.allow("admin", "lead", "auditor", inactive=True)
    return [view(d) for d in await c.db.scalars(select(Destination).where(Destination.project_id == c.pid))]


def next_slot(p, d, stamp):
    interval = d.policy["interval"]
    return stamp + interval * 60 if interval else schedule_at(p, stamp, d.policy["at"], next_day=True)


async def hold(c, key):
    active = await c.db.scalar(
        select(Job.id).where(
            Job.project_id == c.pid, Job.ref == key, Job.state == "running", Job.lease > now()
        )
    )
    require(not active, "busy", 409)
    await c.db.execute(
        update(Job).where(Job.project_id == c.pid, Job.ref == key, Job.state == "queued").values(state="held")
    )


@router.post("/destinations")
@router.put("/destinations/{key}")
async def save(data: Channel, c: Ctx, key: str | None = None):
    c.allow("admin")
    try:
        creds = CREDENTIALS[data.provider].model_validate(data.credentials).model_dump(exclude_none=True)
    except ValidationError:
        require(False, "invalid_destination", 422)
    require(data.provider != "ntfy" or creds.get("token"), "private_topic_required", 422)
    require(not data.interval or data.interval >= 15, "invalid_interval", 422)
    require(not (data.mode == "digest" and data.team), "digest_project_only", 422)
    if key:
        d = await c.get(Destination, key)
        await hold(c, key)
        d.version += 1
    else:
        d = Destination(id=uid(), project_id=c.pid, version=1)
        c.db.add(d)
    d.name, d.provider, d.author = data.name, data.provider, c.actor
    d.approver = d.verified = d.tested = None
    d.enabled = False
    d.policy = data.model_dump(exclude={"name", "provider", "credentials"})
    d.credentials = encrypt(c.pid, d.id, creds)
    d.due = next_slot(c.project, d, now())
    c.audit("target.save", d.id, version=d.version, provider=d.provider, policy=d.policy)
    await c.db.commit()
    return view(d)


@router.post("/destinations/{key}/{action}")
async def authorize(key: str, action: Literal["approve", "test", "verify", "disable"], c: Ctx):
    c.allow("admin", "lead", inactive=action == "disable")
    d = await c.get(Destination, key)
    response = None
    if action == "disable":
        await hold(c, key)
        d.enabled, d.credentials, d.verified, d.approver = False, None, None, None
        d.version += 1
    else:
        require(d.credentials, "invalid_destination", 422)
        if action == "approve":
            require(c.actor != d.author, "independent_review")
            d.approver = c.actor
        elif action == "test":
            require(d.approver, "approval_required")
            require(not d.tested or d.tested + 60 <= now(), "test_cooldown", 429)
            d.tested = now()
            j = await enqueue(c.db, c.pid, "test", "test:" + uid(), d.id, {"version": d.version})
            response = {"id": j.id, "state": j.state}
        else:
            require(c.actor == d.approver, "independent_review")
            ok = await c.db.scalar(
                select(Job.id).where(
                    Job.project_id == c.pid,
                    Job.ref == d.id,
                    Job.kind == "test",
                    Job.state == "sent",
                    Job.payload["version"].as_integer() == d.version,
                )
            )
            require(ok, "test_required", 409)
            d.enabled, d.verified = True, now()
            d.due = next_slot(c.project, d, now())
    c.audit("target." + action, key, version=d.version)
    await c.db.commit()
    return response or view(d)


def job_view(j):
    return public(j, "kind", "state", "ref", "due", "attempt", "result")


@router.get("/jobs")
async def jobs(c: Ctx, kind: str = "", limit: int = Query(100, ge=1, le=200)):
    c.allow("lead", "admin", "auditor", inactive=True)
    q = select(Job).where(Job.project_id == c.pid)
    if kind:
        q = q.where(Job.kind == kind)
    return [job_view(j) for j in await c.db.scalars(q.order_by(Job.created.desc(), Job.id).limit(limit))]


@router.get("/jobs/{key}")
async def inspect(key: str, c: Ctx):
    c.allow("lead", "admin", "auditor", inactive=True)
    j = await c.get(Job, key)
    return job_view(j) | {
        "attempts": [
            public(a, "verb", "detail")
            for a in await c.db.scalars(
                select(Audit).where(Audit.project_id == c.pid, Audit.ref == key).order_by(Audit.created)
            )
        ]
    }


@router.post("/jobs/{key}/retry")
async def replay(key: str, c: Ctx):
    c.allow("lead", "admin")
    job = await c.get(Job, key)
    require(
        job.state in ("unknown", "failed") and job.kind in ("notify", "digest", "test"), "invalid_state", 409
    )
    d = await c.get(Destination, job.ref)
    require(d.approver and job.payload["version"] == d.version, "changed_target", 409)
    job.state, job.due = "queued", now()
    c.audit("delivery.replay", key, previous=job.result)
    await c.db.commit()
    return job_view(job)


async def message(db, p, j):
    d = await db.scalar(select(Destination).where(Destination.id == j.ref, Destination.project_id == p.id))
    a = j.payload
    if not d or not d.approver or not d.credentials or d.version != a["version"]:
        return None
    base = str(settings.PUBLIC_APP_URL).rstrip("/") + "/#team/" + p.id
    title = "倾听波澜"
    if j.kind == "test":
        body = "渠道验证，请在项目内确认收到此消息。"
    elif not d.enabled or not d.verified:
        return None
    elif j.kind == "digest":
        count = await db.scalar(
            select(func.count(Item.id)).where(
                *visible(p.id, "notify"),
                ~Item.historical,
                Item.created >= a["start"],
                Item.created < a["end"],
                (Item.risk >= d.policy["minimum"]) | (Item.discussion_risk >= d.policy["minimum"]),
            )
        )
        if not count:
            return None
        body = f"本期新增 {count} 条符合通知条件的内容。请登录查看。\n{base}"
    else:
        case = await db.scalar(select(Incident).where(Incident.project_id == p.id, Incident.id == a["case"]))
        if not case or not case.active or case.cycle != a["cycle"]:
            return None
        if (a["phase"] in ("reminder", "timeout") and case.owner) or (
            a["phase"] == "follow" and case.updated
        ):
            return None
        if case.kind == "risk" and not await db.scalar(
            select(Item.id).where(*visible(p.id, "notify"), Item.event == case.event, (Item.risk >= a["risk"]) | (Item.discussion_risk >= a["risk"]))
        ):
            return None
        phase = {
            "open": "待核实",
            "upgrade": "风险升级",
            "timeout": "认领超时",
            "reminder": "即将超时",
            "follow": "进展超时",
            "reopen": "重新打开",
        }.get(a["phase"], "待处理")
        body = f"L{case.risk} · {phase} · {case.id[:8]}\n{base}/{case.id}"
    return d.provider, decrypt(p.id, d.id, d.credentials), title, body
