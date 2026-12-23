"""Post-level measurements and comment signals. All writes run inside the collection lease."""

import re
import time
from collections import Counter

from sqlalchemy import case, delete, func, select, update

from listening_ripples.models.monitoring import (
    Alert,
    Connector,
    Feedback,
    Mention,
    Monitor,
    PendingPush,
    PendingReport,
    Snapshot,
)

from .analysis import COMPLAINT, CRITICAL, NEGATIVE, POSITIVE, TOPICS, rules
from .engagement import COUNTERS

DAY = 86400


def anonymize(text):
    if text is None:
        return None
    return re.sub(r"[\w.+-]+@[\w.-]+\.\w+|(?<!\d)\d[\d -]{8,}\d[Xx]?(?!\d)", "•••", text)


def labels(text):
    a = rules(text)
    return {"risk": a.risk, "sentiment": a.sentiment, "topic": a.topic}


def values(item):
    return {k: getattr(item, k) for k in COUNTERS if getattr(item, k) is not None}


def observations(item):
    counts = values(item)
    if counts:
        yield {"mention_id": item.id, "stamp": item.interaction_at, "counts": counts, "delta": None}


def seed_history(conn):
    m = Mention.__table__
    latest = 0
    while True:
        batch = conn.execute(
            select(
                m.c.id,
                m.c.interaction_at,
                *(m.c[k] for k in COUNTERS),
            )
            .join(Monitor, m.c.monitor_id == Monitor.id)
            .where(m.c.id > latest, m.c.interaction_at.is_not(None), ~Monitor.demo)
            .order_by(m.c.id)
            .limit(500)
        ).all()
        if not batch:
            break
        rows = [entry for row in batch for entry in observations(row)]
        if rows:
            conn.execute(Snapshot.__table__.insert(), rows)
        latest = batch[-1].id


def snapshot(db, item, counters, stamp, *, first=False):
    if first:
        for row in observations(item):
            item.heat_delta = row["delta"]
            db.add(Snapshot(**row))
    elif counters:
        previous = values(item)
        shared = counters.keys() & previous.keys()
        delta = sum(counters[k] - previous[k] for k in shared) if shared else None
        for k, value in counters.items():
            setattr(item, k, value)
        item.heat_delta, item.interaction_at = delta, stamp
        db.add(Snapshot(mention_id=item.id, stamp=stamp, counts=values(item), delta=delta))


async def recount(db, item, stamp, *, fresh_negative=False):
    f = Feedback
    negative = f.sentiment == "negative"

    def window(lo, hi):
        return func.count(case((negative & (f.published_at > lo) & (f.published_at <= hi), 1)))

    n, neg, level, recent, prior = (
        await db.execute(
            select(
                func.count(),
                func.count(case((negative, 1))),
                func.max(f.risk),
                window(stamp - 3600, stamp),
                window(stamp - 7200, stamp - 3600),
            ).where(f.mention_id == item.id, f.expires > stamp)
        )
    ).one()
    item.sampled, item.negative_count, item.discussion_risk = n, neg, level or 0
    if item.post_risk is None:
        item.post_risk = item.risk
    before = item.risk
    if fresh_negative and recent >= 5 and recent >= 2 * max(prior, 1):
        item.surge_at = stamp
    if neg < 5:
        item.surge_at = None
    item.risk = max(item.post_risk, item.discussion_risk, 2 if item.surge_at else 0)
    if item.risk <= item.post_risk:
        item.signal_at = None
    if item.risk > before:
        item.signal_at = stamp
        return True
    return False


async def merge(db, item, comments, stamp, origin, expires):
    incoming = {c.external_id: c for c in comments if c.external_id != c.parent_id}
    if not incoming or expires <= stamp:
        return 0, False
    known = {
        r.external_id: r
        for r in await db.scalars(
            select(Feedback).where(Feedback.mention_id == item.id, Feedback.external_id.in_(list(incoming)))
        )
    }
    fresh_negative = False
    for eid, c in incoming.items():
        if eid in known:
            if c.likes is not None:
                known[eid].likes = c.likes
            continue
        body = anonymize(c.text)
        a = labels(body)
        fresh_negative |= a["sentiment"] == "negative" and stamp - 3600 < (c.published_at or 0) <= stamp
        db.add(
            Feedback(
                mention_id=item.id,
                origin=origin,
                collected_at=stamp,
                expires=expires,
                external_id=eid,
                parent_id=c.parent_id,
                author=anonymize(c.author),
                text=body,
                published_at=c.published_at,
                likes=c.likes,
                **a,
            )
        )
    await db.flush()
    raised = await recount(db, item, stamp, fresh_negative=fresh_negative)
    return len(incoming) - len(known), raised


async def clear(db, item, stamp, *conditions):
    await db.execute(delete(Feedback).where(Feedback.mention_id == item.id, *conditions))
    item.briefing = item.brief_due = None
    previous = item.risk
    await recount(db, item, stamp)
    if previous > item.risk:
        monitor = await db.get(Monitor, item.monitor_id)
        for model in (PendingReport, PendingPush):
            await db.execute(delete(model).where(model.mention_id == item.id))
        if item.risk < monitor.threshold:
            await db.execute(delete(Alert).where(Alert.mention_id == item.id))


async def expire(db):
    stamp = int(time.time())
    await db.execute(
        update(Connector)
        .where(Connector.expires <= stamp, Connector.credentials.is_not(None))
        .values(credentials=None, status="expired")
    )
    due = select(Feedback.mention_id).where(Feedback.expires <= stamp)
    for item in await db.scalars(
        select(Mention)
        .where(Mention.id.in_(due))
        .order_by(Mention.id)
        .limit(200)
        .with_for_update(skip_locked=True)
    ):
        await clear(db, item, stamp, Feedback.expires <= stamp)
    await db.commit()


def insights(rows):
    terms = Counter()
    groups = Counter()
    vocabulary = set(CRITICAL + COMPLAINT + NEGATIVE + POSITIVE + sum(TOPICS.values(), ()))
    for row in rows:
        text = row.text.casefold()
        matched = {term for term in vocabulary if term in text}
        # Unigrams for non-CJK text and recurring Chinese phrases outside the rule dictionary.
        matched.update(re.findall(r"[a-z]{4,}|[\u4e00-\u9fff]{2,6}(?=[，。？！、；,.!?\s]|$)", text))
        terms.update(sorted(matched))
        if row.sentiment == "negative":
            groups[row.topic] += 1
    return {
        "keywords": [(word, n) for word, n in terms.most_common(60) if word in vocabulary or n > 1][:10],
        "clusters": dict(groups.most_common()),
    }
