"""Read models for the dashboard and UTF-8 exports, scoped to a single monitor."""
import csv
import io
from datetime import datetime, timezone

from fastapi import Query
from sqlalchemy import func, select

from listening_ripples.models.monitoring import Alert, Mention
from .schemas import Sentiment, Source
from .service import now

DAY = 86400


def filters(days: int = Query(7, ge=1, le=90), source: Source | None = None,
            sentiment: Sentiment | None = None, alerts: bool = False, unread: bool = False,
            language: str | None = Query(None, max_length=12)):
    today = now() // DAY
    start = today + 1 - days
    clauses = [Mention.collected_at >= start * DAY]
    for column, value in ((Mention.source, source), (Mention.sentiment, sentiment),
                          (Mention.language, language)):
        if value:
            clauses.append(column == value)
    if alerts or unread:
        clauses.append(Alert.id.is_not(None))
    if unread:
        clauses.append(Alert.read_at.is_(None))
    return start, today, clauses


def query(mid, clauses, *columns):
    return select(*columns).select_from(Mention).outerjoin(Alert).where(
        Mention.monitor_id == mid, *clauses,
    )


def rows(mid, clauses):
    return query(mid, clauses, Mention, Alert.id, Alert.read_at).order_by(
        Mention.collected_at.desc(), Mention.id.desc()
    )


async def overview(db, mid, selection, offset, limit):
    start, today, clauses = selection
    day = func.floor(Mention.collected_at / DAY)
    counts = await db.execute(query(
        mid, clauses, day, Mention.source, Mention.sentiment, func.count(),
        func.count(Alert.id), func.count(Alert.read_at),
    ).group_by(day, Mention.source, Mention.sentiment))
    trend = {d: dict(timestamp=d * DAY, positive=0, negative=0, neutral=0)
             for d in range(start, today + 1)}
    sources = {}
    total = alerts = unread = 0
    for d, source, sentiment, count, nalerts, nread in counts:
        trend[int(d)][sentiment] += count
        total += count
        alerts += nalerts
        unread += nalerts - nread
        sources[source] = sources.get(source, 0) + count
    languages = (await db.scalars(select(Mention.language).where(
        Mention.monitor_id == mid).distinct().order_by(Mention.language))).all()
    items = (await db.execute(rows(mid, clauses).offset(offset).limit(limit))).all()
    return dict(total=total, alerts=alerts, unread=unread, trend=list(trend.values()),
                sources=sources, languages=languages, items=[
                    dict(id=m.id, text=m.text, author=m.author, url=m.url, language=m.language,
                         source=m.source, origin=m.origin, published_at=m.published_at,
                         collected_at=m.collected_at, sentiment=m.sentiment, topic=m.topic,
                         summary=m.summary, risk=m.risk, method=m.method,
                         alert_id=aid, read_at=read_at) for m, aid, read_at in items
                ])


HEADINGS = {
    "zh": "关键词 平台 来源 来源ID 采集时间UTC 发布时间UTC 作者 语言 原文 摘要 情感 话题 风险等级 分析方式 预警已读时间UTC 链接",
    "en": "Keyword Platform Origin External_ID Collected_UTC Published_UTC Author Language Text Summary Sentiment Topic Risk Method Read_UTC URL",
    "ja": "キーワード サイト 取得元 元ID 収集日時UTC 公開日時UTC 投稿者 言語 原文 要約 感情 話題 リスク 分析方法 既読日時UTC URL",
}


def safe_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
        return "'" + value
    return value


def iso(timestamp):
    if timestamp is not None:
        return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


async def export(db, monitor, selection, locale):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(HEADINGS[locale].split())
    result = await db.stream(rows(monitor.id, selection[2]).execution_options(yield_per=100))
    async for m, _, read_at in result:
        writer.writerow(map(safe_cell, [
            monitor.keyword, m.source, m.origin, m.external_id, iso(m.collected_at),
            iso(m.published_at), m.author, m.language, m.text, m.summary,
            m.sentiment, m.topic, m.risk, m.method, iso(read_at), m.url,
        ]))
    return output.getvalue().encode("utf-8-sig")
