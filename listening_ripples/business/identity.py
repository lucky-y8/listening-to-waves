"""Password login second factor and token invalidation."""

import base64
import os

from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor import InvalidToken
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from fastapi import APIRouter
from pydantic import Field
from sqlalchemy import update

from listening_ripples.monitoring.preferences import (
    DB,
    Owner,
    PrivateInput,
    PrivateRoute,
    decrypt,
    encrypt,
)

from .core import require
from .models import Security, now

router = APIRouter(prefix="/account", route_class=PrivateRoute)


def valid(secret, code, stamp):
    try:
        TOTP(base64.b32decode(secret), 6, SHA1(), 30).verify(code.encode(), stamp)
        return True
    except InvalidToken:
        return False


async def authenticate(db, user, password_ok, code):
    stamp = now()
    state = await db.get(Security, user.id, with_for_update=True)
    if not state:
        state = Security(user_id=user.id)
        db.add(state)
        await db.flush()
    require(stamp >= state.blocked_until, "login_cooldown", 429)
    ok = password_ok
    if ok and state.otp:
        require(code, "mfa_required", 401)
        ok = stamp // 30 > state.last_step and valid(decrypt(user.id, "totp", state.otp), code or "", stamp)
    if not ok:
        state.failures += 1
        if state.failures >= 6:
            state.failures = 0
            state.blocked_until = stamp + 300
        await db.commit()
        require(False, "invalid_credentials", 401)
    if state.otp:
        state.last_step = stamp // 30
    state.failures = state.blocked_until = 0
    await db.flush()
    return state.version


async def revoke(db, user_id):
    result = await db.execute(
        update(Security).where(Security.user_id == user_id).values(version=Security.version + 1)
    )
    if not result.rowcount:
        db.add(Security(user_id=user_id, version=1))


class Code(PrivateInput):
    challenge: str = Field(max_length=2048)
    code: str = Field(pattern=r"^[0-9]{6}$")


@router.post("/enroll")
async def enroll(db: DB, user: Owner):
    state = await db.get(Security, user.id)
    require(not state or not state.otp, "already_enrolled", 409)
    secret = base64.b32encode(os.urandom(20)).decode()
    return {"secret": secret, "challenge": encrypt(user.id, "enroll", [now(), secret])}


@router.post("/confirm")
async def confirm(data: Code, db: DB, user: Owner):
    stamp, secret = decrypt(user.id, "enroll", data.challenge)
    require(now() - stamp < 300 and valid(secret, data.code, now()), "invalid_code", 422)
    result = await db.execute(
        update(Security)
        .where(Security.user_id == user.id, Security.otp.is_(None))
        .values(otp=encrypt(user.id, "totp", secret), version=Security.version + 1, last_step=now() // 30)
    )
    require(result.rowcount, "already_enrolled", 409)
    await db.commit()
    return {"reauthenticate": True}


@router.post("/logout")
async def logout(db: DB, user: Owner):
    await revoke(db, user.id)
    await db.commit()
    return {"signed_out": True}
