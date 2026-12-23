"""Shared authorization, transaction boundaries and accounting."""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, Request
from sqlalchemy import event, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from listening_ripples.config import settings
from listening_ripples.monitoring.preferences import DB, Owner

from .models import Audit, Job, Member, Project, Security, Usage, now


def require(test, message="forbidden", status=403):
    if not test:
        raise HTTPException(status, message)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def public(row, *keys):
    return {k: getattr(row, k) for k in ("id", "created", *keys)}


def audit(db, pid, actor, verb, ref, **detail):
    db.add(Audit(project_id=pid, actor=actor, verb=verb, ref=ref, detail=detail))


@event.listens_for(Session, "after_begin")
def set_context(session, transaction, connection):
    pid = session.info.get("project")
    if pid and connection.dialect.name == "postgresql":
        connection.execute(text("SELECT set_config('waves.project_id', :pid, true)"), {"pid": pid})


async def bind(db, pid):
    if db.in_transaction() and db.bind.dialect.name == "postgresql":
        await db.execute(text("SELECT set_config('waves.project_id', :pid, true)"), {"pid": pid})
    db.info["project"] = pid


async def project_lock(db, pid):
    await bind(db, pid)
    # A write also serializes modifications on SQLite, where FOR UPDATE is ignored.
    if db.bind.dialect.name == "sqlite":
        await db.execute(update(Project).where(Project.id == pid).values(active=Project.active))
    return await db.scalar(
        select(Project).where(Project.id == pid).with_for_update().execution_options(populate_existing=True)
    )


def live(p):
    return p.active and (p.contract.get("until") or 2**31) > now()


def zone(p):
    return ZoneInfo(p.timezone)


def period(p, ts=None):
    return datetime.fromtimestamp(now() if ts is None else ts, zone(p)).strftime("%Y-%m")


def schedule_at(p, stamp, at, *, next_day=False):
    local = datetime.fromtimestamp(stamp, zone(p))
    h, m = map(int, at.split(":"))
    slot = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if next_day and slot <= local:
        slot += timedelta(days=1)
    return int(slot.timestamp())


def duty(p, stamp, minutes):
    """Add staffed minutes. An empty calendar means 24/7."""
    cal = p.calendar
    if not cal or cal.get("start") == cal.get("end"):
        return stamp + minutes * 60
    remaining = minutes * 60
    cursor = stamp
    for _ in range(370):
        local = datetime.fromtimestamp(cursor, zone(p))
        end = schedule_at(p, cursor, cal["end"])
        if local.isoweekday() in cal["days"] and cursor < end:
            cursor = max(cursor, schedule_at(p, cursor, cal["start"]))
            if remaining <= end - cursor:
                return cursor + remaining
            remaining -= end - cursor
        cursor = int(
            (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        )
    raise HTTPException(422, "invalid_calendar")


async def usage(db, p, month=None):
    rows = await db.execute(
        select(Usage.kind, func.sum(Usage.amount))
        .where(Usage.project_id == p.id, Usage.period == (month or period(p)))
        .group_by(Usage.kind)
    )
    return dict(rows.all())


async def charge(db, p, kind, key, amount=1):
    if await db.scalar(
        select(Usage.id).where(Usage.project_id == p.id, Usage.kind == kind, Usage.key == key)
    ):
        return False
    rate = p.contract.get(kind + "_rate") if kind in ("models", "requests", "comments") else None
    db.add(Usage(project_id=p.id, period=period(p), key=key, kind=kind, amount=amount, unit_cost=rate))
    return True


async def enqueue(db, pid, kind, key, ref, payload=None, due=None):
    job = await db.scalar(select(Job).where(Job.project_id == pid, Job.key == key))
    if not job:
        job = Job(project_id=pid, kind=kind, key=key, ref=ref, payload=payload or {}, due=due or now())
        db.add(job)
        await db.flush()
    return job


@dataclass
class Context:
    db: AsyncSession
    project: Project
    actor: int | None
    role: str

    @property
    def pid(self):
        return self.project.id

    def allow(self, *roles, inactive=False):
        require(self.role in roles)
        require(inactive or live(self.project), "project_paused", 409)

    def audit(self, verb, ref, **data):
        audit(self.db, self.pid, self.actor, verb, ref, **data)

    async def get(self, model, key):
        row = await self.db.scalar(select(model).where(model.project_id == self.pid, model.id == key))
        require(row, "not_found", 404)
        return row


async def privileged(db, user_id):
    if settings.ENVIRONMENT != "local":
        sec = await db.get(Security, user_id)
        require(sec and sec.otp, "mfa_required")


async def context(pid: str, request: Request, db: DB, user: Owner):
    async def role():
        return await db.scalar(select(Member.role).where(Member.project_id == pid, Member.user_id == user.id))

    access = await role()
    require(access, "not_found", 404)
    if request.method == "GET":
        await bind(db, pid)
        project = await db.get(Project, pid)
    else:
        project = await project_lock(db, pid)
        access = await role()
        require(access, "not_found", 404)
    if access in ("admin", "lead"):
        await privileged(db, user.id)
    return Context(db, project, user.id, access)


Ctx = Annotated[Context, Depends(context)]
