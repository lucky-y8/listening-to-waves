"""Small, bounded searches using only the platforms' official interfaces."""
import asyncio
import json
import os
import subprocess
import time
from email.utils import parsedate_to_datetime
from functools import lru_cache

import httpx

from listening_ripples.config import Settings, settings
from .schemas import Post, Source

DOUYIN = "https://open.douyin.com"
ZHIHU = "https://developer.zhihu.com/api/v1/content/zhihu_search"


class SourceError(Exception):
    """Only fixed error codes may cross the boundary into storage and the UI."""


def configured(s: Settings = settings) -> dict[str, bool]:
    cli = s.WEIBO_CLI
    return {
        "douyin": bool(s.DOUYIN_DEVICE_ID and (
            s.DOUYIN_CLIENT_TOKEN or (s.DOUYIN_CLIENT_KEY and s.DOUYIN_CLIENT_SECRET)
        )),
        "zhihu": bool(s.ZHIHU_ACCESS_SECRET),
        "weibo": bool(cli and cli.is_absolute() and cli.is_file()
                      and cli.suffix.lower() not in {".cmd", ".bat"}),
    }


def checked(code):
    if code in (0, "0"):
        return
    if str(code) in {"20001", "28001003", "28001008", "28001014", "28001018",
                     "10003", "10013", "401", "403"}:
        raise SourceError("denied")
    if str(code) in {"30001", "28003017", "429"}:
        raise SourceError("quota")
    raise SourceError("platform_error")


def body(response: httpx.Response) -> dict:
    if response.is_error:
        checked(response.status_code)
    response.raise_for_status()
    return response.json()


class DouyinToken:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.value = ""
        self.expires = 0

    async def get(self, client, cfg):
        if cfg.DOUYIN_CLIENT_TOKEN:
            return cfg.DOUYIN_CLIENT_TOKEN.get_secret_value()
        async with self.lock:
            if self.expires <= time.monotonic():
                payload = body(await client.post(DOUYIN + "/oauth/client_token/", json={
                    "grant_type": "client_credential",
                    "client_key": cfg.DOUYIN_CLIENT_KEY,
                    "client_secret": cfg.DOUYIN_CLIENT_SECRET.get_secret_value(),
                }))["data"]
                checked(payload["error_code"])
                self.value = payload["access_token"]
                self.expires = time.monotonic() + max(int(payload["expires_in"]) - 120, 0)
            return self.value


@lru_cache(maxsize=64)
def token_cache(client_key, client_secret):
    # Credentials from different accounts must never reuse an unrelated app token.
    return DouyinToken()


def join_text(*parts):
    return "\n".join(dict.fromkeys(s.strip() for s in parts if s and s.strip()))[:20000]


async def douyin(client, keyword, cfg):
    token = token_cache(cfg.DOUYIN_CLIENT_KEY, cfg.DOUYIN_CLIENT_SECRET)
    access = await token.get(client, cfg)
    payload = body(await client.get(
        DOUYIN + "/dy_open_api/v1/search/video/",
        headers={"access-token": access, "Content-Type": "application/json"},
        params={"keyword": keyword, "device_id": cfg.DOUYIN_DEVICE_ID,
                "sort_type": 2, "count": 10, "cursor": 0},
    ))
    if str(payload["err_no"]) in {"28001003", "28001008"} and access == token.value:
        token.expires = 0
    checked(payload["err_no"])
    rows = payload["data"]["data"]["video_list"]
    return [Post(source="douyin", external_id=str(row["item_id"]),
                 text=join_text(row.get("title"), row.get("high_quality_text")),
                 author=row.get("nickname"), published_at=row.get("create_time"),
                 url=row.get("link") or None) for row in rows[:10]]


async def zhihu(client, keyword, cfg):
    payload = body(await client.get(
        ZHIHU,
        headers={"Authorization": "Bearer " + cfg.ZHIHU_ACCESS_SECRET.get_secret_value(),
                 "X-Request-Timestamp": str(int(time.time())), "Content-Type": "application/json"},
        params={"Query": keyword, "Count": 10, "SortBy": "CreateTime:desc"},
    ))
    checked(payload["Code"])
    return [Post(source="zhihu", external_id=f"{row['ContentType']}:{row['ContentID']}",
                 text=join_text(row.get("Title"), row.get("ContentText")),
                 author=row.get("AuthorName"), published_at=row.get("CreateTime") or row.get("EditTime"),
                 url=row.get("Url") or None) for row in payload["Data"]["Items"][:10]]


def weibo(keyword: str, cfg: Settings) -> list[Post]:
    # Use the native official executable. Never interpolate the search term into a shell.
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PATH", "SYSTEMROOT",
        "LANG", "XDG_CONFIG_HOME", "DBUS_SESSION_BUS_ADDRESS", "TMP", "TEMP",
    }}
    if cfg.WEIBO_CLI_TOKEN:
        env["WEIBO_CLI_TOKEN"] = cfg.WEIBO_CLI_TOKEN.get_secret_value()
    result = subprocess.run(
        [str(cfg.WEIBO_CLI), "search", "statuses/limited", "--q=" + keyword, "--output", "json"],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=20, env=env, check=False,
    )
    if result.returncode:
        raise SourceError("cli_error")
    rows = json.loads(result.stdout)
    for key in ("data", "statuses"):
        if isinstance(rows, dict):
            if rows.get("error_code"):
                checked(rows["error_code"])
            rows = rows.get(key, rows)
    if not isinstance(rows, list):
        raise SourceError("invalid_data")
    posts = []
    for row in rows[:10]:
        mid = str(row.get("idstr") or row["id"])
        created = row.get("created_at")
        if isinstance(created, str) and not created.isdigit():
            created = int(parsedate_to_datetime(created).timestamp())
        posts.append(Post(
            source="weibo", external_id=mid, text=(row.get("text_raw") or row["text"])[:20000],
            url="https://m.weibo.cn/detail/" + mid, published_at=created,
            author=(row.get("user") or {}).get("screen_name"),
        ))
    return posts


async def fetch(client: httpx.AsyncClient, source: Source, keyword: str,
                cfg: Settings = settings) -> list[Post]:
    if not configured(cfg)[source]:
        raise SourceError("unconfigured")
    try:
        if source == "weibo":
            return await asyncio.to_thread(weibo, keyword, cfg)
        return await {"douyin": douyin, "zhihu": zhihu}[source](client, keyword, cfg)
    except (httpx.HTTPError, OSError, subprocess.TimeoutExpired):
        raise SourceError("network_error") from None
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, IndexError):
        raise SourceError("invalid_data") from None
