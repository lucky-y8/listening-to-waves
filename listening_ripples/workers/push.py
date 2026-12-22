"""Deliver one digest per due channel, independently of collection and its timeouts."""
import asyncio
import logging

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update

from listening_ripples.models.monitoring import Mention, Monitor, PendingPush, PushChannel
from listening_ripples.models.users import User
from listening_ripples.monitoring import delivery
from listening_ripples.monitoring.preferences import decrypt
from listening_ripples.monitoring.push import next_send
from listening_ripples.monitoring.service import now
from listening_ripples.users.dependencies import async_db

logger = logging.getLogger(__name__)


def excerpt(text, length):
    # Treat monitor names and external text as plain text, including chat mention syntax.
    text = " ".join(text.split()).translate(str.maketrans("<>@", "＜＞＠"))
    return text if len(text) <= length else text[:length - 1] + "…"


def digest(channel, entries):
    total = entries[0].total
    brand, kind, more = {
        "zh": ("倾听波澜", "新增预警" if channel.alerts_only else "新增内容", "其余 {n} 条请在看板查看"),
        "en": ("Waves", "New alerts" if channel.alerts_only else "New posts", "View {n} more on the dashboard"),
        "ja": ("波の声", "新着アラート" if channel.alerts_only else "新着投稿", "ほか {n} 件はダッシュボードで確認"),
    }[channel.locale]
    title = f"{brand} · {kind} {total}"
    lines = [f"L{r.risk} · {excerpt(r.keyword, 24)} · {r.source}\n{excerpt(r.summary, 100)}" for r in entries]
    if total > len(entries):
        lines.append(more.format(n=total - len(entries)))
    # WeCom caps text at 2048 bytes. Truncate at a UTF-8 boundary.
    body = "\n\n".join(lines)
    if len(body.encode()) > 1900:
        body = body.encode()[:1900].decode(errors="ignore") + "…"
    return title, body


def due(stamp):
    return (
        PushChannel.enabled, PushChannel.next_run <= stamp, PushChannel.lease_until <= stamp,
        PushChannel.owner_id.in_(select(User.id).where(User.is_active.is_(True))),
    )


async def send_due(db, channel_id):
    stamp = now()
    lease = stamp + 90
    row = await db.scalar(update(PushChannel).where(
        PushChannel.id == channel_id, *due(stamp)
    ).values(lease_until=lease).returning(PushChannel))
    if not row:
        await db.rollback()
        return

    # Freeze only the current batch. Arrivals during network I/O belong to the next digest.
    await db.execute(update(PendingPush).where(PendingPush.channel_id == channel_id).values(batch=lease))
    batch = (PendingPush.channel_id == channel_id, PendingPush.batch == lease)
    entries = (await db.execute(
        select(Monitor.keyword, Mention.source, Mention.summary, Mention.risk, func.count().over().label("total"))
        .select_from(PendingPush).join(Mention).join(Monitor)
        .where(*batch, Monitor.owner_id == row.owner_id, ~Monitor.demo)
        .order_by(Mention.risk.desc(), Mention.id.desc()).limit(5)
    )).all()
    await db.commit()

    status = "no_updates"
    if entries:
        try:
            private = decrypt(row.owner_id, row.provider, row.credentials)
            status = await delivery.deliver(row.provider, private, *digest(row, entries))
        except HTTPException as exc:
            status = exc.detail

    finished = now()
    saved = await db.execute(update(PushChannel).where(
        PushChannel.id == channel_id, PushChannel.lease_until == lease
    ).values(status=status, last_run=finished, next_run=next_send(row, finished), lease_until=0))
    if saved.rowcount and status == "sent":
        await db.execute(delete(PendingPush).where(*batch))
    await db.commit()


async def run_due_pushes():
    async with async_db.AsyncSessionLocal() as db:
        ids = (await db.scalars(select(PushChannel.id).where(*due(now()))
                                .order_by(PushChannel.next_run).limit(20))).all()
    limit = asyncio.Semaphore(4)

    async def run_one(channel_id):
        async with limit:
            try:
                async with async_db.AsyncSessionLocal() as db:
                    await send_due(db, channel_id)
            except Exception as exc:
                logger.error("Push channel %s failed (%s)", channel_id, type(exc).__name__)

    await asyncio.gather(*(run_one(cid) for cid in ids))
