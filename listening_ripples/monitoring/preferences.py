"""Account-scoped overrides. Neither credentials nor server paths are returned to clients."""
import json
from typing import Annotated

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, field_validator, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from listening_ripples.config import Settings, settings
from listening_ripples.models.monitoring import AccountSettings
from listening_ripples.models.users import User
from listening_ripples.users.dependencies import get_current_active_user, get_db
from .schemas import SOURCES
from .sources import configured


class PrivateRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def sanitized(request):
            try:
                response = await handle(request)
            except RequestValidationError:
                # FastAPI's normal 422 response includes rejected input values.
                raise HTTPException(422, "invalid_settings") from None
            response.headers["Cache-Control"] = "no-store"
            return response

        return sanitized


router = APIRouter(prefix="/settings", tags=["settings"], route_class=PrivateRoute)
DB = Annotated[AsyncSession, Depends(get_db)]
Owner = Annotated[User, Depends(get_current_active_user)]
Key = Annotated[str, Field(min_length=1, max_length=4096, pattern=r"^[!-~]+$")]


class PrivateInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)


class DouyinInput(PrivateInput):
    # JSON numbers would lose precision for real device IDs in browsers.
    device_id: str = Field(pattern=r"^[1-9][0-9]{0,18}$")
    token: Key | None = Field(None, repr=False)
    client_key: Key | None = Field(None, repr=False)
    client_secret: Key | None = Field(None, repr=False)

    @model_validator(mode="after")
    def validate_pair(self):
        if int(self.device_id) > 2**63 - 1:
            raise ValueError("invalid_device")
        if self.token:
            if self.client_key or self.client_secret:
                raise ValueError("ambiguous_credentials")
        elif not (self.client_key and self.client_secret):
            raise ValueError("missing_credentials")
        return self


class Changes(PrivateInput):
    douyin: DouyinInput | None = Field(None, repr=False)
    zhihu: Key | None = Field(None, repr=False)
    weibo: Key | None = Field(None, repr=False)
    model: str | None = Field(None, max_length=128, pattern=r"^[a-zA-Z0-9._:-]*$")
    scheduled: StrictBool = True

    @field_validator("model")
    @classmethod
    def local_models(cls, value):
        if value and (not value[0].isalnum() or value.lower().endswith(("-cloud", ":cloud"))):
            raise ValueError("invalid_model")
        return value


def cipher():
    try:
        if settings.WAVES_CONFIG_KEY:
            return Fernet(settings.WAVES_CONFIG_KEY.get_secret_value().encode())
    except ValueError:
        pass
    raise HTTPException(503, "config_key_missing")


def encrypt(owner_id, provider, value):
    raw = json.dumps([owner_id, provider, value]).encode()
    return cipher().encrypt(raw).decode()


def decrypt(owner_id, provider, token):
    try:
        uid, origin, data = json.loads(cipher().decrypt(token))
        if (uid, origin) != (owner_id, provider):
            raise InvalidToken()
        return data
    except (InvalidToken, ValueError, TypeError):
        raise HTTPException(503, "config_key_invalid") from None


def effective(row: AccountSettings | None) -> Settings:
    """Take a private snapshot per job. Never mutate the server defaults."""
    if not row:
        return settings
    cfg = settings.model_copy()
    if row.douyin:
        dy = DouyinInput.model_validate(decrypt(row.owner_id, "douyin", row.douyin))
        cfg.DOUYIN_DEVICE_ID = int(dy.device_id)
        cfg.DOUYIN_CLIENT_TOKEN = SecretStr(dy.token) if dy.token else None
        cfg.DOUYIN_CLIENT_KEY = dy.client_key
        cfg.DOUYIN_CLIENT_SECRET = SecretStr(dy.client_secret) if dy.client_secret else None
    if row.zhihu:
        cfg.ZHIHU_ACCESS_SECRET = SecretStr(decrypt(row.owner_id, "zhihu", row.zhihu))
    if row.weibo:
        cfg.WEIBO_CLI_TOKEN = SecretStr(decrypt(row.owner_id, "weibo", row.weibo))
    if row.model is not None:
        cfg.WAVES_OLLAMA_MODEL = row.model or None
    cfg.SCHEDULER_ENABLED = settings.SCHEDULER_ENABLED and row.scheduled
    return cfg


def public(row):
    return {
        "personal": {key: bool(row and getattr(row, key)) for key in SOURCES},
        "defaults": configured(),
        "model": row.model if row else None,
        "default_model": settings.WAVES_OLLAMA_MODEL,
        "scheduled": row.scheduled if row else True,
        "scheduler_available": settings.SCHEDULER_ENABLED,
        "can_save_keys": bool(settings.WAVES_CONFIG_KEY),
    }


@router.get("")
async def read_settings(db: DB, user: Owner):
    return public(await db.get(AccountSettings, user.id))


@router.patch("")
async def change_settings(changes: Changes, db: DB, user: Owner):
    row = await db.get(AccountSettings, user.id, with_for_update=True)
    if not row:
        row = AccountSettings(owner_id=user.id)
        db.add(row)
    for key, value in changes.model_dump(exclude_unset=True).items():
        if key in SOURCES and value is not None:
            value = encrypt(user.id, key, value)
        setattr(row, key, value)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "busy") from None
    return public(row)


@router.get("/models")
async def available_models(user: Owner):
    # The server controls the destination. This request never pulls or runs a model.
    url = httpx.URL(str(settings.WAVES_OLLAMA_URL)).copy_with(path="/api/tags", query=None)
    try:
        async with httpx.AsyncClient(timeout=4, trust_env=False) as client:
            payload = (await client.get(url)).raise_for_status().json()
            return [item["name"] for item in payload["models"]
                    if not item.get("remote_host") and not item["name"].lower().endswith(("-cloud", ":cloud"))]
    except (httpx.HTTPError, TypeError, KeyError, AttributeError, ValueError):
        raise HTTPException(503, "model_offline") from None
