"""Account-scoped overrides. Neither credentials nor server paths are returned to clients."""
import json
from typing import Annotated

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, SecretStr, StrictBool, field_validator, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from listening_ripples.config import Settings, settings
from listening_ripples.models.monitoring import AccountSettings
from listening_ripples.models.users import User
from listening_ripples.users.dependencies import get_current_active_user, get_db
from .schemas import SOURCES
from . import sources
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


def allowed_urls(provider="llm"):
    urls = settings.WAVES_EMBEDDING_BASE_URLS if provider == "embedding" else settings.WAVES_LLM_BASE_URLS
    return {str(url).rstrip("/"): url for url in urls}


class ModelInput(PrivateInput):
    base_url: str = Field(max_length=2048)
    model: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]*$")
    api_key: Key | None = Field(None, repr=False)

    @field_validator("base_url")
    @classmethod
    def approved(cls, value):
        value = value.rstrip("/")
        if value not in cls.endpoints():
            raise ValueError("invalid_settings")
        return value


class LLMInput(ModelInput):
    @classmethod
    def endpoints(cls):
        return allowed_urls()


class EmbeddingInput(ModelInput):
    dimensions: int = Field(ge=1, le=4096, strict=True)

    @classmethod
    def endpoints(cls):
        return allowed_urls("embedding")


class Changes(PrivateInput):
    embedding: EmbeddingInput | None = Field(None, repr=False)
    xiaohongshu: Key | None = Field(None, repr=False)
    llm: LLMInput | None = Field(None, repr=False)
    douyin: DouyinInput | None = Field(None, repr=False)
    zhihu: Key | None = Field(None, repr=False)
    weibo: Key | None = Field(None, repr=False)
    model: str | None = Field(None, max_length=128, pattern=r"^(@deepseek|@custom|[a-zA-Z0-9._:-]*)$")
    semantic: StrictBool = False
    scheduled: StrictBool = False

    @field_validator("model")
    @classmethod
    def local_models(cls, value):
        if value in ("@deepseek", "@custom"):
            return value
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


def inherits(row):
    # No row (including first login and invitation signup) is personal-only.
    return bool(row and row.inherit_server)


def source_status(row):
    available = configured()
    status = available.copy() if inherits(row) else dict.fromkeys(SOURCES, False)
    if row:
        status["douyin"] |= bool(row.douyin)
        status["zhihu"] |= bool(row.zhihu)
        status["weibo"] |= bool(row.weibo and available["weibo"])
        status["xiaohongshu"] |= bool(row.xiaohongshu and settings.XIAOHONGSHU_SEARCH_URL)
    return status


def apply_embedding(cfg, data):
    endpoint = data["base_url"]
    if endpoint not in allowed_urls("embedding"):
        raise HTTPException(422, "embedding_required")
    cfg.WAVES_DASHSCOPE_EMBEDDING_URL = HttpUrl(endpoint + "/embeddings")
    cfg.WAVES_DASHSCOPE_API_KEY = SecretStr(data["api_key"])
    cfg.WAVES_EMBEDDING_MODEL = data["model"]
    cfg.WAVES_EMBEDDING_DIM = data["dimensions"]


def apply_douyin(cfg, row):
    dy = DouyinInput.model_validate(decrypt(row.owner_id, "douyin", row.douyin))
    cfg.DOUYIN_DEVICE_ID = int(dy.device_id)
    cfg.DOUYIN_CLIENT_TOKEN = SecretStr(dy.token) if dy.token else None
    cfg.DOUYIN_CLIENT_KEY = dy.client_key
    cfg.DOUYIN_CLIENT_SECRET = SecretStr(dy.client_secret) if dy.client_secret else None


