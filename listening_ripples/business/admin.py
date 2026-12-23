"""Directory, invitation acceptance and contract management."""

import asyncio
import secrets
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter
from pydantic import EmailStr, Field, model_validator
from sqlalchemy import delete, func, select, update

from listening_ripples.config import settings
from listening_ripples.models.users import User
from listening_ripples.monitoring.preferences import (
    DB,
    Owner,
    PrivateInput,
    PrivateRoute,
)
from listening_ripples.users.schemas import UserCreate
from listening_ripples.users.security import get_password_hash

from .core import (
    Ctx,
    audit,
    bind,
    fingerprint,
    live,
    period,
    privileged,
    project_lock,
    public,
    require,
    usage,
)
from .identity import revoke
from .models import (
    Audit,
    Destination,
    Incident,
    Invitation,
    Job,
    Member,
    MonitorLink,
    Permit,
    Project,
    Report,
    Security,
    Statement,
    Tenant,
    Usage,
    Watch,
    now,
    uid,
)

router = APIRouter(route_class=PrivateRoute)
Role = Literal["admin", "lead", "agent", "analyst", "viewer", "auditor"]
CLOCK = r"^(?:[01]\d|2[0-3]):[0-5]\d$"


class Workspace(PrivateInput):
    tenant_id: str | None = None
    company: str = Field(default="我的企业", min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=64)
    timezone: str = Field(default="Asia/Shanghai", max_length=64)


@router.get("/projects")
async def projects(db: DB, user: Owner):
    rows = await db.execute(
        select(Project, Member.role, Tenant)
        .join(Member, Member.project_id == Project.id)
        .join(Tenant, Tenant.id == Project.tenant_id)
        .where(Member.user_id == user.id)
        .order_by(Project.created)
    )
    security = await db.get(Security, user.id)
    return {
        "user": user.id,
        "mfa": bool(security and security.otp),
        "can_create": settings.ENVIRONMENT == "local" or user.id in settings.ADMIN_USER_IDS,
        "projects": [
            {
                "id": p.id,
                "name": p.name,
                "company": t.name,
                "tenant_id": t.id,
                "timezone": p.timezone,
                "role": role,
                "active": live(p),
                "owner": t.owner == user.id,
            }
            for p, role, t in rows
        ],
    }


@router.post("/projects", status_code=201)
async def create(data: Workspace, db: DB, user: Owner):
    await privileged(db, user.id)
    try:
        ZoneInfo(data.timezone)
    except (ValueError, ZoneInfoNotFoundError):
        require(False, "invalid_timezone", 422)
    if data.tenant_id:
        t = await db.get(Tenant, data.tenant_id, with_for_update=True)
        require(t and t.owner == user.id, "not_found", 404)
    else:
        require(settings.ENVIRONMENT == "local" or user.id in settings.ADMIN_USER_IDS)
        t = Tenant(id=uid(), name=data.company, owner=user.id)
        db.add(t)
        await db.flush()
    require(
        not await db.scalar(select(Project.id).where(Project.tenant_id == t.id, Project.name == data.name)),
        "duplicate_name",
        409,
    )
    p = Project(
        id=uid(),
        tenant_id=t.id,
        name=data.name,
        timezone=data.timezone,
        active=settings.ENVIRONMENT == "local",
    )
    db.add(p)
    await db.flush()
    await bind(db, p.id)
    db.add(Member(project_id=p.id, user_id=user.id, role="admin"))
    audit(db, p.id, user.id, "project.create", p.id)
    await db.commit()
    return public(p, "name", "tenant_id")


class Invite(PrivateInput):
    email: EmailStr
    role: Role


class Accept(PrivateInput):
    code: str = Field(min_length=32, max_length=128)


class Signup(Accept, UserCreate):
    pass


async def seats(db, p):
    count = await db.scalar(select(func.count(Member.id)).where(Member.project_id == p.id))
    require(count < p.contract.get("seats", 5), "seat_limit", 409)


