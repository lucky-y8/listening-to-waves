"""Incidents are independent of read receipts, original content and delivery attempts."""

from typing import Literal

from fastapi import APIRouter, Header, Query
from pydantic import Field
from sqlalchemy import select

from listening_ripples.models.users import User
from listening_ripples.monitoring.preferences import PrivateInput, PrivateRoute

from .core import Ctx, audit, duty, enqueue, fingerprint, live, public, require
from .models import (
    Action,
    Audit,
    Destination,
    Hit,
    Incident,
    Item,
    Job,
    Member,
    Permit,
    now,
    uid,
)

router = APIRouter(prefix="/projects/{pid}", route_class=PrivateRoute)


def available(pid, permission=None):
    query = select(Permit.source).where(
        Permit.project_id == pid, Permit.approver.is_not(None), Permit.expires > now()
    )
    if permission:
        query = query.where(Permit.policy[permission].as_boolean().is_(True))
    return query


def visible(pid, permission=None):
    return (Item.project_id == pid, Item.expires > now(), Item.source.in_(available(pid, permission)))


def snapshot(row):
    return public(
        row,
        "kind",
        "team",
        "risk",
        "status",
        "owner",
        "nominee",
        "version",
        "event",
        "cycle",
        "started",
        "claimed",
        "updated",
        "closed",
        "remind",
        "deadline",
        "follow_due",
        "outcome",
    ) | {
        "overdue": (row.claimed or row.closed or now()) > row.deadline,
        "update_late": (row.updated or row.closed or now()) > row.follow_due,
    }


def item_view(row, raw):
    info = public(
        row,
        "source",
        "origin",
        "risk",
        "language",
        "sentiment",
        "topic",
        "published",
        "revision",
        "event",
        "historical",
        "manual",
        "expires",
    )
    if raw:
        info.update(text=row.body, url=row.url, analysis=row.analysis, discussion_risk=row.discussion_risk)
    return info


async def notify(db, p, case, phase, backup=False):
    if not live(p):
        return
    matched = False
    for dest in await db.scalars(
        select(Destination).where(
            Destination.project_id == p.id,
            Destination.enabled,
            Destination.verified.is_not(None),
            Destination.approver.is_not(None),
        )
    ):
        policy = dest.policy
        if policy["mode"] != ("backup" if backup else "urgent") or case.risk < policy["minimum"]:
            continue
        if policy["team"] and policy["team"] != case.team:
            continue
        matched = True
        key = f"notify:{case.id}:{case.cycle}:{phase}:{dest.id}:{dest.version}"
        due = now() if policy["always"] else duty(p, now(), 0)
        await enqueue(
            db,
            p.id,
            "notify",
            key,
            dest.id,
            {
                "version": dest.version,
                "case": case.id,
                "cycle": case.cycle,
                "phase": phase,
                "backup": backup,
                "risk": case.risk,
            },
            due=due,
        )
    if not matched and not backup and case.risk == 3:
        await notify(db, p, case, phase, backup=True)


def deadlines(p, row, stamp):
    urgent = row.risk == 3
    row.started = stamp
    row.remind = duty(p, stamp, 5 if urgent else 30)
    row.deadline = duty(p, stamp, 10 if urgent else 60)
    row.follow_due = duty(p, stamp, 30 if urgent else 240)


async def restart(db, p, row, actor):
    row.active, row.status, row.cycle = 1, "open", row.cycle + 1
    row.claimed = row.closed = row.updated = row.owner = row.nominee = row.outcome = None
    deadlines(p, row, now())
    await notify(db, p, row, "reopen")
    audit(db, p.id, actor, "case.reopen", row.id, cycle=row.cycle)


