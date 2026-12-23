"""Read models for the dashboard and UTF-8 exports, scoped to a single monitor."""
import csv
import io
from datetime import datetime, timezone

from fastapi import HTTPException, Query
from sqlalchemy import String, case, cast, func, or_, select

from listening_ripples.models.monitoring import Alert, Mention, MentionVector
from .engagement import COUNTERS
from .matching import excerpt
from .regions import normalize_region
from .schemas import Sentiment, Source
from .service import now

DAY = 86400
HOUR = 3600


def filters(days: int = Query(7, ge=1, le=90), source: Source | None = None,
            sentiment: Sentiment | None = None, alerts: bool = False, unread: bool = False,
            language: str | None = Query(None, max_length=12), grouped: bool = False,
            risk: int | None = Query(None, ge=0, le=3),
            region: str | None = None, place: str | None = None,
            event: str | None = Query(None, pattern=r"^[0-9a-f]{32}$")):
    today = now() // DAY
    start = today + 1 - days
    activity = func.coalesce(Mention.signal_at, Mention.collected_at) if alerts or unread else Mention.collected_at
    clauses = [activity >= start * DAY]
    for column, value in ((Mention.source, source), (Mention.sentiment, sentiment),
                          (Mention.language, language)):
        if value:
            clauses.append(column == value)
    for key, value in (("region", region), ("place", place)):
        if value is None:
            continue
        if value == "unknown":
            clauses.append(Mention.region.is_(None) if key == "region" else Mention.places == "")
            continue
        name = normalize_region(value)
        if not name:
            raise HTTPException(422, "invalid_region")
        clauses.append(Mention.region == name if key == "region"
                       else ("," + Mention.places + ",").contains("," + name + ","))
    if risk is not None:
        clauses.append(Mention.risk == risk)
    if alerts or unread:
        clauses.append(Alert.id.is_not(None))
    if unread:
        clauses.append(Alert.read_at.is_(None))
    if event:
        clauses.append(Mention.id.in_(select(MentionVector.mention_id).where(MentionVector.event_id == event)))
    return start, today, clauses, grouped and not event


def event_key():
    # Ungrouped records must each keep their own slot.
    return func.coalesce(MentionVector.event_id, cast(Mention.id, String))


def selection_clauses(mid, selection):
    _, _, clauses, grouped = selection
    if not grouped:
        return clauses
    rank = func.row_number().over(partition_by=event_key(),
                                  order_by=(Mention.risk.desc(), Mention.id.desc()))
    candidates = query(mid, clauses, Mention.id, rank.label("pos")).outerjoin(
        MentionVector, MentionVector.mention_id == Mention.id).subquery()
    return [Mention.id.in_(select(candidates.c.id).where(candidates.c.pos == 1))]


def query(mid, clauses, *columns):
    return select(*columns).select_from(Mention).outerjoin(Alert).where(
        Mention.monitor_id == mid, Mention.relevant(), *clauses,
    )


def heat_score():
    columns = [getattr(Mention, key) for key in COUNTERS]
    return case((or_(*(col.is_not(None) for col in columns)),
                 sum(func.coalesce(col, 0) for col in columns)))


def rows(mid, clauses, sort):
    score = heat_score()
    # Rank the complete filtered selection before pagination. Keep ties and
    # exclude posts with no reported counters from the numbered positions.
    position = func.rank().over(order_by=score.desc().nulls_last())
    ranked = query(mid, clauses, Mention.id, Alert.id.label("aid"), Alert.read_at,
                   score.label("heat"), position.label("position")).subquery()
    order = [Mention.collected_at.desc(), Mention.id.desc()]
    if sort == "growth":
        order.insert(0, Mention.heat_delta.desc().nulls_last())
    elif sort == "negative":
        order.insert(0, Mention.negative_count.desc())
    elif sort == "risk":
        order[:0] = [Mention.risk.desc(), Mention.negative_count.desc()]
    if sort == "heat":
        order.insert(0, ranked.c.heat.desc().nulls_last())
    return select(Mention, ranked.c.aid, ranked.c.read_at, ranked.c.heat, ranked.c.position).join(
        ranked, ranked.c.id == Mention.id).order_by(*order)