@router.post("/projects/{pid}/invitations")
async def invite(data: Invite, c: Ctx):
    c.allow("admin")
    await seats(c.db, c.project)
    code = secrets.token_urlsafe(32)
    await c.db.execute(
        delete(Invitation).where(Invitation.project_id == c.pid, Invitation.email == data.email)
    )
    row = Invitation(
        id=uid(),
        project_id=c.pid,
        email=data.email,
        role=data.role,
        by=c.actor,
        expires=now() + 86400,
        digest=fingerprint(code),
    )
    c.db.add(row)
    c.audit("invite.issue", row.id, role=data.role)
    await c.db.commit()
    return {"code": code, "expires": row.expires}


async def join(db, code, email, user_id):
    key = fingerprint(code)
    pid = await db.scalar(select(Invitation.project_id).where(Invitation.digest == key))
    require(pid, "invitation_invalid", 404)
    p = await project_lock(db, pid)
    require(live(p), "project_paused", 409)
    row = await db.scalar(
        delete(Invitation)
        .where(Invitation.digest == key, Invitation.email == email, Invitation.expires > now())
        .returning(Invitation)
    )
    require(row, "invitation_invalid", 404)
    await seats(db, p)
    require(
        not await db.scalar(select(Member.id).where(Member.project_id == pid, Member.user_id == user_id)),
        "already_joined",
        409,
    )
    db.add(Member(project_id=pid, user_id=user_id, role=row.role))
    audit(db, pid, user_id, "invite.accept", row.id, role=row.role)
    await db.commit()
    return {"id": pid}


@router.post("/invitations/accept")
async def accept(data: Accept, db: DB, user: Owner):
    return await join(db, data.code, user.email, user.id)


@router.post("/invitations/signup")
async def signup(data: Signup, db: DB):
    require(
        await db.scalar(
            select(Invitation.id).where(
                Invitation.digest == fingerprint(data.code),
                Invitation.email == data.email,
                Invitation.expires > now(),
            )
        ),
        "invitation_invalid",
        404,
    )
    require(not await db.scalar(select(User.id).where(User.email == data.email)), "existing_account", 409)
    user = User(email=data.email, hashed_password=await asyncio.to_thread(get_password_hash, data.password))
    db.add(user)
    await db.flush()
    return await join(db, data.code, user.email, user.id)


@router.get("/projects/{pid}/members")
async def members(c: Ctx):
    c.allow("admin", "lead", "agent", "analyst", inactive=True)
    rows = await c.db.execute(
        select(User, Member.role).join(Member, Member.user_id == User.id).where(Member.project_id == c.pid)
    )
    return [{"id": u.id, "name": u.name or u.email, "role": role, "active": u.is_active} for u, role in rows]


@router.delete("/projects/{pid}/members/{user_id}")
async def remove(user_id: int, c: Ctx):
    c.allow("admin", inactive=True)
    require(user_id != c.actor, "self_removal", 409)
    member = await c.db.scalar(select(Member).where(Member.project_id == c.pid, Member.user_id == user_id))
    require(member, "not_found", 404)
    require(user_id != (await c.db.get(Tenant, c.project.tenant_id)).owner, "transfer_required", 409)
    await c.db.delete(member)
    await revoke(c.db, user_id)
    await c.db.execute(
        delete(MonitorLink).where(MonitorLink.project_id == c.pid, MonitorLink.owner_id == user_id)
    )
    await c.db.execute(
        delete(Report).where(
            Report.project_id == c.pid,
            (Report.author == user_id) | (Report.approver == user_id) | (Report.author.is_(None)),
        )
    )
    await c.db.execute(delete(Invitation).where(Invitation.project_id == c.pid, Invitation.by == user_id))
    for case in await c.db.scalars(
        select(Incident).where(
            Incident.project_id == c.pid,
            Incident.active == 1,
            (Incident.owner == user_id) | (Incident.nominee == user_id),
        )
    ):
        if case.owner == user_id:
            case.owner, case.status = None, "open"
        case.nominee = None
        case.version += 1
        c.audit("assignment.revoked", case.id, former=user_id)
    for model in (Destination, Permit):
        await c.db.execute(
            update(model)
            .where(model.project_id == c.pid, (model.author == user_id) | (model.approver == user_id))
            .values(approver=None)
        )
    await c.db.execute(
        update(Destination)
        .where(Destination.project_id == c.pid, Destination.approver.is_(None))
        .values(enabled=False, verified=None, version=Destination.version + 1)
    )
    c.audit("member.remove", str(user_id))
    await c.db.commit()
    return {"removed": user_id}