async def trigger(db, p, event, team, risk, *, kind="risk", evidence=None, silent=False):
    stamp = now()
    case = await db.scalar(
        select(Incident)
        .where(Incident.project_id == p.id, Incident.event == event, Incident.team == team)
        .order_by(Incident.active.desc().nulls_last(), Incident.started.desc())
        .limit(1)
    )
    if case and not case.active and case.closed + 86400 >= stamp and kind == "risk":
        if risk < 3 or silent:
            return case
        case.risk = 3
        case.version += 1
        await restart(db, p, case, None)
    elif not case or not case.active:
        previous = case.id if case else None
        case = Incident(
            id=uid(),
            project_id=p.id,
            team=team,
            event=event,
            kind=kind,
            risk=risk,
            status="open",
            active=1,
            cycle=1,
            version=1,
        )
        deadlines(p, case, stamp)
        db.add(case)
        await db.flush()
        audit(db, p.id, None, "case.create", case.id, previous=previous, risk=risk, deadline=case.deadline)
        if not silent:
            await notify(db, p, case, "open")
    elif risk > case.risk:
        case.risk = risk
        case.version += 1
        case.deadline = min(case.deadline, duty(p, stamp, 10))
        case.remind = min(case.remind, duty(p, stamp, 5))
        case.follow_due = min(case.follow_due, duty(p, stamp, 30))
        audit(db, p.id, None, "case.escalate", case.id, risk=risk)
        if not silent:
            await notify(db, p, case, "upgrade")
    if evidence:
        audit(db, p.id, None, "case.evidence", case.id, item=evidence)
    return case


async def escalate(db, p, stamp):
    query = select(Incident).where(
        Incident.project_id == p.id, Incident.active == 1, Incident.remind <= stamp
    )
    for row in await db.scalars(query):
        for phase, due, pending in (
            ("reminder", row.remind, not row.owner and stamp < row.deadline),
            ("timeout", row.deadline, not row.owner),
            ("follow", row.follow_due, not row.updated),
        ):
            if not pending or stamp < due:
                continue
            key = f"sla:{row.id}:{row.cycle}:{phase}"
            if not await db.scalar(select(Job.id).where(Job.project_id == p.id, Job.key == key)):
                db.add(Job(project_id=p.id, kind="sla", key=key, ref=row.id, state="done", due=due))
                audit(db, p.id, None, "case." + phase, row.id, due=due, cycle=row.cycle)
                await notify(db, p, row, phase, backup=True)


@router.get("/alerts")
async def alerts(
    c: Ctx,
    status: str = "",
    risk: int = 0,
    team: str = "",
    source: str = "",
    watch: str = "",
    sentiment: str = "",
    topic: str = "",
    language: str = "",
    owner: int = 0,
    since: int = 0,
    before: int = 0,
    cursor: str = "",
    limit: int = Query(50, ge=1, le=100),
):
    c.allow("lead", "agent", "analyst", "admin", inactive=True)
    q = select(Incident).where(Incident.project_id == c.pid, Incident.started >= since)
    if status == "mine":
        q = q.where(Incident.owner == c.actor, Incident.active == 1)
    elif status in ("overdue", "soon"):
        q = q.where(
            Incident.active == 1,
            Incident.owner.is_(None),
            Incident.deadline <= now() + (300 if status == "soon" else 0),
        )
        if status == "soon":
            q = q.where(Incident.deadline > now())
    elif status:
        q = q.where(Incident.status == status)
    else:
        q = q.where(Incident.active == 1)
    for key, value in ((Incident.risk, risk), (Incident.team, team), (Incident.owner, owner)):
        if value:
            q = q.where(key == value)
    if before:
        q = q.where(Incident.started < before)
    if source or watch or sentiment or topic or language:
        sub = select(Item.event).where(*visible(c.pid))
        if watch:
            sub = sub.join(Hit, Hit.item_id == Item.id).where(Hit.project_id == c.pid, Hit.watch_id == watch)
        for key, value in (
            (Item.source, source),
            (Item.language, language),
            (Item.sentiment, sentiment),
            (Item.topic, topic),
        ):
            if value:
                sub = sub.where(key == value)
        q = q.where(Incident.event.in_(sub))
    if cursor:
        last = await c.get(Incident, cursor)
        q = q.where(
            (Incident.deadline > last.deadline)
            | ((Incident.deadline == last.deadline) & (Incident.id > cursor))
        )
    rows = (await c.db.scalars(q.order_by(Incident.deadline, Incident.id).limit(limit + 1))).all()
    return {
        "rows": [snapshot(r) for r in rows[:limit]],
        "cursor": rows[limit - 1].id if len(rows) > limit else None,
        "as_of": now(),
    }