async def overview(db, monitor, selection, offset, limit, *, hour=None, heat_metric="total", sort="recent"):
    mid = monitor.id
    start, today = selection[:2]
    clauses = selection_clauses(mid, selection)
    if hour is not None:
        # Drill into the representatives already counted by the chart. Applying
        # this before ranking could promote a different post in the same event.
        clauses = [*clauses, Mention.collected_at >= hour, Mention.collected_at < hour + HOUR]
        if heat_metric == "negative":
            clauses.append(Mention.sentiment == "negative")
        elif heat_metric == "alerts":
            clauses.append(Alert.id.is_not(None))
    slot = func.floor(Mention.collected_at / HOUR)
    dimensions = (slot, Mention.source, Mention.sentiment, Mention.region, Mention.places)
    counts = await db.execute(query(
        mid, clauses, *dimensions, func.count(), func.count(Alert.id), func.count(Alert.read_at),
        func.count(heat_score()),
    ).group_by(*dimensions))
    trend = {d: dict(timestamp=d * DAY, positive=0, negative=0, neutral=0)
             for d in range(start, today + 1)}
    sources = {}
    total = alerts = unread = ranked_total = 0
    geography = {k: {"covered": 0, "areas": {}} for k in ("region", "place")}
    hours = {}
    for h, source, sentiment, region, places, count, nalerts, nread, ranked in counts:
        ranked_total += ranked
        timestamp = int(h) * HOUR
        period = hours.setdefault(timestamp, dict(timestamp=timestamp, total=0, negative=0, alerts=0))
        period["total"] += count
        period["negative"] += count if sentiment == "negative" else 0
        period["alerts"] += nalerts
        # Count coverage once per post, even when its text mentions multiple provinces.
        for key, labels in (("region", region), ("place", places)):
            if not labels:
                continue
            geo = geography[key]
            geo["covered"] += count
            for label in labels.split(","):
                area = geo["areas"].setdefault(label, dict(total=0, negative=0, alerts=0))
                area["total"] += count
                area["alerts"] += nalerts
                if sentiment == "negative":
                    area["negative"] += count
        if timestamp // DAY in trend:
            trend[timestamp // DAY][sentiment] += count
        total += count
        alerts += nalerts
        unread += nalerts - nread
        sources[source] = sources.get(source, 0) + count
    languages = (await db.scalars(select(Mention.language).where(
        Mention.monitor_id == mid, Mention.relevant()).distinct().order_by(Mention.language))).all()
    items = (await db.execute(rows(mid, clauses, sort).offset(offset).limit(limit))).all()
    events = {}
    if items:
        vectors = (await db.execute(select(MentionVector.mention_id, MentionVector.event_id, MentionVector.duplicate)
            .where(MentionVector.mention_id.in_([m.id for m, *_ in items])))).all()
        if vectors:
            sizes = dict((await db.execute(query(mid, selection[2], MentionVector.event_id, func.count())
                .join(MentionVector, MentionVector.mention_id == Mention.id)
                .where(MentionVector.event_id.in_([v.event_id for v in vectors]))
                .group_by(MentionVector.event_id))).all())
            events = {v.mention_id: dict(event=v.event_id, related=sizes.get(v.event_id, 1), duplicate=v.duplicate)
                      for v in vectors}
    excluded = await db.scalar(select(func.count()).select_from(Mention).where(
        Mention.monitor_id == mid, Mention.collected_at >= start * DAY, ~Mention.relevant()))
    return dict(excluded=excluded, total=total, alerts=alerts, unread=unread, trend=list(trend.values()),
                hours=[hours[k] for k in sorted(hours)], ranked_total=ranked_total,
                geography=geography, sources=sources, languages=languages, items=[
                    dict(id=m.id, text=m.text, author=m.author, url=m.url, language=m.language,
                         match=excerpt(m.text, monitor.keyword, monitor.exact_match) if not monitor.demo else None,
                         source=m.source, origin=m.origin, published_at=m.published_at,
                         heat_delta=m.heat_delta, sampled=m.sampled, negative_count=m.negative_count,
                         post_risk=m.post_risk if m.post_risk is not None else m.risk,
                         discussion_risk=m.discussion_risk, surge_at=m.surge_at, signal_at=m.signal_at,
                         heat=heat, heat_rank=rank if heat is not None else None,
                         likes=m.likes, comments=m.comments, shares=m.shares, favorites=m.favorites,
                         interaction_at=m.interaction_at,
                         region=m.region, places=m.places.split(",") if m.places else [],
                         collected_at=m.collected_at, sentiment=m.sentiment, topic=m.topic,
                         summary=m.summary, risk=m.risk, method=m.method,
                         alert_id=aid, read_at=read_at, **events.get(m.id, {})) for m, aid, read_at, heat, rank in items
                ])


HEADINGS = {
    "zh": "关键词 平台 来源 来源ID 采集时间UTC 发布时间UTC 作者 语言 原文 摘要 情感 话题 风险等级 分析方式 预警已读时间UTC 链接 发布属地 提及地区 热度排名 互动热度 点赞 评论 转发 收藏 互动更新时间UTC 互动增量 已采评论 负面评论 正文风险 评论风险 评论升级UTC 负面突增UTC",
    "en": "Keyword Platform Origin External_ID Collected_UTC Published_UTC Author Language Text Summary Sentiment Topic Risk Method Read_UTC URL Publishing_region Mentioned_regions Heat_rank Heat Likes Comments Shares Favorites Updated_UTC Heat_change Collected_comments Negative_comments Post_risk Comment_risk Escalation_UTC Surge_UTC",
    "ja": "キーワード サイト 取得元 元ID 収集日時UTC 公開日時UTC 投稿者 言語 原文 要約 感情 話題 リスク 分析方法 既読日時UTC URL 投稿地域 言及地域 人気順位 反応数 いいね コメント シェア 保存 更新日時UTC 増減 取得コメント 否定的コメント 投稿リスク コメントリスク リスク上昇UTC 急増UTC",
}


def safe_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
        return "'" + value
    return value


def iso(timestamp):
    if timestamp is not None:
        return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


async def export(db, monitor, selection, locale, sort="recent"):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(HEADINGS[locale].split())
    statement = rows(monitor.id, selection_clauses(monitor.id, selection), sort)
    result = await db.stream(statement.execution_options(yield_per=100))
    async for m, _, read_at, heat, rank in result:
        writer.writerow(map(safe_cell, [
            monitor.keyword, m.source, m.origin, m.external_id, iso(m.collected_at),
            iso(m.published_at), m.author, m.language, m.text, m.summary,
            m.sentiment, m.topic, m.risk, m.method, iso(read_at), m.url, m.region, m.places,
            rank if heat is not None else None, heat, m.likes, m.comments, m.shares, m.favorites, iso(m.interaction_at),
            m.heat_delta, m.sampled, m.negative_count, m.post_risk if m.post_risk is not None else m.risk,
            m.discussion_risk if m.sampled else None, iso(m.signal_at), iso(m.surge_at),
        ]))
    return output.getvalue().encode("utf-8-sig")
