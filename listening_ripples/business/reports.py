"""Project-time statistics, report snapshots and two-person export approval."""

import csv
from datetime import datetime, timedelta
from io import StringIO

from fastapi import APIRouter, Query, Response
from pydantic import Field
from sqlalchemy import case, func, select

from listening_ripples.monitoring.preferences import PrivateInput, PrivateRoute
from listening_ripples.monitoring.report import safe_cell

from .cases import visible
from .core import Context, Ctx, audit, public, require, zone
from .models import Audit, Hit, Incident, Item, Job, Permit, Report, now

router = APIRouter(prefix="/projects/{pid}", route_class=PrivateRoute)


def window(p, days, yesterday=False):
    end = datetime.fromtimestamp(now(), zone(p)).replace(hour=0, minute=0, second=0, microsecond=0)
    if not yesterday:
        end += timedelta(days=1)
    return int((end - timedelta(days=days)).timestamp()), int(end.timestamp())


async def stats(c, days, yesterday=False, export=False):
    start, end = window(c.project, days, yesterday)
    filters = [*visible(c.pid, "export" if export else None), Item.created >= start, Item.created < end]
    counts = (
        await c.db.execute(
            select(
                func.count(Item.id),
                func.count(func.distinct(Item.event)),
                func.count(case((Item.sentiment == "negative", 1))),
                func.count(case((Item.risk == 3, 1))),
                func.count(case((Item.analysis["method"].as_string() == "fallback", 1))),
                func.count(case((Item.historical, 1))),
            ).where(*filters)
        )
    ).one()
    hits = await c.db.scalar(
        select(func.count(Hit.id)).join(Item, Hit.item_id == Item.id).where(*filters, Hit.project_id == c.pid)
    )
    sources = await c.db.execute(
        select(Item.source, func.count(Item.id)).where(*filters).group_by(Item.source)
    )
    levels = await c.db.execute(
        select(Incident.status, func.count(Incident.id))
        .where(
            Incident.project_id == c.pid,
            Incident.started >= start,
            Incident.started < end,
            Incident.kind != "outage",
        )
        .group_by(Incident.status)
    )
    open_cases = await c.db.scalar(
        select(func.count(Incident.id)).where(
            Incident.project_id == c.pid, Incident.active == 1, Incident.owner.is_(None)
        )
    )
    late = await c.db.scalar(
        select(func.count(Incident.id)).where(
            Incident.project_id == c.pid,
            Incident.active == 1,
            Incident.owner.is_(None),
            Incident.deadline <= now(),
        )
    )
    failures = await c.db.scalar(
        select(func.count(Job.id)).where(
            Job.project_id == c.pid,
            Job.state.in_(["unknown", "failed"]),
            Job.created >= start,
            Job.created < end,
        )
    )
    # A new cycle can reset the incident's timestamps. Keep first-response breaches in the audit.
    missed = await c.db.scalar(
        select(func.count(func.distinct(Audit.ref))).where(
            Audit.project_id == c.pid,
            Audit.created >= start,
            Audit.created < end,
            (Audit.verb == "case.timeout")
            | ((Audit.verb == "case.claim") & Audit.detail["overdue"].as_boolean().is_(True)),
        )
    )
    dt = datetime.fromtimestamp(start, zone(c.project))
    trend = []
    for i in range(days):
        day = dt + timedelta(days=i)
        left, right = int(day.timestamp()), int((day + timedelta(days=1)).timestamp())
        n = await c.db.scalar(
            select(func.count(Item.id)).where(*filters, Item.created >= left, Item.created < right)
        )
        trend.append({"date": day.strftime("%Y-%m-%d"), "count": n})
    prior = await c.db.scalar(
        select(func.count(Item.id)).where(
            *visible(c.pid, "export" if export else None),
            Item.created >= int((dt - timedelta(days=days)).timestamp()),
            Item.created < start,
        )
    )
    return {
        "total": counts[0],
        "events": counts[1],
        "negative": counts[2],
        "critical": counts[3],
        "fallback": counts[4],
        "historical": counts[5],
        "sources": dict(sources.all()),
        "hits": hits,
        "negative_ratio": round(counts[2] / counts[0], 4) if counts[0] else None,
        "prior": prior,
        "growth": round(counts[0] / prior - 1, 4) if prior else None,
        "queue": open_cases,
        "overdue": late,
        "missed_claims": missed,
        "cases": dict(levels.all()),
        "failures": failures,
        "trend": trend,
        "start": start,
        "end": end,
        "timezone": c.project.timezone,
        "as_of": now(),
    }