class Calendar(PrivateInput):
    start: str = Field("00:00", pattern=CLOCK)
    end: str = Field("00:00", pattern=CLOCK)
    days: list[int] = Field(default=[1, 2, 3, 4, 5, 6, 7], min_length=1, max_length=7)

    @model_validator(mode="after")
    def check(self):
        if self.start > self.end or any(d not in range(1, 8) for d in self.days):
            raise ValueError("invalid_calendar")
        if self.start != self.end:

            def minutes(s):
                return int(s[:2]) * 60 + int(s[3:])

            if minutes(self.end) - minutes(self.start) < 60:
                raise ValueError("short_shift")
        return self


class Contract(PrivateInput):
    plan: str = Field("自定义", min_length=1, max_length=48)
    comments: int = Field(10000, ge=0, le=10000000)
    requests_rate: int | None = Field(None, ge=0, le=100000000)
    models_rate: int | None = Field(None, ge=0, le=100000000)
    comments_rate: int | None = Field(None, ge=0, le=100000000)
    order: str = Field(min_length=1, max_length=80)
    seats: int = Field(5, ge=1, le=5000)
    watches: int = Field(5, ge=1, le=1000)
    items: int = Field(10000, ge=1, le=10000000)
    models: int = Field(0, ge=0, le=10000000)
    requests: int = Field(10000, ge=0, le=10000000)
    fee_cents: int = Field(0, ge=0, le=100000000)
    until: int = Field(gt=0, le=2147483647)
    active: bool = True


@router.put("/projects/{pid}/calendar")
async def change_calendar(data: Calendar, c: Ctx):
    c.allow("admin", "lead")
    c.project.calendar = data.model_dump()
    c.audit("calendar.change", c.pid, policy=c.project.calendar)
    await c.db.commit()
    return c.project.calendar


@router.put("/projects/{pid}/contract")
async def contract(data: Contract, c: Ctx):
    c.allow("admin", inactive=True)
    require(settings.ENVIRONMENT == "local" or c.actor in settings.ADMIN_USER_IDS)
    require(not data.active or data.until > now(), "expired", 422)
    if not data.active or (c.project.contract and not live(c.project)):
        await suspend(c.db, c.pid)
    c.project.contract = data.model_dump(exclude={"active"})
    c.project.active = data.active
    c.audit("contract.change", c.pid, contract=data.model_dump())
    await c.db.commit()
    return c.project.contract


async def suspend(db, pid):
    await db.execute(delete(Report).where(Report.project_id == pid))
    await db.execute(update(Watch).where(Watch.project_id == pid).values(enabled=False))
    await db.execute(
        update(Destination)
        .where(Destination.project_id == pid)
        .values(
            enabled=False, verified=None, approver=None, credentials=None, version=Destination.version + 1
        )
    )
    await db.execute(update(Permit).where(Permit.project_id == pid).values(approver=None, credentials=None))
    await db.execute(update(Job).where(Job.project_id == pid, Job.state == "queued").values(state="held"))
    await db.execute(delete(Invitation).where(Invitation.project_id == pid))


