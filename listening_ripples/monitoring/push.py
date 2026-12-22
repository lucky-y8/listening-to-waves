"""Personal push settings. Only a saved destination can receive a test message."""
from fastapi import APIRouter, HTTPException
from pydantic import Field, StrictBool
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from listening_ripples.models.monitoring import PendingPush, PushChannel
from . import delivery
from .delivery import Bark, DingTalk, Email, Feishu, Ntfy, Provider, Slack, Telegram, WeCom
from .preferences import DB, Owner, PrivateInput, PrivateRoute, decrypt, encrypt
from .schemas import Locale
from .service import now

router = APIRouter(prefix="/settings/push", tags=["push"], route_class=PrivateRoute)


class Schedule(PrivateInput):
    enabled: StrictBool = False
    alerts_only: StrictBool = True
    locale: Locale = "zh"
    interval_minutes: int = Field(60, ge=15, le=1440, strict=True)
    daily_at: str | None = Field(None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")


class PushInput(Schedule):
    credentials: Feishu | DingTalk | WeCom | Telegram | Email | Ntfy | Bark | Slack | None = Field(None, repr=False)


def next_send(plan, stamp):
    if not plan.daily_at:
        return stamp + plan.interval_minutes * 60
    hour, minute = map(int, plan.daily_at.split(":"))
    # Wall clock in UTC+8, regardless of the server's local timezone.
    delta = ((hour - 8) * 3600 + minute * 60 - stamp) % 86400
    return stamp + (delta or 86400)


def public(row):
    return {
        **Schedule.model_validate(row, from_attributes=True).model_dump(),
        "next_run": row.next_run if row.enabled else None,
        "last_run": row.last_run,
        "status": row.status,
    }


@router.get("")
async def list_channels(db: DB, user: Owner):
    rows = await db.scalars(select(PushChannel).where(PushChannel.owner_id == user.id))
    return {"channels": {row.provider: public(row) for row in rows}, "smtp_ready": delivery.smtp_ready()}


async def lock_channel(db, owner_id, provider):
    # Serialize changes with the scheduler even on SQLite, which ignores FOR UPDATE.
    match = (PushChannel.owner_id == owner_id, PushChannel.provider == provider)
    row = await db.scalar(update(PushChannel).where(*match, PushChannel.lease_until <= now())
                          .values(lease_until=0).returning(PushChannel))
    if not row and await db.scalar(select(PushChannel.id).where(*match)):
        raise HTTPException(409, "busy")
    return row


@router.put("/{provider}")
async def save_channel(provider: Provider, plan: PushInput, db: DB, user: Owner):
    creds = plan.credentials
    if creds and not isinstance(creds, delivery.CREDENTIALS[provider]):
        raise HTTPException(422, "invalid_settings")
    row = await lock_channel(db, user.id, provider)
    if not row:
        if not creds:
            raise HTTPException(422, "invalid_settings")
        row = PushChannel(owner_id=user.id, provider=provider)
        db.add(row)
    elif creds or not plan.enabled or row.alerts_only != plan.alerts_only:
        # Never forward an old destination's backlog to a replacement.
        await db.execute(delete(PendingPush).where(PendingPush.channel_id == row.id))
        row.status = row.last_run = None
    if creds:
        row.credentials = encrypt(user.id, provider, creds.model_dump(exclude_none=True))
    if plan.enabled:
        decrypt(user.id, provider, row.credentials)
    if (not row.enabled or not plan.enabled or row.daily_at != plan.daily_at
            or row.interval_minutes != plan.interval_minutes or creds):
        row.next_run = next_send(plan, now())
    for key, value in plan.model_dump(exclude={"credentials"}).items():
        setattr(row, key, value)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "busy") from None
    return public(row)


@router.delete("/{provider}", status_code=204)
async def remove_channel(provider: Provider, db: DB, user: Owner):
    row = await lock_channel(db, user.id, provider)
    if not row:
        raise HTTPException(404, "not_found")
    await db.execute(delete(PendingPush).where(PendingPush.channel_id == row.id))
    await db.delete(row)
    await db.commit()


@router.post("/{provider}/test")
async def test_channel(provider: Provider, db: DB, user: Owner):
    row = await lock_channel(db, user.id, provider)
    if not row:
        raise HTTPException(404, "not_found")
    stamp = now()
    if row.last_test and stamp - row.last_test < 60:
        raise HTTPException(429, "test_cooldown")
    data = decrypt(user.id, provider, row.credentials)
    row.last_test = stamp
    await db.commit()
    title, body = {
        "zh": ("倾听波澜", "这是一条测试消息，推送渠道已连通。"),
        "en": ("Waves", "Test message. Your notification channel is connected."),
        "ja": ("波の声", "テスト通知です。通知先に接続できました。"),
    }[row.locale]
    return {"status": await delivery.deliver(provider, data, title, body)}