async def daily(db, p, job, token):
    """Freeze yesterday's counts once. No bodies, author privileges or outbound messages."""
    start, end = window(p, 1, True)
    if end != job.payload["end"]:
        return "held"
    ctx = Context(db, p, None, "system")
    summary = await stats(ctx, 1, yesterday=True)
    expiry = now() + 86400
    # The prior-day comparison uses source material too. Invalidate on the earliest expiry.
    filters = [
        *visible(p.id),
        Item.created >= int((datetime.fromtimestamp(start, zone(p)) - timedelta(days=1)).timestamp()),
        Item.created < end,
    ]
    for value in (
        await db.scalar(select(func.min(Item.expires)).where(*filters)),
        await db.scalar(
            select(func.min(Permit.expires)).where(
                Permit.project_id == p.id, Permit.approver.is_not(None), Permit.expires > now()
            )
        ),
    ):
        if value:
            expiry = min(expiry, value)
    attention = await db.scalars(
        select(Incident.id)
        .where(
            Incident.project_id == p.id,
            Incident.active == 1,
            Incident.risk == 3,
            Incident.event.in_(
                select(Item.event).where(*visible(p.id), Item.created >= start, Item.created < end)
            ),
        )
        .order_by(Incident.deadline, Incident.id)
        .limit(5)
    )
    failures = await db.scalar(
        select(func.count(Job.id)).where(
            Job.project_id == p.id,
            Job.kind == "collect",
            Job.created >= start,
            Job.created < end,
            Job.state.in_(["partial", "failed", "unknown", "held"]),
        )
    )
    versions = await db.scalars(
        select(Item.analysis["rules"].as_string())
        .where(*visible(p.id), Item.created >= start, Item.created < end)
        .distinct()
    )
    summary.update(
        attention=list(attention), collection_gaps=failures, rules=sorted(v for v in versions if v)
    )
    date = datetime.fromtimestamp(start, zone(p)).date().isoformat()
    report = Report(
        project_id=p.id,
        author=None,
        purpose=date + " 项目日报",
        expires=expiry,
        snapshot={"stats": summary, "rows": []},
    )
    db.add(report)
    await db.flush()
    audit(db, p.id, None, "report.daily", report.id, start=start, end=end)
    job.result = {"report": report.id}
    return "done"


@router.get("/overview")
async def overview(c: Ctx, days: int = Query(7, ge=1, le=90)):
    c.allow("lead", "admin", "analyst", "agent", "viewer")
    return await stats(c, days)


class RequestReport(PrivateInput):
    days: int = Field(7, ge=1, le=90)
    yesterday: bool = False
    purpose: str = Field(min_length=2, max_length=128)


def view(row):
    return public(row, "author", "approver", "expires", "downloads", "purpose") | {
        "internal": row.author is None,
        "stats": row.snapshot["stats"],
        "rows": len(row.snapshot["rows"]),
    }


@router.post("/reports")
async def create(data: RequestReport, c: Ctx):
    c.allow("analyst", "lead")
    summary = await stats(c, 1 if data.yesterday else data.days, data.yesterday, True)
    require(summary["total"] <= 10000, "export_limit", 422)
    rows = await c.db.execute(
        select(Item.id, Item.source, Item.created, Item.risk, Item.sentiment, Item.topic, Item.event)
        .where(*visible(c.pid, "export"), Item.created >= summary["start"], Item.created < summary["end"])
        .order_by(Item.created.desc())
    )
    report = Report(
        project_id=c.pid,
        author=c.actor,
        purpose=data.purpose,
        expires=now() + 86400,
        snapshot={"stats": summary, "rows": [list(r) for r in rows]},
    )
    c.db.add(report)
    await c.db.flush()
    c.audit("export.request", report.id, count=summary["total"])
    await c.db.commit()
    return view(report)


async def current(c, row):
    if row.expires <= now():
        return False
    if row.author is None:
        return True
    keys = [r[0] for r in row.snapshot["rows"]]
    count = await c.db.scalar(select(func.count(Item.id)).where(*visible(c.pid, "export"), Item.id.in_(keys)))
    return count == len(keys)


@router.get("/reports")
async def reports(c: Ctx):
    c.allow("lead", "analyst", "admin")
    rows = await c.db.scalars(
        select(Report)
        .where(Report.project_id == c.pid, Report.expires > now())
        .order_by(Report.created.desc())
        .limit(30)
    )
    return [view(r) for r in rows if await current(c, r)]


@router.post("/reports/{rid}/approve")
async def approve(rid: str, c: Ctx):
    c.allow("lead", "admin")
    row = await c.get(Report, rid)
    require(row.author is not None, "internal_report")
    require(row.author != c.actor, "independent_review")
    require(await current(c, row), "stale_report", 409)
    row.approver = c.actor
    c.audit("export.approve", rid)
    await c.db.commit()
    return view(row)


@router.post("/reports/{rid}/download")
async def download(rid: str, c: Ctx):
    c.allow("lead", "analyst")
    row = await c.get(Report, rid)
    require(row.author == c.actor and row.approver, "approval_required")
    require(row.downloads < 3 and await current(c, row), "stale_report", 409)
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["内容编号", "来源", "采集时间", "风险", "情感", "主题", "事件编号"])
    for data in row.snapshot["rows"]:
        record = list(data)
        record[2] = datetime.fromtimestamp(record[2], zone(c.project)).isoformat()
        writer.writerow([safe_cell(str(v)) for v in record])
    row.downloads += 1
    c.audit("export.download", rid, count=row.downloads)
    await c.db.commit()
    return Response(
        output.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="report-{rid}.csv"'},
    )
