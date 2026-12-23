import asyncio
import logging

from fastapi import HTTPException
from sqlalchemy import select

from listening_ripples.models.monitoring import AccountSettings, Monitor
from listening_ripples.models.users import User
from listening_ripples.monitoring.service import collect, now
from listening_ripples.users.dependencies import async_db

logger = logging.getLogger(__name__)


async def run_due():
    from listening_ripples.monitoring.discussion import expire
    async with async_db.AsyncSessionLocal() as cleanup:
        await expire(cleanup)
    stamp = now()
    async with async_db.AsyncSessionLocal() as db:
        tasks = (await db.execute(
            select(Monitor.id, Monitor.owner_id).join(User).where(
                User.is_active.is_(True), Monitor.enabled, ~Monitor.demo,
                Monitor.lease_until <= stamp, Monitor.next_run <= stamp,
                Monitor.owner_id.in_(select(AccountSettings.owner_id).where(AccountSettings.scheduled)),
            ).order_by(Monitor.next_run).limit(20)
        )).all()

    for mid, owner_id in tasks:
        try:
            async with async_db.AsyncSessionLocal() as db:
                await collect(db, owner_id, mid, scheduled=True)
        except HTTPException as exc:
            if exc.status_code not in (404, 409):
                logger.warning("Monitor %s failed (%s)", mid, exc.status_code)
        except Exception as exc:
            logger.error("Monitor %s failed (%s)", mid, type(exc).__name__)


async def schedule(job=run_due, delay=30):
    while True:
        try:
            await job()
        except Exception as exc:
            logger.error("Scheduler unavailable (%s)", type(exc).__name__)
        await asyncio.sleep(delay)
