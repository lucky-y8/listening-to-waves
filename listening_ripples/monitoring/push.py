"""Personal push settings. Only a saved destination can receive a test message."""
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, StrictBool, field_validator
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from listening_ripples.models.monitoring import AccountSettings, Alert, Mention, PendingPush, PendingReport, PushChannel, PushReceipt
from listening_ripples.config import settings
from . import delivery, report
from .delivery import Bark, DingTalk, Email, Feishu, Ntfy, Provider, Slack, Telegram, WeCom
from .preferences import DB, Owner, PrivateInput, PrivateRoute, configure_model, decrypt, encrypt
from .schemas import Locale
from .service import now, owned

router = APIRouter(prefix="/settings/push", tags=["push"], route_class=PrivateRoute)


Clock = Annotated[str, Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]


class Schedule(PrivateInput):
    instant: StrictBool = False
    risk_levels: list[Annotated[int, Field(strict=True, ge=1, le=3)]] = Field([1, 2, 3], min_length=1, max_length=3)
    weekdays: list[Annotated[int, Field(strict=True, ge=1, le=7)]] = Field([1, 2, 3, 4, 5, 6, 7], min_length=1, max_length=7)
    report_at: Clock | None = None
    enabled: StrictBool = False
    ai_daily: StrictBool = False
    alerts_only: StrictBool = True
    locale: Locale = "zh"
    interval_minutes: int = Field(60, ge=15, le=1440, strict=True)
    daily_at: Clock | None = None

    @field_validator("weekdays", "risk_levels")
    @classmethod
    def distinct(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("duplicate")
        return sorted(values)


class PushInput(Schedule):
    credentials: Feishu | DingTalk | WeCom | Telegram | Email | Ntfy | Bark | Slack | None = Field(None, repr=False)


def local_time(stamp):
    return datetime.fromtimestamp(stamp, timezone(timedelta(hours=8)))


def next_daily(clock, weekdays, stamp):
    local = local_time(stamp)
    hour, minute = map(int, clock.split(":"))
    candidate = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    while candidate <= local or candidate.isoweekday() not in weekdays:
        candidate += timedelta(days=1)
    return int(candidate.timestamp())


def next_send(plan, stamp):
    if plan.instant:
        return stamp
    if plan.daily_at:
        return next_daily(plan.daily_at, plan.weekdays, stamp)
    return stamp + plan.interval_minutes * 60


def public(row):
    return {
        **Schedule.model_validate(row, from_attributes=True).model_dump(),
        "next_run": row.next_run if row.enabled and not row.instant else None,
        "next_report": row.next_report if row.enabled else None,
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
    if (plan.ai_daily and not plan.daily_at) or (plan.daily_at and (plan.instant or plan.report_at)):
        raise HTTPException(422, "invalid_settings")
    if plan.enabled and (plan.ai_daily or plan.report_at):
        prefs = await db.get(AccountSettings, user.id)
        cfg = configure_model(settings.model_copy(), prefs)
        if (prefs and prefs.model == "") or not (cfg.WAVES_OLLAMA_MODEL or cfg.WAVES_DEEPSEEK_API_KEY):
            raise HTTPException(503, "cloud_unavailable")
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
        for queue in (PendingPush, PendingReport):
            await db.execute(delete(queue).where(queue.channel_id == row.id))
        row.status = row.last_run = None
    elif plan.alerts_only and plan.risk_levels != row.risk_levels:
        excluded = select(Mention.id).where(Mention.risk.not_in(plan.risk_levels))
        for queue in (PendingPush, PendingReport):
            await db.execute(delete(queue).where(queue.channel_id == row.id, queue.mention_id.in_(excluded)))
    if row.report_at and not plan.report_at:
        await db.execute(delete(PendingReport).where(PendingReport.channel_id == row.id))
    if creds:
        row.credentials = encrypt(user.id, provider, creds.model_dump(exclude_none=True))
    if plan.enabled:
        decrypt(user.id, provider, row.credentials)
    if not plan.enabled or not plan.report_at:
        row.next_report = None
    elif not row.enabled or creds or row.report_at != plan.report_at or row.weekdays != plan.weekdays:
        row.next_report = next_daily(plan.report_at, plan.weekdays, now())
    if (not row.enabled or not plan.enabled or row.daily_at != plan.daily_at
            or row.instant != plan.instant or (plan.daily_at and row.weekdays != plan.weekdays)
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
    await db.execute(delete(PendingReport).where(PendingReport.channel_id == row.id))
    await db.execute(delete(PushReceipt).where(PushReceipt.channel_id == row.id))
    await db.delete(row)
    await db.commit()


@router.post("/{provider}/send/{mid}")
async def send_now(provider: Provider, mid: int, db: DB, user: Owner,
                   selection: Annotated[tuple, Depends(report.filters)]):
    from listening_ripples.workers.push import send_due

    monitor = await owned(db, user.id, mid)
    if monitor.demo:
        raise HTTPException(409, "immutable")
    channel = await db.scalar(select(PushChannel.id).where(
        PushChannel.owner_id == user.id, PushChannel.provider == provider, PushChannel.enabled))
    if channel is None:
        raise HTTPException(404, "not_found")
    # Always require a real alert and a pending reference, even if alerts=false was supplied.
    candidates = report.query(mid, selection[2], Mention.id).where(Alert.id.is_not(None))
    result = await send_due(db, channel, manual=candidates, owner_id=user.id)
    if result is None:
        raise HTTPException(409, "busy")
    return result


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