def effective(row: AccountSettings | None, run_sources=SOURCES) -> Settings:
    """Take a private snapshot per job. Never mutate the server defaults."""
    cfg = configure_model(settings.model_copy(), row)
    cfg.SCHEDULER_ENABLED = bool(settings.SCHEDULER_ENABLED and row and row.scheduled)
    if not inherits(row):
        cfg.DOUYIN_DEVICE_ID = cfg.DOUYIN_CLIENT_TOKEN = None
        cfg.DOUYIN_CLIENT_KEY = cfg.DOUYIN_CLIENT_SECRET = None
        cfg.ZHIHU_ACCESS_SECRET = cfg.WEIBO_CLI_TOKEN = cfg.XIAOHONGSHU_ACCESS_TOKEN = None
        # A CLI executable can otherwise use the service account's local login.
        if not row or not row.weibo:
            cfg.WEIBO_CLI = None
    if not inherits(row) or row.embedding or not row.semantic:
        cfg.WAVES_DASHSCOPE_API_KEY = None
    if not row:
        return cfg
    if row.semantic and row.embedding:
        try:
            apply_embedding(cfg, decrypt(row.owner_id, "embedding", row.embedding))
        except HTTPException:
            # Preserve collection if a provider is withdrawn or a key has rotated.
            # The grouping worker reports unavailable without contacting another service.
            cfg.WAVES_DASHSCOPE_API_KEY = None
    if "douyin" in run_sources and row.douyin:
        apply_douyin(cfg, row)
    if "zhihu" in run_sources and row.zhihu:
        cfg.ZHIHU_ACCESS_SECRET = SecretStr(decrypt(row.owner_id, "zhihu", row.zhihu))
    if "weibo" in run_sources and row.weibo:
        cfg.WEIBO_CLI_TOKEN = SecretStr(decrypt(row.owner_id, "weibo", row.weibo))
    if "xiaohongshu" in run_sources and row.xiaohongshu:
        cfg.XIAOHONGSHU_ACCESS_TOKEN = SecretStr(decrypt(row.owner_id, "xiaohongshu", row.xiaohongshu))
    return cfg


def configure_model(cfg, row):
    if not inherits(row):
        cfg.WAVES_OLLAMA_MODEL = None
        cfg.WAVES_DEEPSEEK_API_KEY = None
    if row and row.model is not None:
        cfg.WAVES_OLLAMA_MODEL = None if row.model in ("@deepseek", "@custom") else row.model or None
        if row.model == "@custom":
            llm = decrypt(row.owner_id, "llm", row.llm)
            endpoint = allowed_urls().get(llm["base_url"])
            if not endpoint:
                raise HTTPException(503, "cloud_unavailable")
            cfg.WAVES_DEEPSEEK_BASE_URL = endpoint
            cfg.WAVES_DEEPSEEK_API_KEY = SecretStr(llm["api_key"])
            cfg.WAVES_DEEPSEEK_MODEL = llm["model"]
    return cfg


def public_model(row, key):
    if row and getattr(row, key):
        try:
            saved = decrypt(row.owner_id, key, getattr(row, key))
            return {k: saved[k] for k in ("base_url", "model", "dimensions") if k in saved}
        except HTTPException:
            # Allow replacing or clearing credentials after server key rotation.
            return None
    return None


def public(row):
    legacy = inherits(row)
    embedding = public_model(row, "embedding")
    shared_vector = bool(legacy and not row.embedding and settings.WAVES_DASHSCOPE_API_KEY)
    model = row.model if row else None
    return {
        "inherit_server": legacy,
        "llm": public_model(row, "llm"),
        "embedding": embedding,
        "embedding_saved": bool(row and row.embedding),
        "embedding_urls": list(allowed_urls("embedding")),
        "embedding_model": (embedding["model"] if embedding else
                            settings.WAVES_EMBEDDING_MODEL if shared_vector else None),
        "embedding_dimensions": (embedding["dimensions"] if embedding else
                                 settings.WAVES_EMBEDDING_DIM if shared_vector else None),
        "weibo_ready": configured()["weibo"],
        "llm_urls": list(allowed_urls()),
        "xiaohongshu_ready": bool(settings.XIAOHONGSHU_SEARCH_URL),
        "personal": {key: bool(row and getattr(row, key)) for key in SOURCES},
        "defaults": configured() if legacy else dict.fromkeys(SOURCES, False),
        "model": model if legacy else model or "",
        "default_model": settings.WAVES_OLLAMA_MODEL if legacy else None,
        "deepseek_model": settings.WAVES_DEEPSEEK_MODEL if legacy and settings.WAVES_DEEPSEEK_API_KEY else None,
        "semantic": bool(row and row.semantic),
        "scheduled": bool(row and row.scheduled),
        "scheduler_available": settings.SCHEDULER_ENABLED,
        "can_save_keys": bool(settings.WAVES_CONFIG_KEY),
    }


