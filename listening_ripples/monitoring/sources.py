"""Small, bounded searches using platform interfaces and approved data providers."""
import asyncio
import json
import os
import re
import subprocess
import time
from email.utils import parsedate_to_datetime
from functools import lru_cache
from hashlib import sha256
from html import unescape

import httpx

from listening_ripples.config import Settings, settings
from .engagement import counter_fields
from .regions import post_region
from .schemas import Comment, Post, Source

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
        "xiaohongshu": bool(s.XIAOHONGSHU_SEARCH_URL and s.XIAOHONGSHU_ACCESS_TOKEN),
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


async def douyin_page(client, keyword, cfg, cursor=0):
    token = token_cache(cfg.DOUYIN_CLIENT_KEY, cfg.DOUYIN_CLIENT_SECRET)
    access = await token.get(client, cfg)
    payload = body(await client.get(
        DOUYIN + "/dy_open_api/v1/search/video/",
        headers={"access-token": access, "Content-Type": "application/json"},
        params={"keyword": keyword, "device_id": cfg.DOUYIN_DEVICE_ID,
                "sort_type": 2, "count": 10, "cursor": cursor},
    ))
    if str(payload["err_no"]) in {"28001003", "28001008"} and access == token.value:
        token.expires = 0
    if str(payload["err_no"]) == "28001018":
        raise SourceError("douyin_permission")
    checked(payload["err_no"])
    page = payload["data"]["data"]
    rows = page["video_list"]
    posts = [Post(source="douyin", external_id=str(row["item_id"]), region=post_region(row),
                 text=join_text(row.get("title"), row.get("high_quality_text")),
                 author=row.get("nickname"), published_at=row.get("create_time"),
                 url=row.get("link") or None, **counter_fields(row)) for row in rows[:10]]
    next_cursor = page.get("cursor") if page.get("has_more") else None
    if next_cursor is not None and (not isinstance(next_cursor, int) or next_cursor == cursor):
        raise SourceError("invalid_cursor")
    return posts, next_cursor, "has_more" in page


async def douyin(client, keyword, cfg):
    posts, _, _ = await douyin_page(client, keyword, cfg)
    return posts


def zhihu_featured(rows) -> list[Comment]:
    """Zhihu search only guarantees Content for each optional featured comment."""
    if not isinstance(rows, list):
        return []
    comments = {}
    for row in rows:
        content = row.get("Content") if isinstance(row, dict) else None
        if not isinstance(content, str):
            continue
        plain = re.sub(r"</?(?:em|b|strong|span|i|a)\b[^>]*>", "", content, flags=re.I)
        plain = re.sub(r"</?(?:br|p)\b[^>]*>", " ", plain, flags=re.I)
        text = " ".join(unescape(plain).replace("\x00", "").split())
        if not text or len(text) > 4000 or re.search(r"[\ud800-\udfff]", text):
            continue
        # Both personal and workspace storage scope IDs to a post. A search
        # result can change order or repeat a snippet without supplying an ID.
        key = "zhihu:featured:" + sha256(text.encode()).hexdigest()
        if key not in comments:
            comments[key] = Comment(external_id=key, text=text)
        if len(comments) >= 100:
            break
    return list(comments.values())


async def zhihu(client, keyword, cfg):
    payload = body(await client.get(
        ZHIHU,
        headers={"Authorization": "Bearer " + cfg.ZHIHU_ACCESS_SECRET.get_secret_value(),
                 "X-Request-Timestamp": str(int(time.time())), "Content-Type": "application/json"},
        params={"Query": keyword, "Count": 10, "SortBy": "CreateTime:desc"},
    ))
    checked(payload["Code"])
    return [Post(source="zhihu", external_id=f"{row['ContentType']}:{row['ContentID']}",
                 comment_items=zhihu_featured(row.get("CommentInfoList")),
                 text=join_text(row.get("Title"), row.get("ContentText")), region=post_region(row),
                 author=row.get("AuthorName"), published_at=row.get("CreateTime") or row.get("EditTime"),
                 url=row.get("Url") or None, **counter_fields(row)) for row in payload["Data"]["Items"][:10]]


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
            author=(row.get("user") or {}).get("screen_name"), region=post_region(row), **counter_fields(row),
        ))
    return posts


async def xiaohongshu(client, keyword, cfg):
    """The operator supplies the HTTPS adapter for their licensed note search feed."""
    payload = body(await client.get(
        str(cfg.XIAOHONGSHU_SEARCH_URL), params={"keyword": keyword, "limit": 10},
        headers={"Authorization": "Bearer " + cfg.XIAOHONGSHU_ACCESS_TOKEN.get_secret_value()},
        follow_redirects=False,
    ))
    if payload.get("code") not in (None, 200, "200"):
        checked(payload["code"])
    rows = payload.get("data", payload)["items"]
    if not isinstance(rows, list):
        raise SourceError("invalid_data")
    posts = []
    for row in rows[:10]:
        note = row.get("note_card") or row
        nid = row.get("note_id") or row.get("id") or note.get("note_id")
        if not isinstance(nid, (str, int)) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,200}", str(nid)):
            raise SourceError("invalid_data")
        title = note.get("title") or note.get("display_title")
        description = note.get("desc") or note.get("text")
        text = "\n".join(dict.fromkeys(s for s in (title, description) if s))
        author = note.get("author") or (note.get("user") or {}).get("nickname")
        stamp = note.get("published_at")
        if isinstance(stamp, int) and stamp > 10**12:
            stamp //= 1000
        posts.append(Post(source="xiaohongshu", external_id=str(nid), text=text[:20000],
                          author=author, published_at=stamp, region=post_region(note, row),
                          **counter_fields(note, row),
                          url=note.get("url") or f"https://www.xiaohongshu.com/explore/{nid}"))
    return posts


async def fetch(client: httpx.AsyncClient, source: Source, keyword: str,
                cfg: Settings = settings) -> list[Post]:
    if not configured(cfg)[source]:
        raise SourceError("unconfigured")
    try:
        if source == "weibo":
            return await asyncio.to_thread(weibo, keyword, cfg)
        return await {"douyin": douyin, "zhihu": zhihu, "xiaohongshu": xiaohongshu}[source](client, keyword, cfg)
    except (httpx.HTTPError, OSError, subprocess.TimeoutExpired):
        raise SourceError("network_error") from None
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, IndexError):
        raise SourceError("invalid_data") from None
