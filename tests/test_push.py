"""Offline provider protocol, schedule and message tests."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from pydantic import SecretStr

from listening_ripples.config import settings
from listening_ripples.monitoring import delivery
from listening_ripples.monitoring.push import Schedule, next_send
from listening_ripples.workers.push import digest


class Delivery(unittest.IsolatedAsyncioTestCase):
    def test_daily_and_interval(self):
        self.assertEqual(next_send(Schedule(interval_minutes=15), 100), 1000)
        # 09:00 UTC+8 is 01:00 UTC. A run at the exact target schedules tomorrow.
        plan = Schedule(daily_at="09:00")
        self.assertEqual(next_send(plan, 3599), 3600)
        self.assertEqual(next_send(plan, 3600), 86400 + 3600)
        self.assertEqual(next_send(Schedule(daily_at="00:00"), 0), 16 * 3600)

    def test_digest_limits_untrusted_text(self):
        row = SimpleNamespace(risk=3, source="weibo", keyword="@all", total=40,
                              summary="<!channel>\n" + "🎧" * 400)
        for lang in ("zh", "en", "ja"):
            title, body = digest(Schedule(locale=lang), [row]*5)
            self.assertIn("40", title)
            self.assertNotIn("<!", body)
            self.assertNotIn("@all", body)
            self.assertLessEqual(len(f"{title}\n{body}".encode()), 2048)

    async def test_http_providers(self):
        cases = {
            "feishu": (dict(webhook="https://open.feishu.cn/open-apis/bot/v2/hook/private", secret="signing"), {"code": 0}),
            "dingtalk": (dict(webhook="https://oapi.dingtalk.com/robot/send?access_token=private", secret="signing"), {"errcode": 0}),
            "wecom": (dict(webhook="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=private"), {"errcode": 0}),
            "telegram": (dict(token="123:private", chat_id="-123"), {"ok": True}),
            "ntfy": (dict(topic="private", token="token"), {"id": "mock"}),
            "bark": (dict(device_key="private"), {"code": 200}),
            "slack": (dict(webhook="https://hooks.slack.com/services/T/B/private"), b"ok"),
        }
        for name, (data, reply) in cases.items():
            raw = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
            with self.subTest(name=name), patch.object(delivery, "post", return_value=(200, raw)) as post, \
                    patch.object(delivery.time, "time", return_value=1700000000):
                data = delivery.CREDENTIALS[name].model_validate(data).model_dump()
                self.assertEqual(await delivery.deliver(name, data, "简报", "内容"), "sent")
                url, payload, headers = post.call_args.args
                if name == "feishu":
                    self.assertEqual(payload["sign"], "XSEd7OqmaP7OLFCNj5hMOjbheDYizDY38f45ce/3DUg=")
                    self.assertEqual(payload["content"]["text"], "简报\n内容")
                if name == "dingtalk":
                    query = parse_qs(urlsplit(url).query)
                    self.assertEqual(query["timestamp"], ["1700000000000"])
                    self.assertEqual(query["sign"], ["rjOtg2xaIPY+prN4PxW4lwPI91BFOLMpJiLg2sbJHfE="])
                if name in ("wecom", "dingtalk"):
                    self.assertEqual(payload["text"]["content"], "简报\n内容")
                if name == "telegram":
                    self.assertEqual(payload["chat_id"], "-123")
                    self.assertEqual(url, "https://api.telegram.org/bot123:private/sendMessage")
                if name == "ntfy":
                    self.assertEqual(headers["Authorization"], "Bearer token")
                    self.assertEqual(payload, dict(topic="private", title="简报", message="内容"))
                if name == "bark":
                    self.assertTrue(url.endswith("/push"))
                    self.assertEqual(payload["device_key"], "private")
                if name == "slack":
                    self.assertFalse(payload["mrkdwn"])
                post.return_value = (200, b'{"code":1,"errcode":1,"ok":false,"error":"private"}')
                self.assertEqual(await delivery.deliver(name, data, "t", "b"), "push_rejected")
                post.return_value = (429, b"private")
                self.assertEqual(await delivery.deliver(name, data, "t", "b"), "quota")
                post.side_effect = TimeoutError("private")
                self.assertEqual(await delivery.deliver(name, data, "t", "b"), "push_unreachable")

    async def test_smtp(self):
        data = {"recipient": "user@example.org"}
        with patch.object(settings, "WAVES_SMTP_HOST", None):
            self.assertEqual(await delivery.deliver("email", data, "test", "text"), "smtp_missing")
        for mode, client in (("starttls", "SMTP"), ("ssl", "SMTP_SSL")):
            with patch.multiple(settings, WAVES_SMTP_HOST="example.org", WAVES_SMTP_FROM="from@example.org",
                                WAVES_SMTP_USER="user", WAVES_SMTP_PASSWORD=SecretStr("secret"), WAVES_SMTP_TLS=mode), \
                    patch.object(delivery.smtplib, client) as connect:
                self.assertEqual(await delivery.deliver("email", data, "简报", "你好"), "sent")
                smtp = connect.return_value.__enter__.return_value
                self.assertEqual(smtp.starttls.called, mode == "starttls")
                smtp.login.assert_called_once_with("user", "secret")
                mail = smtp.send_message.call_args.args[0]
                self.assertEqual(str(mail["To"]), data["recipient"])
                self.assertEqual(str(mail["Subject"]), "简报")
                self.assertEqual(mail.get_content().strip(), "你好")
