"""Operator commands. A preview never changes live credentials, messages or jobs."""

import argparse
import asyncio
import getpass
import json
import sys

from sqlalchemy import func, select

from listening_ripples.models.monitoring import (
    Alert,
    Mention,
    Monitor,
    PendingPush,
    PushChannel,
)
from listening_ripples.models.users import User
from listening_ripples.users.crud import UserCRUD
from listening_ripples.users.dependencies import async_db
from listening_ripples.users.schemas import UserCreate

from .core import audit, bind, fingerprint, project_lock, require
from .ingest import Spec
from .models import (
    Hit,
    Item,
    Member,
    Project,
    Tenant,
    Tombstone,
    Watch,
    now,
    uid,
)


async def migrate(db, user_id, apply=False, days=30):
    """One account per transaction. Do not infer memberships from emails or company names."""
    user = await db.get(User, user_id, with_for_update=apply)
    require(user, "not_found", 404)
    watches = (
        await db.scalars(
            select(Monitor).where(Monitor.owner_id == user_id, ~Monitor.demo).order_by(Monitor.id)
        )
    ).all()
    ids = [m.id for m in watches]
    items = await db.scalar(select(func.count(Mention.id)).where(Mention.monitor_id.in_(ids), Mention.relevant()))
    pending = await db.scalar(
        select(func.count(PendingPush.mention_id)).join(PushChannel).where(PushChannel.owner_id == user_id)
    )
    result = {
        "user": user_id,
        "monitors": len(ids),
        "mentions": items,
        "legacy_pending": pending,
        "applied": False,
        "mapped": 0,
        "excluded": 0,
    }
    if not apply:
        return result
    t = await db.scalar(select(Tenant).where(Tenant.legacy == user_id))
    if not t:
        t = Tenant(id=uid(), owner=user.id, legacy=user.id, name="私有空间")
        db.add(t)
        await db.flush()
        p = Project(id=uid(), tenant_id=t.id, name="历史监控", active=True)
        db.add(p)
        await db.flush()
        db.add(Member(project_id=p.id, user_id=user.id, role="admin"))
    else:
        p = await db.scalar(select(Project).where(Project.tenant_id == t.id, Project.name == "历史监控"))
        await project_lock(db, p.id)
    await bind(db, p.id)
    require(all(m.lease_until <= now() for m in watches), "active_lease", 409)
    channels = (
        await db.scalars(select(PushChannel).where(PushChannel.owner_id == user_id).with_for_update())
    ).all()
    require(all(x.lease_until <= now() for x in channels), "active_lease", 409)
    for m in watches:
        watch_key = fingerprint(["legacy", p.id, m.id])[:32]
        w = await db.scalar(select(Watch).where(Watch.project_id == p.id, Watch.id == watch_key))
        if not w:
            spec = Spec(
                keyword=m.keyword,
                sources=m.sources,
                exact_match=m.exact_match,
                locale=m.locale,
                interval_minutes=m.interval_minutes,
                threshold=m.threshold,
            ).model_dump()
            w = Watch(id=watch_key, project_id=p.id, enabled=False, spec=spec, due=now())
            db.add(w)
            await db.flush()
        last = 0
        while True:
            rows = (
                await db.execute(
                    select(Mention, Alert)
                    .outerjoin(Alert, Mention.id == Alert.mention_id)
                    .where(Mention.monitor_id == m.id, Mention.relevant(), Mention.id > last)
                    .order_by(Mention.id)
                    .limit(200)
                )
            ).all()
            if not rows:
                break
            for old, alarm in rows:
                last = old.id
                expires = old.collected_at + days * 86400
                erased = await db.scalar(
                    select(Tombstone.id).where(
                        Tombstone.project_id == p.id,
                        Tombstone.key == fingerprint([old.source, old.external_id]),
                    )
                )
                if expires <= now() or erased:
                    result["excluded"] += 1
                    continue
                item = await db.scalar(
                    select(Item).where(
                        Item.project_id == p.id,
                        Item.source == old.source,
                        Item.external_id == old.external_id,
                    )
                )
                if not item:
                    item = Item(
                        id=uid(),
                        project_id=p.id,
                        source=old.source,
                        external_id=old.external_id,
                        created=old.collected_at,
                        expires=expires,
                        body=old.text,
                        origin=old.origin,
                        published=old.published_at,
                        url=old.url,
                        topic=old.topic,
                        sentiment=old.sentiment,
                        risk=old.risk,
                        language=old.language,
                        historical=True,
                        analysis={"method": "legacy", "summary": old.summary},
                    )
                    db.add(item)
                    await db.flush()
                if not await db.scalar(
                    select(Hit.id).where(
                        Hit.project_id == p.id, Hit.item_id == item.id, Hit.watch_id == watch_key
                    )
                ):
                    db.add(
                        Hit(
                            project_id=p.id,
                            item_id=item.id,
                            watch_id=watch_key,
                            version=w.version,
                            created=old.collected_at,
                            reason={
                                "legacy_id": old.id,
                                "alert": alarm.id if alarm else None,
                                "read_at": alarm.read_at if alarm else None,
                            },
                        )
                    )
                result["mapped"] += 1
    require(items == result["mapped"] + result["excluded"], "reconcile_failed", 409)
    result.update(applied=True, project=p.id)
    audit(db, p.id, None, "migration.apply", p.id, **result)
    await db.commit()
    return result


async def main(args):
    try:
        async with async_db.AsyncSessionLocal() as db:
            if args.action == "bootstrap":
                if await db.scalar(select(User.id).limit(1)):
                    raise SystemExit("Bootstrap is available only for an empty user directory")
                password = getpass.getpass("Initial administrator password: ")
                if len(password) < 12 or password != getpass.getpass("Confirm: "):
                    raise SystemExit("Passwords must match and contain at least 12 characters")
                user = await UserCRUD.create_user(db, UserCreate(email=args.email, password=password))
                print("Set ADMIN_USER_IDS to include", user.id)
            else:
                print(json.dumps(await migrate(db, args.user, args.apply, args.days)))
    finally:
        await async_db.engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("bootstrap").add_argument("email")
    cmd = sub.add_parser("migrate")
    cmd.add_argument("user", type=int)
    cmd.add_argument("--days", type=int, choices=range(1, 366), default=30, metavar="DAYS")
    cmd.add_argument("--apply", action="store_true")
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main(parser.parse_args()))