async def costs(db, p, month):
    # Record the rate at the time of each reservation. Repricing a contract
    # cannot retroactively price old units, including legacy unpriced calls.
    from sqlalchemy import BigInteger, cast
    rows = await db.execute(select(Usage.kind, Usage.unit_cost, func.sum(cast(Usage.amount, BigInteger)))
                            .where(Usage.project_id == p.id, Usage.period == month,
                                   Usage.kind.in_(["requests", "models", "comments"]))
                            .group_by(Usage.kind, Usage.unit_cost))
    total, missing = {}, {}
    for kind, rate, amount in rows:
        if rate is None:
            missing[kind] = int(amount)
        else:
            total[kind] = total.get(kind, 0) + int(amount) * rate
    return {"millifen": total, "unpriced": missing}


async def health(db, p):
    status = []
    stamp = now()
    watches = await db.scalars(select(Watch).where(Watch.project_id == p.id))
    for w in watches:
        if w.spec.get("linked"):
            continue
        for source in w.spec["sources"]:
            data = w.health.get(source, {})
            stale = w.enabled and w.due < stamp - 300
            status.append({"keyword": w.spec["keyword"], "source": source, "enabled": w.enabled,
                               "status": "overdue" if stale else data.get("status", "idle"),
                               "last_ok": data.get("last_ok"), "partial": data.get("partial", False),
                               "failures": data.get("failures", 0)})
    jobs = await db.execute(select(Job.state, func.count()).where(
        Job.project_id == p.id, Job.created >= stamp - 86400).group_by(Job.state))
    return {"sources": status, "jobs_24h": dict(jobs.all()), "scheduler": settings.SCHEDULER_ENABLED}


@router.get("/projects/{pid}/usage")
async def ledger(c: Ctx):
    c.allow("admin", "auditor", "lead", inactive=True)
    p = c.project
    totals = await usage(c.db, p)
    limits = {"plan": "自定义", "comments": 10000, "items": 10000, "requests": 10000, "models": 0, "seats": 5, "watches": 5, **p.contract}
    return {
        "contract": limits,
        "costs": await costs(c.db, p, period(p)),
        "health": await health(c.db, p),
        "active": live(p),
        "calendar": p.calendar,
        "period": period(p),
        "usage": totals,
        "warnings": [
            k for k in ("items", "requests", "models", "comments") if limits[k] and totals.get(k, 0) * 5 >= limits[k] * 4
        ],
    }


@router.post("/projects/{pid}/statements/{month}")
async def freeze(month: str, c: Ctx):
    c.allow("admin", inactive=True)
    import re

    require(
        re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month) and month < period(c.project), "invalid_month", 422
    )
    row = await c.db.scalar(select(Statement).where(Statement.project_id == c.pid, Statement.period == month))
    if not row:
        versions = (
            await c.db.scalars(
                select(Audit)
                .where(Audit.project_id == c.pid, Audit.verb == "contract.change")
                .order_by(Audit.created)
            )
        ).all()
        rates = [v.detail["contract"] for v in versions if period(c.project, v.created) <= month]
        row = Statement(
            project_id=c.pid,
            period=month,
            data={
                "usage": await usage(c.db, c.project, month),
                "costs": await costs(c.db, c.project, month),
                "contract": rates[-1] if rates else {},
                "rates": rates,
            },
        )
        c.db.add(row)
        c.audit("statement.freeze", month)
        await c.db.commit()
    return row.data


@router.get("/projects/{pid}/audit")
async def history(c: Ctx, ref: str = ""):
    c.allow("admin", "auditor", "lead", inactive=True)
    query = select(Audit).where(Audit.project_id == c.pid)
    if ref:
        query = query.where(Audit.ref == ref)
    return [
        public(r, "actor", "verb", "ref", "detail")
        for r in await c.db.scalars(query.order_by(Audit.created.desc(), Audit.id.desc()).limit(200))
    ]
