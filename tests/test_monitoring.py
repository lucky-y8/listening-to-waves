"""Offline workflow tests. No external APIs, model servers or user databases."""
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr

tmp = tempfile.TemporaryDirectory()
os.environ.update(
    WAVES_CONFIG_KEY=Fernet.generate_key().decode(),
    DATABASE_URL="sqlite+aiosqlite:///" + (Path(tmp.name) / "test.db").as_posix(),
    ENVIRONMENT="local", SCHEDULER_ENABLED="false", ADMIN_USER_IDS="[]", ALLOW_REGISTRATION="true",
)
from listening_ripples.config import settings
from listening_ripples.main import app
from listening_ripples.monitoring import delivery, sources
from listening_ripples.monitoring.analysis import analyze, rules
from listening_ripples.monitoring.schemas import Post
from listening_ripples.workers.scheduler import run_due
from listening_ripples.workers.push import run_due_pushes

BASE = "/api/v1/monitors"
PUSH = "/api/v1/settings/push"
TASK = dict(keyword="海岬 🎧", sources=["zhihu", "weibo", "douyin"], threshold=2)
POST = dict(source="zhihu", external_id="a1", text="=客服投诉，要求退款 🎧", author="@name")


def tearDownModule():
    tmp.cleanup()


class Monitoring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app).__enter__()
        cls.addClassCleanup(cls.client.__exit__, None, None, None)
        for name in ("a", "b"):
            body = dict(email=name + "@example.org", password="temporary-password")
            r = cls.client.post("/api/v1/users/register", json=body)
            assert r.status_code == 201, r.text
            token = cls.client.post("/api/v1/users/login", json=body).json()["access_token"]
            setattr(cls, name, {"Authorization": "Bearer " + token})

    def setUp(self):
        self.patches = patch.multiple(settings, WAVES_OLLAMA_MODEL=None, WEIBO_CLI=None,
                                      DOUYIN_DEVICE_ID=None, ZHIHU_ACCESS_SECRET=None)
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.client.headers.update(self.a)
        r = self.client.post(BASE, json=TASK)
        self.assertEqual(r.status_code, 201, r.text)
        self.url = BASE + "/" + str(r.json()["id"])

    def test_dashboard_and_unread_counts_are_private(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/app.js").status_code, 200)
        self.client.post(self.url + "/import", json=[POST]).raise_for_status()
        mine = self.client.get(BASE).json()
        mid = self.url.rsplit("/", 1)[-1]
        self.assertEqual(mine["unread"][mid], 1)
        self.assertEqual(set(mine["sources"]), set(TASK["sources"]))
        self.assertNotIn("owner_id", mine["monitors"][0])
        other = self.client.get(BASE, headers=self.b).json()
        self.assertEqual(other["monitors"], [])
        self.assertEqual(other["unread"], {})

    def test_import_report_filters_and_alerts(self):
        posts = [POST, POST, dict(POST, text="Great product!", source="weibo"),
                 dict(POST, text="サポートが便利です", source="douyin")]
        for added in (3, 0):
            res = self.client.post(self.url + "/import", json=posts)
            self.assertEqual(res.json()["results"]["import"]["added"], added)
        stats = self.client.get(self.url + "/overview").json()
        self.assertEqual((stats["total"], stats["unread"], len(stats["trend"])), (3, 1, 7))
        self.assertEqual(stats["languages"], ["en", "ja", "zh"])
        self.assertEqual(self.client.get(self.url + "/overview?source=weibo&language=en").json()["total"], 1)
        data = self.client.get(self.url + "/report.csv?locale=ja&alerts=true").content.decode("utf-8-sig")
        self.assertIn("キーワード", data)
        self.assertIn("'=客服投诉", data)
        self.assertIn("'@name", data)
        self.assertNotIn("Great", data)
        aid = self.client.get(self.url + "/overview?unread=true").json()["items"][0]["alert_id"]
        ack = self.url + f"/alerts/{aid}/read"
        self.assertEqual(self.client.post(ack, headers=self.b).status_code, 404)
        self.assertEqual(self.client.post(ack).status_code, 204)
        self.assertEqual(self.client.get(self.url + "/overview?unread=true").json()["total"], 0)
        self.assertEqual(self.client.delete(self.url).status_code, 204)
        self.assertEqual(self.client.get(self.url + "/overview").status_code, 404)

    def test_isolation_and_validation(self):
        self.assertEqual(self.client.get("/api/v1/users/").status_code, 403)
        self.assertEqual(self.client.put("/api/v1/users/me", json=dict(is_active=False)).status_code, 422)
        for method, suffix in [("GET", "/overview"), ("GET", "/report.csv"),
                               ("POST", "/run"), ("DELETE", "")]:
            self.assertEqual(self.client.request(method, self.url + suffix, headers=self.b).status_code, 404)
        for body in ([], [POST] * 31, [dict(POST, url="javascript:alert()")]):
            self.assertEqual(self.client.post(self.url + "/import", json=body).status_code, 422)
        self.assertEqual(self.client.post(BASE, json=dict(TASK, interval_minutes=1)).status_code, 422)
        self.assertEqual(self.client.put(self.url, json=dict(TASK, keyword="other")).status_code, 409)

    def test_missing_permissions_and_scheduled_collection(self):
        result = self.client.post(self.url + "/run").json()
        self.assertTrue(all(x["status"] == "unconfigured" for x in result["results"].values()))
        self.assertEqual(self.client.put(self.url, json=dict(TASK, enabled=True)).status_code, 200)

        async def fake_fetch(client, source, keyword, cfg):
            if source != "zhihu":
                raise sources.SourceError("quota")
            return [Post(**POST)]

        with patch.object(sources, "fetch", new=AsyncMock(side_effect=fake_fetch)) as fetch:
            self.client.portal.call(run_due)
            self.client.portal.call(run_due)
            self.assertEqual(fetch.await_count, 3)
            r = self.client.post(self.url + "/run").json()["results"]
            self.assertEqual(r["zhihu"]["added"], 0)
            self.assertEqual(r["douyin"]["status"], "quota")
        self.assertEqual(self.client.get(self.url + "/overview").json()["total"], 1)

    def test_preferences_are_private_and_used_by_collection(self):
        url = "/api/v1/settings"
        self.addCleanup(self.client.patch, url, json=dict(zhihu=None, douyin=None, weibo=None,
                                                         model=None, scheduled=True))
        dy = {"device_id": "8241677744935186821", "client_key": "private-key",
              "client_secret": "private-secret"}
        update = dict(zhihu="private-zhihu", weibo="private-weibo", douyin=dy,
                      scheduled=False, model="qwen3.5:9b")
        saved = self.client.patch(url, json=update).raise_for_status()
        self.assertEqual(saved.headers["cache-control"], "no-store")
        self.assertNotIn("private-", saved.text)
        mine = self.client.get(url).raise_for_status()
        self.assertNotIn("private-", mine.text)
        self.assertTrue(all(mine.json()["personal"].values()))
        self.assertFalse(any(self.client.get(url, headers=self.b).json()["personal"].values()))
        self.assertFalse(self.client.get(BASE, headers=self.b).json()["sources"]["zhihu"])
        with closing(sqlite3.connect(Path(tmp.name) / "test.db")) as conn:
            stored = conn.execute("SELECT douyin, zhihu, weibo FROM account_settings WHERE zhihu IS NOT NULL").fetchone()
            self.assertNotIn("private-", str(stored))

        self.client.put(self.url, json=dict(TASK, enabled=True)).raise_for_status()
        with patch.object(sources, "fetch", new=AsyncMock(return_value=[])) as fetch:
            self.client.portal.call(run_due)
            self.assertFalse(any(c.args[2] == TASK["keyword"] for c in fetch.await_args_list))
            self.client.post(self.url + "/run").raise_for_status()
            cfg = fetch.await_args.args[3]
            self.assertEqual(cfg.ZHIHU_ACCESS_SECRET.get_secret_value(), update["zhihu"])
            self.assertEqual(cfg.DOUYIN_DEVICE_ID, int(dy["device_id"]))
            self.assertEqual(cfg.DOUYIN_CLIENT_KEY, dy["client_key"])
            self.assertEqual(cfg.WAVES_OLLAMA_MODEL, "qwen3.5:9b")
            self.assertEqual(cfg.WEIBO_CLI_TOKEN.get_secret_value(), update["weibo"])
            self.assertIsNone(settings.ZHIHU_ACCESS_SECRET)
        self.client.patch(url, json={"zhihu":"updated"}).raise_for_status()
        self.assertFalse(self.client.get(url).json()["scheduled"])
        self.client.patch(url, json={"zhihu":None}).raise_for_status()
        self.assertFalse(self.client.get(BASE).json()["sources"]["zhihu"])
        self.assertTrue(self.client.get(BASE).json()["sources"]["douyin"])

    def test_settings_validation_never_echoes_secrets(self):
        url = "/api/v1/settings"
        for bad in ({"owner_id": 2, "weibo": "private-test"}, {"weibo":"private-test invalid"},
                    {"douyin":{"device_id":"9999999999999999999","token":"private-test"}},
                    {"douyin":{"token":"private-test","client_key":"other","device_id":"1"}},
                    {"WEIBO_CLI":"private-test"}, {"model":"../private-test"},
                    {"WAVES_OLLAMA_URL":"https://private-test.invalid"}):
            res = self.client.patch(url, json=bad)
            self.assertEqual(res.status_code, 422)
            self.assertNotIn("private-test", res.text)
        with patch.object(settings, "WAVES_CONFIG_KEY", None):
            self.assertEqual(self.client.patch(url, json={"weibo":"private-test"}).status_code, 503)
        self.assertFalse(self.client.get(url).json()["personal"]["weibo"])

    def configure_push(self, channel="bark", **kwargs):
        url = f"{PUSH}/{channel}"
        data = {"enabled": True, "credentials": {"device_key": "private-device"}, **kwargs}
        result = self.client.put(url, json=data).raise_for_status()
        self.addCleanup(self.client.delete, url)
        self.assertNotIn("private", result.text)
        return result.json()

    def test_push_settings_and_test_message_are_private(self):
        url = PUSH + "/bark"
        for bad in (dict(credentials={"webhook": "https://127.0.0.1/private"}),
                    dict(credentials={"recipient": "private@example.org"}),
                    dict(credentials={"device_key": "private"}, daily_at="24:00"),
                    dict(credentials={"device_key": "private"}, interval_minutes=14)):
            r = self.client.put(url, json=bad)
            self.assertEqual(r.status_code, 422)
            self.assertNotIn("private", r.text)
        with patch.object(settings, "WAVES_CONFIG_KEY", None):
            r = self.client.put(url, json={"credentials": {"device_key": "private"}})
            self.assertEqual(r.status_code, 503)
        self.configure_push(enabled=False)
        self.assertNotIn("private", self.client.get(PUSH).text)
        self.assertEqual(self.client.get(PUSH, headers=self.b).json()["channels"], {})
        self.assertEqual(self.client.post(url + "/test", headers=self.b).status_code, 404)
        self.assertEqual(self.client.delete(url, headers=self.b).status_code, 404)
        with closing(sqlite3.connect(Path(tmp.name) / "test.db")) as conn:
            stored = conn.execute("SELECT credentials FROM push_channel").fetchone()
            self.assertNotIn("private", str(stored))
        with patch.object(delivery, "deliver", new=AsyncMock(return_value="sent")) as send:
            self.assertEqual(self.client.post(url + "/test").json(), {"status": "sent"})
            self.assertEqual(self.client.post(url + "/test").status_code, 429)
            send.assert_awaited_once()
            self.assertEqual(send.await_args.args[1]["device_key"], "private-device")
            self.assertNotIn(TASK["keyword"], send.await_args.args[3])
        result = self.client.put(url, json=dict(enabled=True, daily_at="08:30")).raise_for_status()
        self.assertEqual(result.json()["next_run"] % 86400, 1800)

    def test_push_schedules_filter_retry_and_deduplicate(self):
        self.client.post(self.url + "/import", json=[dict(POST, external_id="old", text="投诉 old")]).raise_for_status()
        first = self.configure_push()
        second = self.configure_push("ntfy", credentials={"topic": "private-topic"}, alerts_only=False)
        due = max(first["next_run"], second["next_run"])
        self.client.post(BASE + "/demo").raise_for_status()
        for _ in range(2):
            self.client.post(self.url + "/import", json=[POST, dict(POST, external_id="ok", text="Great")]).raise_for_status()

        async def simulate(name, creds, title, body):
            return "push_rejected" if name == "bark" else "sent"

        with patch.object(delivery, "deliver", new=AsyncMock(side_effect=simulate)) as send:
            self.client.portal.call(run_due_pushes)
            send.assert_not_awaited()
            with patch("listening_ripples.workers.push.now", return_value=due):
                self.client.portal.call(run_due_pushes)
                self.client.portal.call(run_due_pushes)
            self.assertEqual(send.await_count, 2)
            messages = {call.args[0]: call.args[2:] for call in send.await_args_list}
            self.assertEqual(messages["bark"][0], "倾听波澜 · 新增预警 1")
            self.assertNotIn("Great", messages["bark"][1])
            self.assertIn("Great", messages["ntfy"][1])
            self.assertEqual(messages["ntfy"][0], "倾听波澜 · 新增内容 2")
            self.assertNotIn("old", str(messages))
            self.assertEqual(self.client.get(PUSH).json()["channels"]["bark"]["status"], "push_rejected")
            send.side_effect = None
            send.return_value = "sent"
            with patch("listening_ripples.workers.push.now", return_value=due + 3600):
                self.client.portal.call(run_due_pushes)
            self.assertEqual(send.await_count, 3)
            self.assertEqual(send.await_args.args[0], "bark")
            with patch("listening_ripples.workers.push.now", return_value=due + 7200):
                self.client.portal.call(run_due_pushes)
            self.assertEqual(send.await_count, 3)
        self.assertEqual(self.client.get(self.url + "/overview").json()["unread"], 2)

    def test_push_concurrent_claim_and_new_arrivals(self):
        due = self.configure_push()["next_run"]
        self.client.post(self.url + "/import", json=[POST]).raise_for_status()

        async def arrive(*args):
            response = await asyncio.to_thread(self.client.post, self.url + "/import",
                                               json=[dict(POST, external_id="later", text="投诉 later")])
            response.raise_for_status()
            return "sent"

        async def race():
            await asyncio.gather(run_due_pushes(), run_due_pushes())

        with patch.object(delivery, "deliver", new=AsyncMock(side_effect=arrive)) as send:
            with patch("listening_ripples.workers.push.now", return_value=due):
                self.client.portal.call(race)
            send.assert_awaited_once()
            send.side_effect = None
            send.return_value = "sent"
            with patch("listening_ripples.workers.push.now", return_value=due + 3600):
                self.client.portal.call(run_due_pushes)
            self.assertEqual(send.await_count, 2)
            self.assertIn("later", send.await_args.args[3])
            self.assertNotIn("退款", send.await_args.args[3])

    def test_scheduled_collection_push_respects_account_and_threshold(self):
        due = self.configure_push()["next_run"]
        self.client.put(self.url, json=dict(TASK, sources=["zhihu"], enabled=True)).raise_for_status()
        self.addCleanup(self.client.delete, self.url)
        batch = [Post(**dict(POST, external_id=str(i))) for i in range(6)]
        batch.append(Post(**dict(POST, external_id="urgent", text="数据泄露")))
        with patch.object(sources, "fetch", new=AsyncMock(return_value=batch)):
            self.client.portal.call(run_due)
        # A later threshold change does not alter alerts that were already queued.
        self.client.put(self.url, json=dict(TASK, threshold=3)).raise_for_status()
        with closing(sqlite3.connect(Path(tmp.name) / "test.db")) as conn, \
                patch.object(delivery, "deliver", new=AsyncMock(return_value="sent")) as send, \
                patch("listening_ripples.workers.push.now", return_value=due):
            conn.execute("UPDATE ab_user SET is_active=0 WHERE email='a@example.org'")
            conn.commit()
            try:
                self.client.portal.call(run_due_pushes)
                send.assert_not_awaited()
            finally:
                conn.execute("UPDATE ab_user SET is_active=1 WHERE email='a@example.org'")
                conn.commit()
            self.client.portal.call(run_due_pushes)
            send.assert_awaited_once()
            title, body = send.await_args.args[2:]
            self.assertEqual(title, "倾听波澜 · 新增预警 7")
            self.assertTrue(body.startswith("L3"))
            self.assertEqual(body.count(TASK["keyword"]), 5)
            self.assertIn("其余 2 条", body)

    def test_push_replacement_pause_and_monitor_deletion_clear_queue(self):
        due = self.configure_push()["next_run"] + 30
        url = PUSH + "/bark"
        for i, change in enumerate((dict(enabled=True, credentials={"device_key": "new"}),
                                    dict(enabled=False), None)):
            self.client.post(self.url + "/import", json=[dict(POST, external_id=str(i))]).raise_for_status()
            if change is None:
                self.client.delete(self.url).raise_for_status()
            else:
                self.client.put(url, json=change).raise_for_status()
                self.client.put(url, json=dict(enabled=True)).raise_for_status()
            with patch.object(delivery, "deliver", new=AsyncMock()) as send, \
                    patch("listening_ripples.workers.push.now", return_value=due):
                self.client.portal.call(run_due_pushes)
                send.assert_not_awaited()
            due += 3600

    def test_demo_never_collects(self):
        demo_url = BASE + "/" + str(self.client.post(BASE + "/demo?locale=en").json()["id"])
        self.assertGreater(self.client.get(demo_url + "/overview").json()["total"], 50)
        self.assertEqual(self.client.post(demo_url + "/run").status_code, 409)
        self.assertEqual(self.client.post(demo_url + "/import", json=[POST]).status_code, 409)


class Adapters(unittest.IsolatedAsyncioTestCase):
    async def test_official_protocols(self):
        def handler(request):
            self.assertNotIn("secret", str(request.url))
            if "zhihu.com" in request.url.host:
                self.assertEqual(request.headers["authorization"], "Bearer secret")
                self.assertEqual(request.url.params["Query"], TASK["keyword"])
                self.assertTrue(request.headers["x-request-timestamp"].isdigit())
                return httpx.Response(200, json={"Code": 0, "Data": {"Items": [
                    {"Title": "回答", "ContentText": "回答正文", "ContentType": "Answer", "ContentID": "1"}
                ]}})
            if request.method == "POST":
                self.assertEqual(json.loads(request.content)["grant_type"], "client_credential")
                return httpx.Response(200, json={"data": {"access_token": "test-token",
                                                        "expires_in": 7200, "error_code": 0}})
            self.assertEqual(request.headers["access-token"], "test-token")
            self.assertEqual(request.url.params["device_id"], "1234")
            return httpx.Response(200, json={"err_no": 0, "data": {"data": {"video_list": [
                {"title": "视频", "item_id": "1", "high_quality_text": "内容"}
            ]}}})

        with patch.multiple(settings, ZHIHU_ACCESS_SECRET=SecretStr("secret"), DOUYIN_DEVICE_ID=1234,
                            DOUYIN_CLIENT_TOKEN=None, DOUYIN_CLIENT_KEY="test",
                            DOUYIN_CLIENT_SECRET=SecretStr("test"), WEIBO_CLI=Path(sys.executable),
                            WEIBO_CLI_TOKEN=SecretStr("secret")), patch.object(sources, "token_cache", return_value=sources.DouyinToken()):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                for platform, content in (("douyin", "视频\n内容"), ("zhihu", "回答\n回答正文")):
                    posts = await sources.fetch(client, platform, TASK["keyword"])
                    self.assertEqual(posts[0].text, content)
                fixture = {"data": {"statuses": [{"idstr": "9", "text": "测试",
                                                  "created_at": "Wed Jun 06 20:07:10 +0800 2012"}]}}
                with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                        [], 0, stdout=json.dumps(fixture).encode())) as run:
                    posts = await sources.fetch(client, "weibo", "测试")
                    self.assertEqual(posts[0].external_id, "9")
                    self.assertIn("--q=测试", run.call_args.args[0])
                    self.assertNotIn("secret", str(run.call_args.args[0]))

    async def test_api_failures_are_sanitized(self):
        for code, reason in ((20001, "denied"), (30001, "quota"), (10001, "platform_error")):
            def fail(request):
                return httpx.Response(200, json={"Code": code, "Message": "secret"})

            with patch.object(settings, "ZHIHU_ACCESS_SECRET", SecretStr("secret")):
                async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
                    with self.assertRaises(sources.SourceError) as exc:
                        await sources.fetch(client, "zhihu", "测试")
                    self.assertEqual(str(exc.exception), reason)

    async def test_structured_model_and_fallback(self):
        self.assertEqual(rules("数据泄露").risk, 3)
        self.assertEqual(rules("not good").sentiment, "negative")
        self.assertEqual(rules("新製品がおすすめです").language, "ja")
        prediction = dict(language="en", summary="製品が故障した", risk=2, topic="product", sentiment="negative")

        def handler(request):
            self.assertIn("Japanese", json.loads(request.content)["messages"][0]["content"])
            return httpx.Response(200, json={"message": {"content": json.dumps(prediction)}})

        with patch.object(settings, "WAVES_OLLAMA_MODEL", "mock"):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                result, method = await analyze(client, "broken", "ja")
                self.assertEqual((method, result.summary), ("ollama", "製品が故障した"))
                prediction["risk"] = 0
                result, method = await analyze(client, "製品が発火した。", "ja")
                self.assertEqual((method, result.topic, result.risk), ("hybrid", "safety", 3))
                prediction["risk"] = 20
                self.assertEqual((await analyze(client, "broken", "ja"))[1], "fallback")
