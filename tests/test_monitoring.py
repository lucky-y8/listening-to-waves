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

if __package__:
    from .registration_support import verified
else:
    from registration_support import verified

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
from listening_ripples.monitoring import delivery, semantic, sources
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
            r = cls.client.post("/api/v1/users/register", json=verified(cls.client, body))
            assert r.status_code == 201, r.text
            login = cls.client.post("/api/v1/users/login", json=body).json()
            setattr(cls, name, {"Authorization": "Bearer " + login["access_token"]})
            if name == "a":
                # Existing workflows run as a pre-upgrade account. Other registrations
                # must keep personal-only defaults, even without a settings row.
                from listening_ripples.models.monitoring import AccountSettings
                from listening_ripples.users.dependencies import async_db

                async def legacy_account(uid):
                    async with async_db.AsyncSessionLocal() as db:
                        db.add(AccountSettings(owner_id=uid, inherit_server=True, scheduled=True))
                        await db.commit()

                cls.client.portal.call(legacy_account, login["user"]["id"])

    def setUp(self):
        self.patches = patch.multiple(settings, WAVES_OLLAMA_MODEL=None, WEIBO_CLI=None,
                                      WAVES_DEEPSEEK_API_KEY=None, WAVES_DASHSCOPE_API_KEY=None,
                                      DOUYIN_DEVICE_ID=None, ZHIHU_ACCESS_SECRET=None)
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.client.headers.update(self.a)
        r = self.client.post(BASE, json=TASK)
        self.assertEqual(r.status_code, 201, r.text)
        self.url = BASE + "/" + str(r.json()["id"])

    def new_account(self, name):
        body = {"email": name + "@example.org", "password": "temporary-password"}
        self.client.post("/api/v1/users/register", json=verified(self.client, body)).raise_for_status()
        login = self.client.post("/api/v1/users/login", json=body).raise_for_status().json()
        self.client.headers.update({"Authorization": "Bearer " + login["access_token"]})
        return login["user"]["id"]

    def test_email_code_required_bound_and_consumed(self):
        from listening_ripples.users import verification

        account = {"email": "check-mail@example.org", "password": "account-password"}
        url = "/api/v1/users/register"
        for invalid in [account, dict(account, email_code="secret-invalid"), dict(account, email_code="000000")]:
            res = self.client.post(url, json=invalid)
            self.assertIn(res.status_code, (400, 422))
            self.assertNotIn("account-password", res.text)
            self.assertNotIn("secret-invalid", res.text)
        with patch.object(verification.secrets, "randbelow", return_value=42):
            data = verified(self.client, account, locale="zh")
        self.assertEqual(data["email_code"], "000042")
        with closing(sqlite3.connect(Path(tmp.name) / "test.db")) as conn:
            record = conn.execute("SELECT * FROM registration_challenge WHERE bucket=?",
                                  (verification.tag("email", account["email"]),)).fetchone()
        self.assertNotIn(account["email"], record)
        self.assertNotIn(data["email_code"], record)
        wrong = self.client.post(url, json=dict(data, email="another-person@example.org"))
        self.assertEqual(wrong.json()["detail"], "email_code_invalid")
        self.assertEqual(self.client.post("/api/v1/users/login", json=account).status_code, 401)
        created = self.client.post(url, json=data)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertNotIn("email_code", created.json())
        self.assertEqual(self.client.post(url, json=data).json()["detail"], "email_code_invalid")
        self.client.post("/api/v1/users/login", json=account).raise_for_status()

    def test_email_code_concurrent_requests_and_registration(self):
        from concurrent.futures import ThreadPoolExecutor
        from listening_ripples.users import verification

        address = {"email": "parallel@example.org"}
        with ThreadPoolExecutor(max_workers=2) as executor:
            with patch.object(delivery, "smtp_ready", return_value=True), \
                 patch.object(delivery, "deliver", new=AsyncMock(return_value="sent")) as send, \
                 patch.object(verification.secrets, "randbelow", return_value=927):
                responses = list(executor.map(
                    lambda _: self.client.post("/api/v1/users/registration-code", json=address), range(2)
                ))
                self.assertEqual(sorted(r.status_code for r in responses), [202, 429])
                send.assert_awaited_once()
            body = dict(address, email_code="000927", password="account-password")
            results = list(executor.map(
                lambda _: self.client.post("/api/v1/users/register", json=body), range(2)
            ))
            self.assertEqual(sorted(r.status_code for r in results), [201, 400])

    def test_email_code_delivery_closed_and_limits(self):
        from listening_ripples.users import verification

        url = "/api/v1/users/registration-code"
        body = {"email": "rate@example.org"}
        with patch.object(delivery, "deliver", new=AsyncMock(return_value="push_unreachable")) as send:
            with patch.object(settings, "ALLOW_REGISTRATION", False):
                self.assertEqual(self.client.post(url, json=body).status_code, 403)
                res = self.client.post("/api/v1/users/register", json=dict(body, password="secret", email_code="123456"))
                self.assertEqual(res.status_code, 403)
            with patch.object(delivery, "smtp_ready", return_value=False):
                self.assertEqual(self.client.post(url, json=body).status_code, 503)
            send.assert_not_called()
            with patch.object(delivery, "smtp_ready", return_value=True):
                self.assertEqual(self.client.post(url, json=body).json()["detail"], "email_delivery_failed")
                failed = send.await_args.args[-1].split("is ")[1][:6]
                attempt = self.client.post("/api/v1/users/register", json=dict(body, password="secret", email_code=failed))
                self.assertEqual(attempt.json()["detail"], "email_code_invalid")
                retry = self.client.post(url, json=body)
                self.assertEqual(retry.status_code, 429)
                self.assertGreater(int(retry.headers["Retry-After"]), 0)
                send.assert_awaited_once()
                with patch.object(verification, "IP_LIMIT", 1):
                    other = self.client.post(url, json={"email": "different@example.org"})
                    self.assertEqual(other.status_code, 429)
                    send.assert_awaited_once()

    def test_email_code_expiry_attempts_and_resend(self):
        from listening_ripples.users import verification

        account = {"email": "expiry@example.org", "password": "account-password"}
        url = "/api/v1/users/register"
        with patch.object(verification, "now", return_value=verification.now()) as clock, \
             patch.object(verification.secrets, "randbelow", side_effect=[123456, 234567, 345678]):
            first = verified(self.client, account)
            clock.return_value += 60
            second = verified(self.client, account, locale="ja")
            for _ in range(5):
                self.assertEqual(self.client.post(url, json=first).status_code, 400)
            self.assertEqual(self.client.post(url, json=second).status_code, 400)
            clock.return_value += 60
            third = verified(self.client, account)
            clock.return_value += 600
            self.assertEqual(self.client.post(url, json=third).json()["detail"], "email_code_invalid")

    def test_personal_only_defaults_never_draw_server_keys(self):
        from pydantic import HttpUrl

        self.new_account("no-defaults")
        url = "/api/v1/settings"
        shared = SecretStr("server-only")
        with patch.multiple(settings, WAVES_DEEPSEEK_API_KEY=shared, WAVES_DASHSCOPE_API_KEY=shared,
                            WAVES_OLLAMA_MODEL="server-model", DOUYIN_DEVICE_ID=112, DOUYIN_CLIENT_TOKEN=shared,
                            XIAOHONGSHU_SEARCH_URL=HttpUrl("https://example.org/feed"), XIAOHONGSHU_ACCESS_TOKEN=shared,
                            WEIBO_CLI=Path(sys.executable), WEIBO_CLI_TOKEN=shared, ZHIHU_ACCESS_SECRET=shared):
            prefs = self.client.get(url).json()
            self.assertFalse(prefs["inherit_server"] or prefs["scheduled"] or prefs["semantic"])
            self.assertFalse(any(prefs["defaults"].values()))
            self.assertTrue(prefs["weibo_ready"])
            self.assertFalse(any(prefs[k] for k in ("deepseek_model", "model", "default_model", "embedding_model")))
            self.assertEqual(self.client.get(PUSH).json()["channels"], {})
            self.assertFalse(any(self.client.get(BASE).json()["sources"].values()))
            legacy = self.client.get(url, headers=self.a).json()
            self.assertTrue(legacy["inherit_server"] and all(legacy["defaults"].values()))
            self.assertEqual(self.client.patch(url, json={"inherit_server": True}).status_code, 422)
            self.assertEqual(self.client.patch(url, json={"model": "@deepseek"}).status_code, 503)
            self.assertEqual(self.client.patch(url, json={"semantic": True}).status_code, 422)
            plan = dict(enabled=True, report_at="09:00", credentials={"device_key": "own-device"})
            self.assertEqual(self.client.put(PUSH + "/bark", json=plan).status_code, 503)
            task = dict(keyword="personal-only", sources=list(prefs["personal"]), enabled=True)
            mid = self.client.post(BASE, json=task).raise_for_status().json()["id"]
            path = f"{BASE}/{mid}"
            with patch("subprocess.run") as cli, patch.object(httpx.AsyncClient, "get") as get, \
                    patch.object(httpx.AsyncClient, "post") as post:
                data = self.client.post(path + "/run").raise_for_status().json()
                self.assertTrue(all(s["status"] == "unconfigured" for s in data["results"].values()))
                self.client.post(path + "/import", json=[POST]).raise_for_status()
                self.assertEqual(self.client.get(path + "/overview").json()["items"][0]["method"], "rules")
                cli.assert_not_called()
                get.assert_not_called()
                post.assert_not_called()
            self.client.patch(url, json={"zhihu": "just-mine", "model": None}).raise_for_status()
            self.assertTrue(self.client.get(BASE).json()["sources"]["zhihu"])
            self.client.patch(url, json={"zhihu": None}).raise_for_status()
            self.assertFalse(any(self.client.get(BASE).json()["sources"].values()))
            self.assertFalse(self.client.get(url).json()["scheduled"])
            self.assertEqual(self.client.put(PUSH + "/bark", json=plan).status_code, 503)
            self.client.put(path, json=dict(task, enabled=False)).raise_for_status()
            self.client.delete(path).raise_for_status()

    def test_embedding_personal_storage_test_and_grouping(self):
        uid = self.new_account("embeddings")
        url = "/api/v1/settings"
        probe = url + "/embedding/test"
        urls = self.client.get(url).json()["embedding_urls"]
        # The full model ID must fit alongside the dimension in the stored vector namespace.
        cfg = dict(base_url=urls[0], model="v" * 128, dimensions=2)
        for bad in [cfg, dict(cfg, dimensions=0), dict(cfg, base_url="https://example.org")]:
            self.assertEqual(self.client.patch(url, json={"embedding": bad}).status_code, 422)
        key = "private-vector-key"
        settings.WAVES_DASHSCOPE_API_KEY = SecretStr("different-server-key")
        self.assertEqual(self.client.post(probe, json=cfg).status_code, 422)
        saved = self.client.patch(url, json={"embedding": dict(cfg, api_key=key), "semantic": True})
        self.assertEqual(saved.raise_for_status().json()["embedding"], cfg)
        self.assertNotIn(key, saved.text)
        self.assertIsNone(self.client.get(url, headers=self.a).json()["embedding"])
        self.assertEqual(self.client.post(probe, json=cfg, headers=self.b).status_code, 422)
        other = dict(cfg, base_url=urls[1])
        self.assertEqual(self.client.patch(url, json={"embedding": other}).status_code, 422)
        self.assertEqual(self.client.post(probe, json=other).status_code, 422)
        self.client.patch(url, json={"model": "", "scheduled": True}).raise_for_status()
        self.assertTrue(self.client.get(url).json()["semantic"])
        mid = self.client.post(BASE, json=TASK).json()["id"]
        path = f"{BASE}/{mid}"
        requests = []

        async def respond(client, endpoint, **kwargs):
            body = kwargs["json"]
            requests.append((endpoint, body["input"]))
            self.assertEqual(body["dimensions"], 2)
            self.assertEqual(body["model"], cfg["model"])
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer " + key)
            return httpx.Response(200, request=httpx.Request("POST", endpoint),
                                  json={"data": [{"index": i, "embedding": [0, 1]}
                                                 for i in range(len(body["input"]))]})

        with patch.object(httpx.AsyncClient, "post", respond):
            self.assertEqual(self.client.post(probe, json=cfg).json(), {"dimensions": 2})
            self.assertEqual(requests[0], (urls[0] + "/embeddings", ["Waves embedding test"]))
            self.client.post(path + "/import", json=[POST, dict(POST, external_id="next")]).raise_for_status()
            self.assertEqual(self.client.get(path + "/overview?grouped=true").json()["total"], 1)
            self.client.patch(url, json={"embedding": dict(other, api_key=key)}).raise_for_status()
            self.client.post(path + "/import", json=[dict(POST, external_id="third")]).raise_for_status()
            self.assertEqual(requests[-1][0], urls[1] + "/embeddings")
            self.assertEqual(self.client.get(path + "/overview?grouped=true").json()["total"], 2)
        with patch.object(httpx.AsyncClient, "post", side_effect=httpx.ConnectError(key)):
            error = self.client.post(probe, json=other)
            self.assertEqual(error.json()["detail"], "embedding_failed")
            self.assertNotIn(key, error.text)
        from listening_ripples.models.monitoring import AccountSettings
        from listening_ripples.users.dependencies import async_db

        async def read_token():
            async with async_db.AsyncSessionLocal() as db:
                return (await db.get(AccountSettings, uid)).embedding

        token = self.client.portal.call(read_token)
        self.assertTrue(token)
        self.assertNotIn(key, token)
        cleared = self.client.patch(url, json={"embedding": None}).json()
        self.assertFalse(cleared["semantic"] or cleared["embedding_model"])
        self.assertFalse(self.client.portal.call(read_token))

    def test_search_always_checks_the_whole_brand_before_analysis(self):
        from listening_ripples.monitoring import service

        task = dict(keyword="海岬bi", sources=["zhihu"], exact_match=False)
        mid = self.client.post(BASE, json=task).raise_for_status().json()["id"]
        path = f"{BASE}/{mid}"
        posts = [Post(**dict(POST, external_id=str(i), text=s)) for i, s in enumerate([
            "BI 工具怎么选，哪家有故障？", "海岬分析工具", "海言 AI", "QuickBI 数据泄露",
            "无关前言" * 190 + "了解海岬ＢＩ官网", "关于海岬 BI 的讨论",
        ])]
        with patch.object(sources, "fetch", new=AsyncMock(return_value=posts)), \
                patch.object(service, "analyze", wraps=analyze) as analysis:
            run = self.client.post(path + "/run").raise_for_status().json()
            self.assertEqual(run["results"]["zhihu"], dict(status="ok", received=6, added=2, filtered=4))
            self.assertEqual(analysis.await_count, 2)
            self.client.post(path + "/run").raise_for_status()
            self.assertEqual(analysis.await_count, 2)
        stats = self.client.get(path + "/overview").json()
        self.assertEqual((stats["total"], stats["alerts"], stats["unread"]), (2, 0, 0))
        self.assertEqual({r["match"]["hit"] for r in stats["items"]}, {"海岬ＢＩ", "海岬 BI"})
        self.assertTrue(all("海岬" in r["summary"] for r in stats["items"]))
        self.assertNotIn("QuickBI", self.client.get(path + "/report.csv").text)

    def test_switch_to_exact_hides_old_partial_alert_everywhere(self):
        self.configure_push(instant=True)
        task = dict(keyword="AI", sources=["zhihu"], exact_match=False)
        mid = self.client.post(BASE, json=task).raise_for_status().json()["id"]
        path = f"{BASE}/{mid}"
        posts = [Post(**dict(POST, external_id="partial", text="Air 数据泄露")),
                 Post(**dict(POST, external_id="direct", text="AI 体验很好"))]
        with patch.object(sources, "fetch", new=AsyncMock(return_value=posts)):
            self.client.post(path + "/run").raise_for_status()
        self.assertEqual(self.client.get(path + "/overview").json()["total"], 2)
        self.client.put(path, json=dict(task, exact_match=True)).raise_for_status()
        data = self.client.get(path + "/overview").json()
        self.assertEqual((data["total"], data["alerts"], data["excluded"]), (1, 0, 1))
        self.assertNotIn(str(mid), self.client.get(BASE).json()["unread"])
        self.assertNotIn("Air", self.client.get(path + "/report.csv").text)
        with patch.object(delivery, "deliver", new=AsyncMock()) as send:
            self.assertEqual(self.client.post(PUSH + f"/bark/send/{mid}").json()["count"], 0)
            self.client.portal.call(run_due_pushes)
            send.assert_not_awaited()
        self.client.put(path, json=task).raise_for_status()
        self.assertEqual(self.client.get(path + "/overview").json()["total"], 2)

    def test_exact_search_and_authorized_notes(self):
        from listening_ripples.business.ingest import match
        from pydantic import HttpUrl

        spec = dict(keyword="海岬 AI", alternatives=["C++"], required=["客服"], excluded=["SPAM"], exact_match=True)
        self.assertTrue(match(spec, "客服提到海岬  ａｉ产品")["matches"])
        self.assertTrue(match(spec, "客服 C++ spammer")["matches"])
        self.assertFalse(match(spec, "客服 海岬 AIR")["matches"])
        self.assertFalse(match(spec, "客服 海岬 AI spam")["matches"])
        task = dict(keyword="AI", sources=["xiaohongshu"], exact_match=True)
        base = BASE + "/" + str(self.client.post(BASE, json=task).raise_for_status().json()["id"])

        async def feed(client, url, **kwargs):
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer fake-notes")
            self.assertEqual(kwargs["params"], {"keyword": "AI", "limit": 10})
            return httpx.Response(200, request=httpx.Request("GET", url), json={"data": {"items": [
                {"id": "1", "note_card": {"title": "ＡＩ产品", "desc": "客服投诉", "user": {"nickname": "A"},
                                              "interact_info": {"liked_count": "1,234", "collected_count": "7"}}},
                {"note_id": "2", "text": "paid or Air"},
            ]}})

        with patch.multiple(settings, XIAOHONGSHU_SEARCH_URL=HttpUrl("https://notes.example.org/search"),
                            XIAOHONGSHU_ACCESS_TOKEN=SecretStr("fake-notes")), patch.object(httpx.AsyncClient, "get", feed):
            result = self.client.post(base + "/run").raise_for_status().json()
            self.assertEqual(result["results"]["xiaohongshu"], dict(status="ok", received=2, added=1, filtered=1))
            self.assertEqual(self.client.post(base + "/run").json()["results"]["xiaohongshu"]["added"], 0)
        self.assertEqual(self.client.get(base+"/overview").json()["items"][0]["heat"], 1241)
        response = self.client.post(base + "/import", json=[
            dict(source="xiaohongshu", external_id="3", text="mail"),
            dict(source="xiaohongshu", external_id="4", text="AI产品 数据泄露"),
        ]).raise_for_status()
        self.assertEqual(response.json()["results"]["import"]["filtered"], 1)
        self.assertEqual(self.client.get(base + "/overview?risk=2").json()["total"], 1)
        self.assertEqual(self.client.get(base + "/overview?source=xiaohongshu&risk=3").json()["total"], 1)
        self.assertEqual(self.client.get(base + "/overview?risk=4").status_code, 422)

    def test_owned_llm_endpoint_and_secret(self):
        url = "/api/v1/settings"
        self.addCleanup(self.client.patch, url, json={"model": None, "llm": None})
        urls = self.client.get(url).json()["llm_urls"]
        config = dict(model="test-model", base_url=urls[1], api_key="fake-private")
        for invalid in [dict(config, base_url="https://not-allowed.example.org"), dict(config, api_key=None)]:
            r = self.client.patch(url, json={"model": "@custom", "llm": invalid})
            self.assertEqual(r.status_code, 422)
            self.assertNotIn("fake-private", r.text)
        r = self.client.patch(url, json={"model": "@custom", "llm": config}).raise_for_status()
        self.assertNotIn("fake-private", r.text)
        self.assertIsNone(self.client.get(url, headers=self.b).json()["llm"])
        config.pop("api_key")
        self.assertEqual(r.json()["llm"], config)
        self.assertEqual(self.client.patch(url, json={"llm": dict(config, base_url=urls[0])}).status_code, 422)
        self.client.patch(url, json={"llm": dict(config, model="updated")}).raise_for_status()

        async def llm(client, endpoint, **kwargs):
            self.assertEqual(endpoint, urls[1] + "/chat/completions")
            self.assertNotIn("thinking", kwargs["json"])
            self.assertEqual(kwargs["json"]["model"], "updated")
            self.assertEqual(kwargs["headers"]["Authorization"], "Bearer fake-private")
            result = rules(POST["text"]).model_dump_json()
            return httpx.Response(200, request=httpx.Request("POST", endpoint),
                                  json={"choices": [{"message": {"content": result}}]})

        with patch.object(httpx.AsyncClient, "post", llm):
            self.client.post(self.url + "/import", json=[POST]).raise_for_status()
        self.assertEqual(self.client.get(self.url + "/overview").json()["items"][0]["method"], "custom")
        self.assertEqual(self.client.patch(url, json={"llm": None}).json()["model"], "")

    def test_manual_alert_scope_then_scheduled_and_instant_dedup(self):
        first = self.configure_push(risk_levels=[2, 3])
        url = PUSH + "/bark/send/" + self.url.rsplit("/", 1)[1]
        posts = [POST, dict(POST, external_id="high", text="数据泄露")]
        self.client.post(self.url + "/import", json=posts).raise_for_status()
        self.assertEqual(self.client.post(url, headers=self.b).status_code, 404)
        with patch.object(delivery, "deliver", new=AsyncMock(return_value="sent")) as send:
            self.assertEqual(self.client.post(url + "?risk=3&source=weibo").json()["count"], 0)
            self.assertEqual(self.client.post(url + "?risk=3").json()["count"], 1)
            self.assertIn("L3", send.await_args.args[3])
            self.assertEqual(self.client.post(url + "?risk=3").json()["status"], "no_updates")
            self.assertEqual(self.client.get(PUSH).json()["channels"]["bark"]["next_run"], first["next_run"])
            with patch("listening_ripples.workers.push.now", return_value=first["next_run"]):
                self.client.portal.call(run_due_pushes)
            self.assertEqual(send.await_count, 2)
            self.assertIn("L2", send.await_args.args[3])
            self.client.put(PUSH + "/bark", json=dict(enabled=True, instant=True, risk_levels=[3])).raise_for_status()
            other = BASE + "/" + str(self.client.post(BASE, json=TASK).json()["id"])
            self.client.post(other + "/import", json=posts).raise_for_status()
            self.client.portal.call(run_due_pushes)
            self.assertEqual(send.await_count, 2)
            self.client.post(other + "/import", json=[
                dict(POST, external_id="low2"), dict(posts[1], external_id="critical2")]).raise_for_status()
            self.client.portal.call(run_due_pushes)
            self.assertEqual(send.await_count, 3)
            self.assertNotIn("L2", send.await_args.args[3])
            self.assertIn("L3", send.await_args.args[3])

    def test_instant_plus_weekday_report_is_independent(self):
        from datetime import datetime
        from listening_ripples.monitoring.push import next_daily
        from listening_ripples.workers.push import DailyReport

        friday = int(datetime.fromisoformat("2026-12-25T09:00:00+08:00").timestamp())
        self.assertEqual(next_daily("09:00", [1, 2, 3, 4, 5], friday), friday + 3 * 86400)
        self.assertEqual(next_daily("09:00", [5], friday), friday + 7 * 86400)
        for bad in [dict(weekdays=[]), dict(weekdays=[8]), dict(risk_levels=[0]), dict(risk_levels=[1, 1]),
                    dict(instant=True, daily_at="12:00"), dict(report_at="25:00")]:
            self.assertEqual(self.client.put(PUSH + "/bark", json=bad).status_code, 422)
        settings.WAVES_DEEPSEEK_API_KEY = SecretStr("mock-model")
        channel = self.configure_push(instant=True, report_at="09:00", weekdays=[1, 2, 3, 4, 5])
        self.client.post(self.url + "/import", json=[POST]).raise_for_status()
        result = DailyReport(overview="投诉", risks="风险", follow_up="复核")
        with patch.object(delivery, "deliver", new=AsyncMock(return_value="sent")) as send, \
                patch("listening_ripples.workers.push.deepseek_json", new=AsyncMock(return_value=result)) as model:
            self.client.portal.call(run_due_pushes)
            self.client.portal.call(run_due_pushes)
            self.assertEqual(send.await_count, 1)
            model.assert_not_awaited()
            with patch("listening_ripples.workers.push.now", return_value=channel["next_report"]):
                self.client.portal.call(run_due_pushes)
                self.client.portal.call(run_due_pushes)
            model.assert_awaited_once()
            self.assertEqual(send.await_count, 2)
            self.assertIn("AI 日报", send.await_args.args[2])

    def test_uncertain_delivery_and_scope_narrowing(self):
        self.configure_push()
        url = PUSH + "/bark/send/" + self.url.rsplit("/", 1)[1]
        self.client.post(self.url + "/import", json=[
            POST, dict(POST, external_id="h", text="数据泄露")]).raise_for_status()
        self.client.put(PUSH + "/bark", json=dict(enabled=True, instant=True, risk_levels=[3])).raise_for_status()
        with patch.object(delivery, "deliver", new=AsyncMock(return_value="push_unreachable")) as send:
            self.assertEqual(self.client.post(url + "?risk=2").json()["count"], 0)
            self.assertEqual(self.client.post(url).json()["status"], "delivery_unknown")
            self.assertEqual(self.client.post(url).json()["status"], "no_updates")
            self.client.portal.call(run_due_pushes)
            send.assert_awaited_once()
            self.assertIn("L3", send.await_args.args[3])

    def test_weekend_restart_holds_backlog_for_monday(self):
        from datetime import datetime

        friday = int(datetime.fromisoformat("2026-12-25T09:00:00+08:00").timestamp())
        with patch("listening_ripples.monitoring.push.now", return_value=friday - 600):
            self.configure_push(daily_at="09:00", weekdays=[1, 2, 3, 4, 5])
        self.client.post(self.url + "/import", json=[POST]).raise_for_status()
        with patch.object(delivery, "deliver", new=AsyncMock(return_value="sent")) as send:
            with patch("listening_ripples.workers.push.now", return_value=friday + 86400):
                self.client.portal.call(run_due_pushes)
            send.assert_not_awaited()
            with patch("listening_ripples.workers.push.now", return_value=friday + 3 * 86400):
                self.client.portal.call(run_due_pushes)
            send.assert_awaited_once()

    def test_dashboard_and_unread_counts_are_private(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/app.js").status_code, 200)
        self.client.post(self.url + "/import", json=[POST]).raise_for_status()
        mine = self.client.get(BASE).json()
        mid = self.url.rsplit("/", 1)[-1]
        self.assertEqual(mine["unread"][mid], 1)
        self.assertEqual(set(mine["sources"]), set(TASK["sources"]) | {"xiaohongshu"})
        self.assertNotIn("owner_id", mine["monitors"][0])
        other = self.client.get(BASE, headers=self.b).json()
        self.assertEqual(other["monitors"], [])
        self.assertEqual(other["unread"], {})

    def test_discussion_script_batches(self):
        from import_feed import submit
        from contextlib import redirect_stdout
        import io
        seen = []
        def accept(req):
            batch = json.loads(req.content)
            self.assertEqual(req.url.path, "/api/v1/monitors/9/import")
            self.assertLessEqual(len(batch), 30)
            self.assertLessEqual(sum(len(r["comment_items"]) for r in batch), 500)
            for r in batch:
                self.assertLessEqual(len(r["comment_items"]), 100)
                seen.extend(r["comment_items"])
            return httpx.Response(200, json={"results": {"import": {"added": 0}}})
        with httpx.Client(base_url="https://example.org", transport=httpx.MockTransport(accept)) as client:
            with redirect_stdout(io.StringIO()):
                submit(client, 9, [dict(POST, comment_items=list(range(651))), *([POST] * 46)])
        self.assertEqual(seen, list(range(651)))

    def test_discussion_automatic_brief_opt_in_and_cancellation(self):
        from listening_ripples.monitoring.conversation import run_briefs, Brief
        url = self.url + "/briefs?enabled=true"
        self.assertEqual(self.client.put(url, headers=self.b).status_code, 404)
        self.client.put(url).raise_for_status()
        row = dict(POST, text="海岬新品", comment_items=[dict(external_id="1", text="冒烟 secret-note")])
        self.client.post(self.url + "/import", json=[row]).raise_for_status()
        item = self.client.get(self.url + "/overview").json()["items"][0]
        details = self.url + "/posts/" + str(item["id"]) + "/discussion"
        self.assertTrue(self.client.get(details).json()["pending"])
        settings.WAVES_OLLAMA_MODEL = "test"
        fake = AsyncMock(return_value=Brief(summary="待核实", action="核查"))
        with patch("listening_ripples.monitoring.conversation.ollama_json", fake):
            self.client.portal.call(run_briefs)
            self.client.portal.call(run_briefs)
            self.assertEqual(fake.await_count, 1)
            self.assertNotIn("secret-note", str(fake.await_args))
        self.assertEqual(self.client.get(details).json()["briefing"]["action"], "核查")
        self.client.put(self.url + "/briefs?enabled=false").raise_for_status()
        self.assertIsNone(self.client.get(details).json()["briefing"])

    def test_discussion_hot_replies_risk_privacy_and_rank(self):
        post = dict(POST, text="产品很棒", likes=32, comments=80, external_id="feedback")
        other = dict(POST, external_id="more", text="same", likes=550)
        self.client.post(self.url + "/import", json=[post, other]).raise_for_status()
        c = [dict(external_id="a", text="很好用", likes=3, author="13812345678"),
             dict(external_id="b", parent_id="a", text="充电时冒烟，联系 a@example.org", likes=7)]
        for i in (2, 0):
            r = self.client.post(self.url + "/import", json=[dict(post, likes=90, comment_items=c)])
            self.assertEqual(r.raise_for_status().json()["results"]["import"]["comments_added"], i)
            item = self.client.get(self.url + "/overview?sort=negative").json()["items"][0]
            self.assertEqual((item["post_risk"], item["risk"], item["negative_count"], item["sampled"]), (0, 3, 1, 2))
            self.assertEqual(item["sentiment"], "positive")
            self.assertTrue(item["alert_id"])
        path = self.url + "/posts/" + str(item["id"])
        url = path + "/discussion"
        self.assertEqual(self.client.get(url, headers=self.b).status_code, 404)
        self.assertEqual(self.client.post(path + "/brief", headers=self.b).status_code, 404)
        self.assertEqual(self.client.delete(url, headers=self.b).status_code, 404)
        data = self.client.get(url).raise_for_status().json()
        self.assertEqual(data["items"][0]["parent"], "很好用")
        self.assertEqual([r["delta"] for r in data["history"]], [None, 58, 0])
        self.assertNotIn("13812345678", str(data))
        self.assertNotIn("example.org", str(data))
        self.assertEqual(self.client.post(path + "/brief").json()["clusters"], {"safety": 1})
        self.assertEqual(len(self.client.get(url + "?order=negative").json()["items"]), 1)
        self.client.delete(url).raise_for_status()
        self.assertFalse(self.client.get(url).json()["items"])
        self.assertFalse(self.client.get(self.url + "/overview?alerts=true").json()["total"])
        self.client.delete(self.url).raise_for_status()

    def test_pipeline_checks_follow_keyword_and_comment_retention(self):
        path = self.url + "/checks"
        comment = dict(external_id="reply", text="冒烟")
        posts = [dict(POST, external_id=str(i), text=text, comment_items=[comment])
                 for i, text in enumerate(["海岬 🎧 很好", "其他产品"])]
        self.client.post(self.url + "/import", json=posts).raise_for_status()
        info = self.client.get(path).raise_for_status().json()
        self.assertEqual(info["schedule"], "manual")
        self.assertEqual(info["counts"]["imports"], 2)
        self.assertEqual(info["counts"]["comments"], 2)
        self.client.put(self.url, json=dict(TASK, exact_match=True)).raise_for_status()
        info = self.client.get(path).raise_for_status().json()
        self.assertEqual(info["counts"]["posts"], 1)
        self.assertEqual(info["counts"]["comments"], 1)
        self.assertEqual(info["counts"]["alerts"], 1)
        with patch("listening_ripples.monitoring.checks.now", return_value=2147483647):
            self.assertEqual(self.client.get(path).json()["counts"]["comments"], 0)

    def test_discussion_burst_push_escalation_and_dedup(self):
        import time
        now = int(time.time())
        post = dict(POST, text="产品很好", external_id="surge")
        self.configure_push(instant=True)
        c = [dict(external_id=str(i), text="失望", published_at=now-60) for i in range(5)]
        with patch.object(delivery, "deliver", new=AsyncMock(return_value="sent")) as send:
            for count, level in [(4, 1), (5, 2), (5, 2), (6, 3), (6, 3)]:
                rows = c + [dict(external_id="danger", text="冒烟")]
                self.client.post(self.url + "/import", json=[dict(post, comment_items=rows[:count])]).raise_for_status()
                item = self.client.get(self.url + "/overview?sort=risk").json()["items"][0]
                self.assertEqual(item["risk"], level)
                self.assertEqual(bool(item["surge_at"]), count >= 5)
                self.client.portal.call(run_due_pushes)
                self.assertEqual(send.await_count, level - 1)
                if level > 1:
                    self.assertIn("评论", str(send.await_args))
                    self.assertNotIn("冒烟", str(send.await_args))

    def test_zhihu_featured_comments_incremental_and_attachments(self):
        self.new_account("zhihu-comments")
        self.client.patch("/api/v1/settings", json={"zhihu": "fixture-key"}).raise_for_status()
        spec = dict(TASK, sources=["zhihu"], exact_match=True)
        mid = self.client.post(BASE, json=spec).raise_for_status().json()["id"]
        path = f"{BASE}/{mid}"
        self.configure_push(instant=True)
        highlights = []
        calls = []

        async def get(client, url, **kwargs):
            self.assertEqual(url, sources.ZHIHU)
            calls.append(url)
            rows = [
                dict(Title="海岬 🎧 新款", ContentType="Answer", ContentID="42", CommentCount=70,
                     CommentInfoList=highlights),
                dict(Title="其他", ContentType="Answer", ContentID="43",
                     CommentInfoList=[{"Content": "冒烟"}]),
            ]
            return httpx.Response(200, request=httpx.Request("GET", url),
                                  json={"Code": 0, "Data": {"Items": rows}})

        def collect():
            return self.client.post(path + "/run").raise_for_status().json()["results"]["zhihu"]

        with patch.object(httpx.AsyncClient, "get", get), patch.object(
            delivery, "deliver", new=AsyncMock(return_value="sent")
        ) as send:
            first = collect()
            self.assertEqual((first["added"], first["filtered"]), (1, 1))
            item = self.client.get(path + "/overview").json()["items"][0]
            url = path + "/posts/" + str(item["id"]) + "/discussion"
            self.assertEqual((item["comments"], item["sampled"]), (70, 0))
            highlights.extend([{"Content": "很好用"}, {"Content": " <em>很好用</em> "},
                               {"Content": "客服退款 13812345678"}, None, {"Content": []}])
            self.assertEqual(collect()["comments_added"], 2)
            self.client.portal.call(run_due_pushes)
            self.assertEqual(send.await_count, 1)
            highlights.reverse()
            self.assertEqual(collect()["comments_added"], 0)
            self.client.portal.call(run_due_pushes)
            self.assertEqual(send.await_count, 1)
            self.assertEqual(len(calls), 3)
            data = self.client.get(url).raise_for_status().json()
            self.assertEqual((data["total"], data["highlights"]), (2, 2))
            self.assertFalse(data["has_dates"] or data["has_likes"])
            self.assertNotIn("13812345678", str(data))
            self.assertTrue(all(r["origin"] == "api" and r["published_at"] is None
                                and r["likes"] is None and r["author"] is None for r in data["items"]))
            thread = [dict(external_id="root", text="耳机怎么样", author="editor"),
                      dict(external_id="reply", parent_id="root", text="充电时冒烟",
                           likes=13, published_at=1750000000)]
            self.assertEqual(self.client.post(url, json=thread, headers=self.b).status_code, 404)
            for invalid in [[], thread * 51, [dict(text="sensitive-field")]]:
                bad = self.client.post(url, json=invalid)
                self.assertEqual(bad.status_code, 422)
                self.assertNotIn("sensitive-field", bad.text)
            for n in (2, 0):
                result = self.client.post(url, json=thread).raise_for_status().json()
                self.assertEqual(result, {"added": n, "escalated": bool(n)})
                self.client.portal.call(run_due_pushes)
                self.assertEqual(send.await_count, 2)
            self.assertEqual(len(calls), 3)
            latest = self.client.get(url + "?order=risk").json()
            reply = latest["items"][0]
            self.assertEqual((reply["parent"], reply["likes"], reply["origin"]), ("耳机怎么样", 13, "import"))
            self.assertEqual((latest["total"], latest["highlights"]), (4, 2))
            self.assertTrue(latest["has_likes"] and latest["has_dates"])
            self.assertEqual(self.client.get(path + "/checks").json()["counts"]["alerts"], 1)
            self.assertNotIn("充电时冒烟", str(send.await_args))

    def test_discussion_douyin_permissions_and_budget(self):
        url = self.url + "/connectors/douyin"
        cfg = dict(mode="keyword", user_token="owner-key", token="client-key", evidence="mock", quota=3,
                   expires=2100000000)
        self.assertEqual(self.client.put(url, json=cfg, headers=self.b).status_code, 404)
        self.client.put(url, json=cfg).raise_for_status()
        calls = []

        async def fetch(client, url, headers, params, **kw):
            calls.append(url)
            if url.endswith("/video/search/"):
                self.assertEqual(headers["access-token"], "owner-key")
                rows = [dict(sec_item_id="a+b", title="海岬 🎧 新品")]
            else:
                self.assertEqual(headers["access-token"], "client-key")
                self.assertEqual(params["sec_item_id"], "a+b")
                rows = [dict(content="退款", comment_id=str(len(calls)), reply_comment_total=1)]
            return httpx.Response(200, request=httpx.Request("GET", url), json={"data": {"list": rows, "error_code": 0}})
        with patch.object(httpx.AsyncClient, "get", fetch):
            self.client.post(self.url + "/run", json={"sources": ["weibo"]}).raise_for_status()
            self.assertEqual(calls, [])
            self.assertTrue(self.client.post(self.url + "/run").json()["results"]["douyin"]["partial"])
            self.assertEqual(self.client.post(self.url + "/run").json()["results"]["douyin"]["status"], "budget_limit")
        self.assertEqual(len(calls), 3)
        self.assertEqual(self.client.get(self.url + "/overview").json()["items"][0]["sampled"], 2)
        self.assertNotIn("client-key", self.client.get(self.url + "/connectors").text)
        info = self.client.get(self.url + "/checks").raise_for_status().json()
        self.assertEqual(info["sources"]["douyin"], "budget_limit")
        self.assertEqual(info["counts"]["comments"], 2)
        self.assertNotIn("client-key", str(info))
        self.client.delete(url).raise_for_status()
        self.assertEqual(self.client.get(self.url + "/overview").json()["items"][0]["sampled"], 0)

    def test_discussion_partner_retention_and_counters(self):
        from pydantic import HttpUrl
        from listening_ripples.monitoring.discussion import expire
        from listening_ripples.users.dependencies import async_db
        import time
        stamp = int(time.time())
        url = self.url + "/connectors/zhihu"
        cfg = dict(mode="partner", token="secret", evidence="license", expires=stamp + 7200)
        data = dict(source="zhihu", external_id="unique", text="海岬 🎧 新款", likes=11, comment_items=[
            dict(external_id="a", text="产品有故障")])
        with patch.object(settings, "WAVES_FEED_URL", HttpUrl("https://example.org/feed")):
            self.client.put(url, json=cfg).raise_for_status()
            for value in (11, 15):
                response = httpx.Response(200, request=httpx.Request("GET", "https://example.org/feed"),
                                          json={"items": [dict(data, likes=value)], "has_more": True})
                with patch.object(httpx.AsyncClient, "get", return_value=response):
                    result = self.client.post(self.url + "/run").raise_for_status().json()["results"]["zhihu"]
                    self.assertTrue(result["partial"])
            self.client.put(url, json=dict(cfg, expires=stamp+3600)).raise_for_status()
        item = self.client.get(self.url + "/overview?sort=growth").json()["items"][0]
        self.assertEqual((item["sampled"], item["heat_delta"], item["risk"]), (1, 4, 2))
        async def sweep():
            async with async_db.AsyncSessionLocal() as db:
                with patch("listening_ripples.monitoring.discussion.time.time", return_value=stamp+3601):
                    await expire(db)
        self.client.portal.call(sweep)
        item = self.client.get(self.url + "/overview").json()["items"][0]
        self.assertEqual((item["sampled"], item["risk"], item["alert_id"]), (0, 0, None))

    def test_discussion_partner_pause_and_origin(self):
        from pydantic import HttpUrl
        url = self.url + "/connectors/zhihu"
        cfg = dict(mode="partner", token="secret", evidence="license", expires=2100000000)
        with patch.object(settings, "WAVES_FEED_URL", HttpUrl("https://example.org/feed")):
            self.client.put(url, json=cfg).raise_for_status()
            response = httpx.Response(403, request=httpx.Request("GET", "https://example.org/feed"))
            with patch.object(httpx.AsyncClient, "get", return_value=response) as get:
                for _ in range(2):
                    self.assertEqual(self.client.post(self.url + "/run").json()["results"]["zhihu"]["status"], "denied")
                self.assertEqual(get.await_count, 1)
            self.client.put(url, json=cfg).raise_for_status()
            settings.WAVES_FEED_URL = HttpUrl("https://elsewhere.example/feed")
            with patch.object(httpx.AsyncClient, "get") as get:
                self.assertEqual(self.client.post(self.url + "/run").json()["results"]["zhihu"]["status"], "feed_changed")
                get.assert_not_awaited()

    def test_engagement_rank_paging_ties_filters_and_export(self):
        posts = [dict(POST, external_id="a", likes=7, comments=3, shares=2, favorites=1),
                 dict(POST, external_id="b", likes=13, source="weibo"),
                 dict(POST, external_id="c", likes=0), dict(POST, external_id="d"),
                 dict(POST, external_id="e", likes=1, text="Great!", region="广东")]
        self.client.post(self.url + "/import", json=posts).raise_for_status()
        endpoint = self.url + "/overview"
        newest = self.client.get(endpoint).raise_for_status().json()
        self.assertEqual(newest["ranked_total"], 4)
        self.assertEqual(newest["items"][0]["heat_rank"], 3)
        ordered = self.client.get(endpoint + "?sort=heat").raise_for_status().json()["items"]
        self.assertEqual([(m["heat"], m["heat_rank"]) for m in ordered],
                         [(13, 1), (13, 1), (1, 3), (0, 4), (None, None)])
        page = self.client.get(endpoint + "?sort=heat&limit=2&offset=2").json()
        self.assertEqual([m["id"] for m in page["items"]], [m["id"] for m in ordered[2:4]])
        section = self.client.get(endpoint + "?sort=heat&source=zhihu&region=广东").json()
        self.assertEqual(section["items"][0]["heat_rank"], 1)
        self.assertEqual(self.client.get(endpoint + "?sort=heat", headers=self.b).status_code, 404)
        self.assertEqual(self.client.get(endpoint + "?sort=unknown").status_code, 422)
        import csv
        export = self.client.get(self.url + "/report.csv?sort=heat").content.decode("utf-8-sig")
        rows = list(csv.DictReader(export.splitlines()))
        self.assertEqual([r["热度排名"] for r in rows], ["1", "1", "3", "4", ""])
        self.assertEqual([r["互动热度"] for r in rows], ["13", "13", "1", "0", ""])
        for bad in (-1, True, 0.5, 10**12+1):
            self.assertEqual(self.client.post(self.url + "/import", json=[dict(POST, likes=bad)]).status_code, 422)

    def test_engagement_refresh_only_updates_counters(self):
        url = self.url
        post = dict(POST, text=TASK["keyword"]+" 投诉", likes=8, comments=2)
        self.client.post(url+"/import", json=[post, dict(post, shares=1)]).raise_for_status()
        first = self.client.get(url+"/overview").json()["items"][0]
        self.assertEqual(first["heat"], 11)
        self.client.post(url+f"/alerts/{first['alert_id']}/read").raise_for_status()
        async def again(client, source, keyword, cfg):
            return [Post(**dict(post, text=TASK["keyword"]+" 好用", comments=None, likes=0,
                                favorites=3))] if source=="zhihu" else []
        with patch("listening_ripples.monitoring.service.analyze", new_callable=AsyncMock) as analyze_post, \
                patch.object(sources, "fetch", again):
            job = self.client.post(url+"/run").raise_for_status().json()
            self.assertEqual(job["results"]["zhihu"]["added"], 0)
            analyze_post.assert_not_awaited()
        stats = self.client.get(url+"/overview?sort=heat").json()
        self.assertEqual((stats["total"], stats["alerts"], stats["unread"]), (1, 1, 0))
        last = stats["items"][0]
        for field in ("id", "risk", "text", "alert_id", "collected_at", "summary"):
            self.assertEqual(last[field], first[field])
        self.assertEqual((last["likes"], last["comments"], last["shares"], last["favorites"], last["heat"]),
                         (0, 2, 1, 3, 6))

    def test_hourly_heat_and_drilldown_match_filtered_posts(self):
        day = 20000 * 86400
        with patch("listening_ripples.monitoring.report.now", return_value=day+7200):
            for seconds, rows in [
                (-1, [dict(POST, external_id="before", text="昨日太贵")]),
                (0, [dict(POST, external_id="first", text="杭州门店，申请退款", region="江苏省"),
                     dict(POST, external_id="second", text="失望", source="weibo")]),
                (3599, [dict(POST, external_id="third", text="体验好用", region="江苏")]),
                (3600, [dict(POST, external_id="last", text="新款上架")]),
            ]:
                with patch("listening_ripples.monitoring.service.now", return_value=day+seconds):
                    self.client.post(self.url+"/import", json=rows).raise_for_status()

            url = self.url + "/overview?days=2&limit=1"
            stats = self.client.get(url).raise_for_status().json()
            self.assertEqual(stats["hours"], [
                dict(timestamp=day-3600, total=1, negative=1, alerts=0),
                dict(timestamp=day, total=3, negative=2, alerts=1),
                dict(timestamp=day+3600, total=1, negative=0, alerts=0),
            ])
            self.assertEqual(stats["trend"][-1]["negative"], 2)
            self.assertEqual(stats["total"], sum(s["total"] for s in stats["hours"]))
            self.assertEqual(len(stats["items"]), 1)
            self.assertEqual(len(self.client.get(self.url+"/overview?days=1").json()["hours"]), 2)
            self.assertEqual(self.client.get(url+"&region=江苏").json()["hours"], [
                dict(timestamp=day, total=2, negative=1, alerts=1)])
            self.assertEqual(self.client.get(url+"&risk=3").json()["hours"], [])
            drill = url + f"&hour={day}"
            self.assertEqual(self.client.get(drill).json()["total"], 3)
            self.assertEqual(self.client.get(drill+"&heat_metric=negative").json()["total"], 2)
            alert = self.client.get(drill+"&heat_metric=alerts").json()
            self.assertEqual(alert["total"], 1)
            self.assertIn("申请退款", alert["items"][0]["text"])
            self.assertEqual(self.client.get(drill+"&heat_metric=alerts&source=weibo").json()["total"], 0)
            self.assertEqual(self.client.get(drill, headers=self.b).status_code, 404)
            self.assertEqual(self.client.get(url+"&hour=42").status_code, 422)
            self.assertEqual(self.client.get(drill+"&heat_metric=bad").status_code, 422)

    def test_map_counts_all_pages_and_separates_metadata_from_mentions(self):
        posts = [
            dict(POST, region="IP属地：浙江省", text="在深圳和广州体验了两次，上海店也好用"),
            dict(POST, external_id="b", region="广州市", text="北京、北京都要求退款"),
            dict(POST, external_id="c", region="海外", text="上海店太贵"),
            dict(POST, external_id="d", source="weibo", text="好用"),
        ]
        self.client.post(self.url + "/import", json=posts).raise_for_status()

        def stats(params=""):
            return self.client.get(self.url + "/overview?limit=1" + params).raise_for_status().json()

        result = stats()
        self.assertEqual((result["total"], len(result["items"])), (4, 1))
        origin, places = (result["geography"][k] for k in ("region", "place"))
        self.assertEqual((origin["covered"], places["covered"]), (2, 3))
        self.assertEqual(origin["areas"]["广东"], dict(total=1, negative=1, alerts=1))
        self.assertEqual(places["areas"]["广东"], dict(total=1, negative=0, alerts=0))
        self.assertEqual(places["areas"]["上海"], dict(total=2, negative=1, alerts=0))
        self.assertEqual(stats("&region=unknown")["total"], 2)
        self.assertEqual(stats("&place=unknown")["total"], 1)
        self.assertEqual(stats("&place=上海&sentiment=negative")["total"], 1)
        self.assertEqual(stats("&source=weibo")["geography"]["region"]["covered"], 0)
        self.assertEqual(stats("&region=广东省&risk=2")["items"][0]["places"], ["北京"])
        self.assertEqual(stats("&place=广州")["items"][0]["region"], "浙江")
        self.assertEqual(stats("&region=北京")["total"], 0)
        self.assertEqual(self.client.get(self.url + "/overview?place=invalid").status_code, 422)
        self.assertEqual(self.client.get(self.url + "/overview?region=广东", headers=self.b).status_code, 404)
        export = self.client.get(self.url + "/report.csv?place=上海").content.decode("utf-8-sig")
        self.assertIn("发布属地,提及地区", export)
        self.assertIn('浙江,"广东,上海"', export)
        self.assertNotIn("退款", export)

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

    def test_selected_collection_only_fetches_requested_sources(self):
        scheduled = self.client.put(self.url, json=dict(TASK, enabled=True)).raise_for_status().json()
        path = self.url + "/run"

        async def fetch_one(client, source, keyword, cfg):
            if source == "douyin":
                raise sources.SourceError("denied")
            return [Post(**dict(POST, source=source, text=keyword + POST["text"]))]

        with patch.object(sources, "fetch", side_effect=fetch_one) as fetch:
            for selection in ([], None, ["unknown"], ["zhihu", "xiaohongshu"], ["weibo", "weibo"]):
                self.assertEqual(self.client.post(path, json={"sources": selection}).status_code, 422)
            self.assertEqual(self.client.post(path, json={"sources": ["zhihu"]}, headers=self.b).status_code, 404)
            fetch.assert_not_awaited()
            first = self.client.post(path, json={"sources": ["zhihu"]}).raise_for_status().json()
            self.assertEqual(list(first["results"]), ["zhihu"])
            self.assertEqual(first["results"]["zhihu"]["added"], 1)
            self.assertEqual(first["next_run"], scheduled["next_run"])
            second = self.client.post(path, json={"sources": ["douyin", "zhihu"]}).raise_for_status().json()
            self.assertEqual(second["sources"], TASK["sources"])
            self.assertEqual(second["next_run"], scheduled["next_run"])
            self.assertEqual(second["results"]["douyin"]["status"], "denied")
            self.assertEqual(second["results"]["zhihu"]["added"], 0)
            self.assertEqual([call.args[1] for call in fetch.await_args_list], ["zhihu", "zhihu", "douyin"])
            self.assertEqual(self.client.get(self.url + "/overview?alerts=true").json()["total"], 1)
            fetch.reset_mock()
            self.client.portal.call(run_due)
            self.assertEqual([call.args[1] for call in fetch.await_args_list], TASK["sources"])
            self.assertEqual(list(self.client.post(path, json={}).json()["results"]), TASK["sources"])

    def test_selected_collection_failure_keeps_schedule(self):
        saved = self.client.put(self.url, json=dict(TASK, enabled=True)).raise_for_status().json()
        self.addCleanup(self.client.put, self.url, json=TASK)
        path = self.url + "/run"
        with patch.object(sources, "fetch", side_effect=asyncio.TimeoutError):
            self.assertEqual(self.client.post(path, json={"sources": ["zhihu"]}).status_code, 504)
        result = self.client.post(path, json={"sources": ["weibo"]}).raise_for_status().json()
        self.assertEqual(result["next_run"], saved["next_run"])
        self.assertEqual(result["lease_until"], 0)

    def test_missing_permissions_and_scheduled_collection(self):
        result = self.client.post(self.url + "/run").json()
        self.assertTrue(all(x["status"] == "unconfigured" for x in result["results"].values()))
        self.assertEqual(self.client.put(self.url, json=dict(TASK, enabled=True)).status_code, 200)

        async def fake_fetch(client, source, keyword, cfg):
            if source != "zhihu":
                raise sources.SourceError("quota")
            return [Post(**dict(POST, text=TASK["keyword"] + POST["text"]))]

        with patch.object(sources, "fetch", new=AsyncMock(side_effect=fake_fetch)) as fetch:
            self.client.portal.call(run_due)
            self.client.portal.call(run_due)
            self.assertEqual(fetch.await_count, 3)
            r = self.client.post(self.url + "/run").json()["results"]
            self.assertEqual(r["zhihu"]["added"], 0)
            self.assertEqual(r["douyin"]["status"], "quota")
        self.assertEqual(self.client.get(self.url + "/overview").json()["total"], 1)

    def test_douyin_saved_probe_and_permission_status(self):
        url = "/api/v1/settings"
        probe = url + "/douyin/test"
        dy = {"device_id": "8241677744935186821", "token": "personal-douyin-secret"}
        self.addCleanup(self.client.patch, url, json={"douyin": None})
        self.client.patch(url, json={"douyin": dy}).raise_for_status()
        calls = []

        async def search(client, url, headers, params):
            self.assertEqual(url, sources.DOUYIN + "/dy_open_api/v1/search/video/")
            self.assertEqual(headers["access-token"], dy["token"])
            self.assertEqual(params["device_id"], int(dy["device_id"]))
            calls.append(params["keyword"])
            response = {"err_no": 28001018, "err_msg": "private upstream detail"}
            if len(calls) == 3:
                row = {"item_id": 7, "title": "private video"}
                response = {"err_no": 0, "data": {"data": {"video_list": [row]}}}
            return httpx.Response(200, request=httpx.Request("GET", url), json=response)

        with patch.object(httpx.AsyncClient, "get", search):
            self.assertEqual(self.client.post(probe, headers=self.b).json(), {"status": "unconfigured"})
            self.assertEqual(calls, [])
            denied = self.client.post(probe).raise_for_status()
            self.assertEqual(denied.headers["cache-control"], "no-store")
            self.assertEqual(denied.json(), {"status": "douyin_permission"})
            ran = self.client.post(self.url + "/run", json={"sources": ["douyin"]}).raise_for_status()
            self.assertEqual(ran.json()["results"]["douyin"]["status"], "douyin_permission")
            self.assertNotIn("private", ran.text)
            self.assertEqual(self.client.post(probe).json(), {"status": "ok", "received": 1})
        self.assertEqual(calls, ["春天", TASK["keyword"], "春天"])
        self.assertEqual(self.client.get(self.url + "/overview").json()["total"], 0)

    def test_preferences_are_private_and_used_by_collection(self):
        url = "/api/v1/settings"
        self.addCleanup(self.client.patch, url, json=dict(zhihu=None, douyin=None, weibo=None, xiaohongshu=None,
                                                         model=None, scheduled=True))
        dy = {"device_id": "8241677744935186821", "client_key": "private-key",
              "client_secret": "private-secret"}
        update = dict(zhihu="private-zhihu", weibo="private-weibo", douyin=dy, xiaohongshu="private-red",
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
            stored = conn.execute("SELECT douyin, zhihu, weibo, xiaohongshu FROM account_settings WHERE zhihu IS NOT NULL").fetchone()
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
            self.assertEqual(cfg.XIAOHONGSHU_ACCESS_TOKEN.get_secret_value(), update["xiaohongshu"])
            self.assertIsNone(settings.ZHIHU_ACCESS_SECRET)
            self.client.post(self.url + "/run", json={"sources": ["zhihu"]}).raise_for_status()
            selected = fetch.await_args.args[3]
            self.assertEqual(selected.ZHIHU_ACCESS_SECRET.get_secret_value(), update["zhihu"])
            self.assertIsNone(selected.DOUYIN_DEVICE_ID)
            self.assertIsNone(selected.WEIBO_CLI_TOKEN)
            self.assertIsNone(selected.XIAOHONGSHU_ACCESS_TOKEN)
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

    def test_cloud_opt_in_events_and_daily_report(self):
        url = "/api/v1/settings"
        self.addCleanup(self.client.patch, url, json={"model": None, "semantic": False})
        changes = {"model": "@deepseek", "semantic": True}
        self.assertEqual(self.client.patch(url, json=changes).status_code, 503)
        self.assertEqual(self.client.put(PUSH + "/bark", json={"ai_daily": True}).status_code, 422)
        settings.WAVES_DEEPSEEK_API_KEY = SecretStr("private-deepseek")
        settings.WAVES_DASHSCOPE_API_KEY = SecretStr("private-vector")
        saved = self.client.patch(url, json=changes).raise_for_status()
        self.assertNotIn("private-", saved.text)
        self.assertFalse(self.client.get(url, headers=self.b).json()["semantic"])
        schedule = self.configure_push(daily_at="09:00", ai_daily=True, alerts_only=False)
        posts = [POST, dict(POST, source="weibo", text="数据泄露"),
                 dict(POST, source="douyin", text="Great")]
        requests = []

        async def respond(client, endpoint, **kwargs):
            payload = kwargs["json"]
            headers = kwargs["headers"]
            requests.append(endpoint)
            if endpoint.endswith("/embeddings"):
                self.assertEqual(headers["Authorization"], "Bearer private-vector")
                vectors = [[1, 0], [1, 0], [0, 1]]
                items = [{"index": i, "embedding": vectors[i]} for i in reversed(range(len(payload["input"])))]
                data = {"data": items}
            else:
                self.assertTrue(endpoint.endswith("/chat/completions"))
                self.assertEqual(headers["Authorization"], "Bearer private-deepseek")
                self.assertEqual(payload["response_format"], {"type": "json_object"})
                text = payload["messages"][1]["content"]
                if text.startswith("{"):
                    report = json.loads(text)
                    self.assertEqual(report["total"], 3)
                    self.assertEqual(len(report["examples"]), 2)
                    self.assertNotIn("@name", text)
                    output = dict(overview="新增讨论", risks="线索待核实", follow_up="核对原文")
                else:
                    output = dict(summary=text, language="zh", risk=0, sentiment="neutral", topic="other")
                data = {"choices": [{"message": {"content": json.dumps(output)}}]}
            return httpx.Response(200, json=data, request=httpx.Request("POST", endpoint))

        with patch.object(settings, "WAVES_EMBEDDING_DIM", 2), \
                patch.object(httpx.AsyncClient, "post", new=respond), \
                patch.object(delivery, "deliver", new=AsyncMock(return_value="sent")) as send:
            for _ in range(2):
                self.client.post(self.url + "/import", json=posts).raise_for_status()
            self.assertEqual(len(requests), 4)
            all_rows = self.client.get(self.url + "/overview").raise_for_status().json()
            self.assertEqual((all_rows["total"], all_rows["alerts"]), (3, 2))
            grouped = self.client.get(self.url + "/overview?grouped=true").raise_for_status().json()
            self.assertEqual(grouped["total"], 2)
            self.assertEqual(sum(h["total"] for h in grouped["hours"]), 2)
            for bucket in grouped["hours"]:
                selected = self.client.get(self.url + "/overview?grouped=true&hour=" + str(bucket["timestamp"]))
                self.assertEqual(selected.json()["total"], bucket["total"])
            event = next(i for i in grouped["items"] if i["related"] == 2)
            self.assertEqual((event["risk"], event["source"], event["method"]), (3, "weibo", "deepseek_hybrid"))
            self.assertTrue(event["duplicate"])
            query = "/overview?event=" + event["event"]
            self.assertEqual(self.client.get(self.url + query).json()["total"], 2)
            self.assertEqual(self.client.get(self.url + query, headers=self.b).status_code, 404)
            self.assertEqual(len(self.client.get(self.url + "/report.csv?grouped=true").text.splitlines()), 3)
            with patch("listening_ripples.workers.push.now", return_value=schedule["next_run"]):
                self.client.portal.call(run_due_pushes)
            send.assert_awaited_once()
            self.assertIn("AI 日报", send.await_args.args[2])
            self.assertIn("核对原文", send.await_args.args[3])
        self.client.delete(self.url).raise_for_status()

    def test_cloud_failure_keeps_alerts_and_sends_plain_digest(self):
        url = "/api/v1/settings"
        settings.WAVES_DEEPSEEK_API_KEY = SecretStr("private-deepseek")
        settings.WAVES_DASHSCOPE_API_KEY = SecretStr("private-vector")
        self.addCleanup(self.client.patch, url, json={"model": None, "semantic": False})
        with patch.object(httpx.AsyncClient, "post", side_effect=httpx.ConnectTimeout("private")) as post, \
                patch.object(delivery, "deliver", new=AsyncMock(return_value="sent")) as send:
            self.client.post(self.url + "/import", json=[dict(POST, external_id="before")]).raise_for_status()
            post.assert_not_awaited()
            self.client.patch(url, json={"model": "@deepseek", "semantic": True}).raise_for_status()
            due = self.configure_push(daily_at="08:30", ai_daily=True)["next_run"]
            response = self.client.post(self.url + "/import", json=[POST]).raise_for_status()
            self.assertEqual(response.json()["results"]["import"]["semantic"], "unavailable")
            first = self.client.get(self.url + "/overview").json()["items"][0]
            self.assertEqual((first["method"], first["risk"]), ("fallback", 2))
            with patch("listening_ripples.workers.push.now", return_value=due):
                self.client.portal.call(run_due_pushes)
            self.assertEqual(post.await_count, 3)
            self.assertIn("新增预警 1", send.await_args.args[2])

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
        batch = [Post(**dict(POST, external_id=str(i), text=POST["text"] + " " * 3 + TASK["keyword"])) for i in range(6)]
        batch.append(Post(**dict(POST, external_id="urgent", text=TASK["keyword"] + " 数据泄露")))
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
            self.assertEqual(body.count(" · " + TASK["keyword"] + " · "), 5)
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

    def test_demo_removed_and_legacy_samples_excluded(self):
        from listening_ripples.models.monitoring import Monitor
        from listening_ripples.users.dependencies import async_db

        self.assertIn(self.client.post(BASE + "/demo").status_code, (404, 405))
        self.assertNotIn(BASE + "/demo", self.client.get("/api/v1/openapi.json").json()["paths"])
        self.assertEqual(self.client.post(BASE, json={**TASK, "demo": True}).status_code, 422)
        self.client.post(self.url + "/import", json=[POST]).raise_for_status()
        mid = int(self.url.rsplit("/", 1)[-1])

        async def mark_old_fixture():
            async with async_db.AsyncSessionLocal() as db:
                row = await db.get(Monitor, mid)
                row.demo = True
                await db.commit()

        self.client.portal.call(mark_old_fixture)
        dashboard = self.client.get(BASE).raise_for_status().json()
        self.assertNotIn(mid, [row["id"] for row in dashboard["monitors"]])
        self.assertNotIn(str(mid), dashboard["unread"])
        self.assertEqual(self.client.get(self.url + "/overview").status_code, 404)
        self.assertEqual(self.client.get(self.url + "/checks").status_code, 404)
        self.assertEqual(self.client.post(self.url + "/run").status_code, 404)
        self.assertEqual(self.client.post(self.url + "/import", json=[POST]).status_code, 404)


class Adapters(unittest.IsolatedAsyncioTestCase):
    def test_region_metadata_is_coarse_and_ignores_profiles(self):
        from listening_ripples.monitoring.regions import mentioned_places, post_region
        self.assertIsNone(post_region({"user": {"province": "广东"}, "ip": "127.0.0.1"}))
        self.assertEqual(post_region({"region_name": "发布于 上海"}), "上海")
        self.assertEqual(post_region({"ip_location": {"foo": "bar"}}, {"Province": "新疆维吾尔自治区"}), "新疆")
        self.assertEqual(mentioned_places("Visit Beijing, 上海、上海、杭州和深圳"), "北京,上海,浙江,广东")
        self.assertEqual(mentioned_places("NotShanghai"), "")

    def test_explicit_negation_and_defect(self):
        self.assertEqual(rules("官方澄清，充电盒没有起火").risk, 0)
        self.assertEqual(rules("没有起火，但有数据泄露").risk, 3)
        self.assertEqual(rules("才用两天就坏了").risk, 2)

    async def test_invalid_vectors_are_discarded(self):
        with patch.multiple(settings, WAVES_DASHSCOPE_API_KEY=SecretStr("test"), WAVES_EMBEDDING_DIM=2):
            for values in ([0, 0], [1], [1, "oops"]):
                def fake(request):
                    return httpx.Response(200, json={"data": [{"index": 0, "embedding": values}]})
                async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
                    self.assertEqual(await semantic.group(None, client, settings, 1, ["text"], 0), [])

    def test_zhihu_comment_sample_boundaries(self):
        for invalid in [None, {}, "text", [None, {}, {"Content": "  "}, {"Content": "\x00"}]]:
            self.assertEqual(sources.zhihu_featured(invalid), [])
        rows = [{"Content": "<p>A &amp; B</p>"}, {"Content": "A & B"}, {"Content": "x" * 4001}]
        (comment,) = sources.zhihu_featured(rows)
        self.assertEqual(comment.text, "A & B")
        self.assertEqual(sources.zhihu_featured(rows[::-1]), [comment])
        self.assertEqual(len(sources.zhihu_featured([{"Content": str(i)} for i in range(120)])), 100)

    async def test_official_protocols(self):
        def handler(request):
            self.assertNotIn("secret", str(request.url))
            if "zhihu.com" in request.url.host:
                self.assertEqual(request.headers["authorization"], "Bearer secret")
                self.assertEqual(request.url.params["Query"], TASK["keyword"])
                self.assertTrue(request.headers["x-request-timestamp"].isdigit())
                return httpx.Response(200, json={"Code": 0, "Data": {"Items": [
                    {"Title": "回答", "ContentText": "回答正文", "ContentType": "Answer", "ContentID": "1",
                     "VoteUpCount": 22, "CommentCount": 0}
                ]}})
            if request.method == "POST":
                self.assertEqual(json.loads(request.content)["grant_type"], "client_credential")
                return httpx.Response(200, json={"data": {"access_token": "test-token",
                                                        "expires_in": 7200, "error_code": 0}})
            self.assertEqual(request.headers["access-token"], "test-token")
            self.assertEqual(request.url.params["device_id"], "1234")
            return httpx.Response(200, json={"err_no": 0, "data": {"data": {"video_list": [
                {"title": "视频", "item_id": "1", "high_quality_text": "内容",
                 "statistics": {"digg_count": 22, "comment_count": "0", "collect_count": "1.2万+"}}
            ]}}})

        with patch.multiple(settings, ZHIHU_ACCESS_SECRET=SecretStr("secret"), DOUYIN_DEVICE_ID=1234,
                            DOUYIN_CLIENT_TOKEN=None, DOUYIN_CLIENT_KEY="test",
                            DOUYIN_CLIENT_SECRET=SecretStr("test"), WEIBO_CLI=Path(sys.executable),
                            WEIBO_CLI_TOKEN=SecretStr("secret")), patch.object(sources, "token_cache", return_value=sources.DouyinToken()):
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                for platform, content in (("douyin", "视频\n内容"), ("zhihu", "回答\n回答正文")):
                    posts = await sources.fetch(client, platform, TASK["keyword"])
                    self.assertEqual(posts[0].text, content)
                    self.assertEqual((posts[0].likes, posts[0].comments, posts[0].favorites), (22, 0, None))
                fixture = {"data": {"statuses": [{"idstr": "9", "text": "测试",
                                                  "reposts_count": 3, "attitudes_count": 5, "comments_count": 6,
                                                  "created_at": "Wed Jun 06 20:07:10 +0800 2012"}]}}
                with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                        [], 0, stdout=json.dumps(fixture).encode())) as run:
                    posts = await sources.fetch(client, "weibo", "测试")
                    self.assertEqual(posts[0].external_id, "9")
                    self.assertEqual((posts[0].likes, posts[0].shares, posts[0].comments), (5, 3, 6))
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