@router.get("")
async def read_settings(db: DB, user: Owner):
    return public(await db.get(AccountSettings, user.id))


def with_saved_key(row, key, value):
    if not value.get("api_key"):
        token = getattr(row, key) if row else None
        previous = decrypt(row.owner_id, key, token) if token else None
        if not previous or previous["base_url"] != value["base_url"]:
            raise HTTPException(422, "embedding_key_required" if key == "embedding" else "llm_key_required")
        value["api_key"] = previous["api_key"]
    return value


@router.post("/douyin/test")
async def test_douyin(db: DB, user: Owner):
    """Probe the saved personal credentials without storing posts or sending alerts."""
    row = await db.get(AccountSettings, user.id)
    if not row or not row.douyin:
        return {"status": "unconfigured"}
    cfg = settings.model_copy()
    apply_douyin(cfg, row)
    await db.commit()
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        try:
            posts = await sources.fetch(client, "douyin", "春天", cfg)
        except sources.SourceError as exc:
            return {"status": str(exc)}
    return {"status": "ok", "received": len(posts)}


@router.post("/embedding/test")
async def test_embedding(data: EmbeddingInput, db: DB, user: Owner):
    from .semantic import embed

    row = await db.get(AccountSettings, user.id)
    cfg = settings.model_copy()
    apply_embedding(cfg, with_saved_key(row, "embedding", data.model_dump()))
    await db.commit()
    try:
        async with httpx.AsyncClient(trust_env=False) as client:
            vector = (await embed(client, cfg, ["Waves embedding test"]))[0]
    except (httpx.HTTPError, ValueError, TypeError, IndexError, KeyError, OverflowError):
        raise HTTPException(422, "embedding_failed") from None
    return {"dimensions": len(vector)}


@router.patch("")
async def change_settings(changes: Changes, db: DB, user: Owner):
    row = await db.get(AccountSettings, user.id, with_for_update=True)
    if changes.model == "@deepseek" and not (inherits(row) and settings.WAVES_DEEPSEEK_API_KEY):
        raise HTTPException(503, "cloud_unavailable")
    if not row:
        row = AccountSettings(owner_id=user.id)
        db.add(row)
    for key, value in changes.model_dump(exclude_unset=True).items():
        if key in ("embedding", "llm") and value is not None:
            value = encrypt(user.id, key, with_saved_key(row, key, value))
        if key in SOURCES and value is not None:
            value = encrypt(user.id, key, value)
        setattr(row, key, value)
    if "embedding" in changes.model_fields_set and changes.embedding is None:
        row.semantic = False
    if changes.semantic:
        if row.embedding:
            saved = decrypt(row.owner_id, "embedding", row.embedding)
            if saved["base_url"] not in allowed_urls("embedding"):
                raise HTTPException(422, "embedding_required")
        elif not (inherits(row) and settings.WAVES_DASHSCOPE_API_KEY):
            raise HTTPException(422, "embedding_required")
    if row.model == "@custom" and not row.llm:
        if changes.model == "@custom":
            raise HTTPException(422, "llm_key_required")
        row.model = ""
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
