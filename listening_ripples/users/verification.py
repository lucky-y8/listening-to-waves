"""Issue email challenges and consume them in the account creation transaction."""

import hmac
import secrets
from typing import Literal

from fastapi import HTTPException
from pydantic import EmailStr, Field
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from listening_ripples.business.core import fingerprint
from listening_ripples.business.models import Invitation, now
from listening_ripples.config import settings
from listening_ripples.models.registration import RegistrationChallenge as Challenge
from listening_ripples.models.users import User
from listening_ripples.monitoring import delivery
from listening_ripples.monitoring.preferences import PrivateInput

LIFETIME = 600
RESEND = 60
WINDOW = 3600
ATTEMPTS = 5
IP_LIMIT = 30
MESSAGES = {
    "en": ("Verify your email for Waves", "Your Waves registration code is {code}.\n\n"
           "It expires in 10 minutes. Do not share this code. If you did not request it, ignore this email."),
    "zh": ("倾听波澜 · 注册邮箱验证", "你的注册验证码是 {code}，10 分钟内有效。\n\n"
           "请勿向他人提供验证码。如果不是你本人操作，请忽略此邮件。"),
    "ja": ("波の声 · メールアドレスの確認", "登録用の確認コードは {code} です。10 分以内に入力してください。\n\n"
           "このコードを他人に教えないでください。お心当たりがない場合は、このメールを無視してください。"),
}


class CodeRequest(PrivateInput):
    email: EmailStr
    locale: Literal["en", "zh", "ja"] = "en"
    invitation_code: str | None = Field(None, min_length=32, max_length=128, repr=False)


def tag(*fields):
    message = "\0".join(("waves-registration-v1", *fields)).encode()
    return hmac.digest(settings.SECRET_KEY.encode(), message, "sha256").hex()


async def check_invitation(db, email, code):
    valid = await db.scalar(select(Invitation.id).where(
        Invitation.digest == fingerprint(code), Invitation.email == email, Invitation.expires > now()
    ))
    if not valid:
        raise HTTPException(404, "invitation_invalid")


async def reserve(db, bucket, stamp, limit, cooldown=0):
    # Insert before selecting so even the first request is serialized across workers.
    insert = sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert
    await db.execute(insert(Challenge).values(
        bucket=bucket, window_start=stamp, sends=0, last_sent=0
    ).on_conflict_do_nothing(index_elements=[Challenge.bucket]))
    row = await db.get(Challenge, bucket, with_for_update=True)
    if stamp >= row.window_start + WINDOW:
        row.window_start, row.sends = stamp, 0
    retry = row.last_sent + cooldown - stamp if cooldown else 0
    if row.sends >= limit:
        retry = max(retry, row.window_start + WINDOW - stamp)
    if retry > 0:
        raise HTTPException(429, "email_code_limit", headers={"Retry-After": str(retry)})
    row.sends += 1
    row.last_sent = stamp
    return row


async def issue(db, data, address):
    if data.invitation_code:
        await check_invitation(db, data.email, data.invitation_code)
    elif not settings.registration_open:
        raise HTTPException(403, "registration_closed")
    if not delivery.smtp_ready():
        raise HTTPException(503, "email_unavailable")

    stamp = now()
    await db.execute(delete(Challenge).where(Challenge.last_sent < stamp - WINDOW))
    await reserve(db, tag("ip", address), stamp, IP_LIMIT)
    bucket = tag("email", data.email.casefold())
    row = await reserve(db, bucket, stamp, 5, RESEND)
    # Invalidate the previous code before sending. No database locks during SMTP.
    nonce = secrets.token_hex(16)
    row.nonce, row.digest, row.expires, row.remaining = nonce, None, None, 0
    existing = await db.scalar(select(User.id).where(User.email == data.email))
    await db.commit()

    receipt = {"retry_after": RESEND, "expires_in": LIFETIME}
    if existing is not None:
        return receipt
    code = f"{secrets.randbelow(1_000_000):06d}"
    title, template = MESSAGES[data.locale]
    result = await delivery.deliver("email", {"recipient": data.email}, title, template.format(code=code))
    if result != "sent":
        raise HTTPException(503, "email_delivery_failed", headers={"Retry-After": str(RESEND)})
    # A late response should never activate a code superseded by a resend.
    await db.execute(update(Challenge).where(Challenge.bucket == bucket, Challenge.nonce == nonce).values(
        digest=tag("code", data.email, data.invitation_code or "", nonce, code),
        expires=now() + LIFETIME, remaining=ATTEMPTS
    ))
    await db.commit()
    return receipt


async def consume(db, email, code, invitation=""):
    bucket = tag("email", email.casefold())
    # The conditional write takes the row lock on PostgreSQL and SQLite. Successful
    # consumption commits with the new user (and membership for invited accounts).
    row = (await db.execute(update(Challenge).where(
        Challenge.bucket == bucket, Challenge.digest.is_not(None),
        Challenge.expires > now(), Challenge.remaining > 0
    ).values(remaining=Challenge.remaining - 1).returning(Challenge.nonce, Challenge.digest))).first()
    if not row or not hmac.compare_digest(row.digest, tag("code", email, invitation, row.nonce, code)):
        await db.commit()
        raise HTTPException(400, "email_code_invalid")
    await db.execute(update(Challenge).where(Challenge.bucket == bucket).values(
        digest=None, nonce=None, remaining=0, expires=None
    ))