@router.get("/alerts/{aid}")
async def detail(aid: str, c: Ctx):
    c.allow("lead", "agent", "analyst", "admin", inactive=True)
    row = await c.get(Incident, aid)
    timeline = await c.db.scalars(
        select(Audit).where(Audit.project_id == c.pid, Audit.ref == aid).order_by(Audit.created, Audit.id)
    )
    allowed = set(await c.db.scalars(available(c.pid, "display"))) if live(c.project) else set()
    items = await c.db.scalars(select(Item).where(*visible(c.pid), Item.event == row.event).limit(100))
    return {
        **snapshot(row),
        "timeline": [public(a, "actor", "verb", "detail") for a in timeline],
        "items": [item_view(i, i.source in allowed and c.role != "admin") for i in items],
    }


class Decision(PrivateInput):
    action: Literal[
        "assign", "claim", "transfer", "accept", "update", "submit", "close", "return", "reopen", "read"
    ]
    note: str = Field("", max_length=600)
    target: int | None = None
    outcome: Literal["resolved", "false_positive", "merged"] | None = None
    evidence: str = Field("", max_length=80)


async def perform(c, row, data):
    a = data.action
    stamp = now()
    actor = c.actor
    c.allow("lead", "agent", inactive=True)
    if a == "read":
        c.audit("case.read", row.id)
        return
    if a in ("assign", "close", "return", "reopen"):
        c.allow("lead", inactive=True)
    if a in ("assign", "transfer"):
        eligible = await c.db.scalar(
            select(Member.id)
            .join(User, User.id == Member.user_id)
            .where(
                Member.project_id == c.pid,
                Member.user_id == data.target,
                Member.role.in_(["lead", "agent"]),
                User.is_active.is_(True),
            )
        )
        require(eligible and data.target != row.owner, "invalid_target", 422)
    if a in ("submit", "return", "close", "update", "transfer", "reopen"):
        require(data.note, "reason_required", 422)
    if a == "reopen":
        require(
            row.status == "closed"
            and not await c.db.scalar(
                select(Incident.id).where(
                    Incident.project_id == c.pid,
                    Incident.event == row.event,
                    Incident.team == row.team,
                    Incident.active == 1,
                )
            ),
            "invalid_state",
            409,
        )
        await restart(c.db, c.project, row, actor)
    elif a in ("assign", "claim"):
        require(row.status == "open", "invalid_state", 409)
        if a == "assign":
            row.nominee = data.target
        else:
            require(row.nominee in (None, actor) or c.role == "lead" or stamp >= row.deadline)
            row.status, row.owner, row.nominee = "working", actor, None
            row.claimed = row.claimed or stamp
    elif a in ("close", "return"):
        require(row.status == "review", "invalid_state", 409)
        if a == "close":
            require(row.risk < 3 or row.owner != actor, "independent_review")
            row.active, row.closed, row.status = None, stamp, "closed"
        else:
            row.status, row.outcome = "working", None
    else:
        require(row.status == "working", "invalid_state", 409)
        if a == "accept":
            require(row.nominee == actor)
            row.owner, row.nominee = actor, None
        else:
            require(actor == row.owner)
            if a == "transfer":
                row.nominee = data.target
            else:
                row.updated = row.updated or stamp
                if a == "submit":
                    require(data.outcome and data.evidence, "evidence_required", 422)
                    row.status, row.outcome, row.nominee = "review", data.outcome, None
    row.version += 1
    c.audit(
        "case." + a,
        row.id,
        version=row.version,
        cycle=row.cycle,
        note=data.note,
        target=data.target,
        evidence=data.evidence,
        outcome=row.outcome,
        overdue=(row.claimed or stamp) > row.deadline,
    )


@router.post("/alerts/{aid}/actions")
@router.post("/alerts/{aid}/claim")
async def change(
    aid: str,
    c: Ctx,
    data: Decision | None = None,
    version: str = Header(alias="If-Match"),
    key: str = Header(alias="Idempotency-Key", min_length=8, max_length=100),
):
    c.allow("lead", "agent", inactive=True)
    if data is None:
        data = Decision(action="claim")
    sig = fingerprint([aid, version, data.model_dump()])
    previous = await c.db.scalar(
        select(Action).where(Action.project_id == c.pid, Action.actor == c.actor, Action.key == key)
    )
    if previous:
        require(previous.fingerprint == sig, "key_conflict", 409)
        return previous.response
    row = await c.get(Incident, aid)
    require(version.strip('"') == str(row.version), "version_conflict", 412)
    await perform(c, row, data)
    response = snapshot(row)
    c.db.add(Action(project_id=c.pid, actor=c.actor, key=key, fingerprint=sig, response=response))
    await c.db.commit()
    return response
