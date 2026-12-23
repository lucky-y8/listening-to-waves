"""Validated destinations and one-shot delivery. Keep credentials out of responses and logs."""
import asyncio
import base64
import hmac
import json
import smtplib
import ssl
import time
from contextlib import closing
from email.message import EmailMessage
from http.client import HTTPSConnection
from typing import Literal
from urllib.parse import urlencode, urlsplit

from pydantic import EmailStr, Field

from listening_ripples.config import settings
from .preferences import Key, PrivateInput

Provider = Literal["feishu", "dingtalk", "wecom", "telegram", "email", "ntfy", "bark", "slack"]


class Feishu(PrivateInput):
    webhook: str = Field(max_length=512, pattern=r"^https://open\.feishu\.cn/open-apis/bot/v2/hook/[A-Za-z0-9_-]+$")
    secret: Key | None = None


class DingTalk(PrivateInput):
    webhook: str = Field(max_length=512, pattern=r"^https://oapi\.dingtalk\.com/robot/send\?access_token=[A-Za-z0-9_-]+$")
    secret: Key | None = None


class WeCom(PrivateInput):
    webhook: str = Field(max_length=512, pattern=r"^https://qyapi\.weixin\.qq\.com/cgi-bin/webhook/send\?key=[A-Za-z0-9_-]+$")


class Telegram(PrivateInput):
    token: str = Field(max_length=256, pattern=r"^[0-9]+:[A-Za-z0-9_-]+$")
    chat_id: str = Field(max_length=64, pattern=r"^(-?[0-9]+|@[A-Za-z0-9_]+)$")


class Email(PrivateInput):
    recipient: EmailStr


class Ntfy(PrivateInput):
    topic: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    token: Key | None = None


class Bark(PrivateInput):
    device_key: str = Field(max_length=256, pattern=r"^[A-Za-z0-9_-]+$")


class Slack(PrivateInput):
    webhook: str = Field(max_length=512, pattern=r"^https://hooks\.slack\.com/services/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+$")


CREDENTIALS = {
    "feishu": Feishu, "dingtalk": DingTalk, "wecom": WeCom, "telegram": Telegram,
    "email": Email, "ntfy": Ntfy, "bark": Bark, "slack": Slack,
}


def smtp_ready():
    return bool(settings.WAVES_SMTP_HOST and settings.WAVES_SMTP_FROM and
                bool(settings.WAVES_SMTP_USER) == bool(settings.WAVES_SMTP_PASSWORD))


def send_email(recipient, title, body):
    mail = EmailMessage()
    mail["From"] = settings.WAVES_SMTP_FROM
    mail["To"] = recipient
    mail["Subject"] = title
    mail.set_content(body)
    context = ssl.create_default_context()
    host, port = settings.WAVES_SMTP_HOST, settings.WAVES_SMTP_PORT
    starttls = settings.WAVES_SMTP_TLS == "starttls"
    connection = (smtplib.SMTP(host, port, timeout=8) if starttls else
                  smtplib.SMTP_SSL(host, port, timeout=8, context=context))
    with connection as smtp:
        if starttls:
            smtp.starttls(context=context)
        if settings.WAVES_SMTP_USER:
            smtp.login(settings.WAVES_SMTP_USER, settings.WAVES_SMTP_PASSWORD.get_secret_value())
        smtp.send_message(mail)


def signature(key, message):
    return base64.b64encode(hmac.digest(key.encode(), message.encode(), "sha256")).decode()


def request_parts(provider, data, title, body):
    text = f"{title}\n{body}"
    headers = {"Content-Type": "application/json; charset=utf-8"}
    url = data.get("webhook")
    secret = data.get("secret")
    if provider == "feishu":
        payload = {"msg_type": "text", "content": {"text": text}}
        if secret:
            stamp = str(int(time.time()))
            payload.update(timestamp=stamp, sign=signature(f"{stamp}\n{secret}", ""))
    elif provider in ("dingtalk", "wecom"):
        payload = {"msgtype": "text", "text": {"content": text}}
        if provider == "dingtalk" and secret:
            stamp = str(int(time.time() * 1000))
            sign = signature(secret, f"{stamp}\n{secret}")
            url += "&" + urlencode({"timestamp": stamp, "sign": sign})
    elif provider == "telegram":
        url = f"https://api.telegram.org/bot{data['token']}/sendMessage"
        payload = {"chat_id": data["chat_id"], "text": text, "link_preview_options": {"is_disabled": True}}
    elif provider == "ntfy":
        url = str(settings.WAVES_NTFY_URL)
        payload = {"topic": data["topic"], "title": title, "message": body}
        if data.get("token"):
            headers["Authorization"] = "Bearer " + data["token"]
    elif provider == "bark":
        url = str(settings.WAVES_BARK_URL).rstrip("/") + "/push"
        payload = {"device_key": data["device_key"], "title": title, "body": body}
    elif provider == "slack":
        payload = {"text": text, "mrkdwn": False, "unfurl_links": False, "unfurl_media": False}
    else:
        raise ValueError("unknown_provider")
    return url, payload, headers


def post(url, payload, headers):
    # Webhook and bot secrets occur in request URLs. Avoid client's URL logging and redirects.
    target = urlsplit(url)
    if target.scheme != "https" or not target.hostname:
        raise ValueError("invalid_endpoint")
    path = target.path or "/"
    if target.query:
        path += "?" + target.query
    with closing(HTTPSConnection(target.hostname, target.port, timeout=8)) as conn:
        conn.request("POST", path, json.dumps(payload, ensure_ascii=False).encode(), headers)
        with conn.getresponse() as response:
            return response.status, response.read(65536)


def accepted(provider, raw):
    if provider == "slack":
        return raw.strip() == b"ok"
    result = json.loads(raw)
    if not isinstance(result, dict):
        return False
    if provider == "feishu":
        return result.get("code", result.get("StatusCode")) == 0
    if provider in ("dingtalk", "wecom"):
        return result.get("errcode") == 0
    if provider == "telegram":
        return result.get("ok") is True
    if provider == "ntfy":
        return bool(result.get("id"))
    if provider == "bark":
        return result.get("code") == 200
    return False


async def deliver(provider, data, title, body):
    """Only stable status codes may cross the transport boundary."""
    try:
        async with asyncio.timeout(20):
            if provider == "email":
                if not smtp_ready():
                    return "smtp_missing"
                await asyncio.to_thread(send_email, data["recipient"], title, body)
                return "sent"
            status, raw = await asyncio.to_thread(post, *request_parts(provider, data, title, body))
            if status in (502,503,504):
                return "temporary"
            if status == 429:
                return "quota"
            if 200 <= status < 300 and accepted(provider, raw):
                return "sent"
            return "push_rejected"
    except (TimeoutError, OSError) as exc:
        return "push_rejected" if isinstance(exc, smtplib.SMTPResponseException) else "push_unreachable"
    except Exception:
        return "push_rejected"
