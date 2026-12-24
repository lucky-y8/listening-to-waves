"""Offline, isolated API and durable worker scenarios. Never use real destinations."""

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

if __package__:
    from .registration_support import verified
else:
    from registration_support import verified
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, make_url, select, update

from listening_ripples.business import worker
from listening_ripples.business.models import PROTECTED, Incident, Job, now
from listening_ripples.config import settings
from listening_ripples.extensions.db_extension import AsyncSQLAlchemyExtension
from listening_ripples.main import app, migrate_local
from listening_ripples.monitoring import delivery, sources
from listening_ripples.monitoring.schemas import Post
from listening_ripples.users.dependencies import async_db

API = "/api/v2"
BODY = {"source": "zhihu", "external_id": "post-1", "text": "海岬耳机充电盒冒烟"}
SPEC = {"keyword": "海岬", "required": ["耳机"], "excluded": ["求购"], "sources": ["zhihu"]}
GRANT = {
    "evidence": "fixture-license",
    "expires": 2100000000,
    "display": True,
    "notify": True,
    "export": True,
}


class Workspace(unittest.TestCase):
    @classmethod
    def local_postgres(cls):
        url = make_url(settings.SQLALCHEMY_DATABASE_URI)
        if (
            settings.ENVIRONMENT != "local"
            or url.get_backend_name() != "postgresql"
            or url.host not in ("localhost", "127.0.0.1", "::1")
        ):
            raise RuntimeError("WAVES_TEST_LOCAL_PG needs a local PostgreSQL development connection")
        if sys.platform == "win32":
            cls.addClassCleanup(asyncio.set_event_loop_policy, asyncio.get_event_loop_policy())
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        schema = "waves_test_" + uuid4().hex
        engine = create_engine(url)
        cls.addClassCleanup(engine.dispose)
        with engine.begin() as conn:
            conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')

        def cleanup():
            with engine.begin() as conn:
                conn.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')

        cls.addClassCleanup(cleanup)
        scoped = url.update_query_dict({"options": "-csearch_path=" + schema})
        migration_engine = create_engine(scoped)
        try:
            with migration_engine.begin() as conn:
                if conn.exec_driver_sql("SELECT current_schema()").scalar_one() != schema:
                    raise RuntimeError("PostgreSQL test schema not selected")
                migrate_local(conn)
                policies = set(
                    conn.exec_driver_sql(
                        "SELECT tablename FROM pg_policies WHERE schemaname=current_schema() AND policyname='project_scope'"
                    ).scalars()
                )
                if policies != set(PROTECTED):
                    raise AssertionError("Unexpected PostgreSQL RLS policy coverage")
        finally:
            migration_engine.dispose()
        return AsyncSQLAlchemyExtension(scoped)

    @classmethod
    def setUpClass(cls):
        if os.environ.get("WAVES_TEST_LOCAL_PG") == "1":
            isolated = cls.local_postgres()
        else:
            tmp = tempfile.TemporaryDirectory()
            cls.addClassCleanup(tmp.cleanup)
            isolated = AsyncSQLAlchemyExtension(
                "sqlite+aiosqlite:///" + (Path(tmp.name) / "db.sqlite").as_posix()
            )
        for stub in [
            patch.multiple(async_db, engine=isolated.engine, AsyncSessionLocal=isolated.AsyncSessionLocal),
            patch.multiple(
                settings,
                ENVIRONMENT="local",
                SCHEDULER_ENABLED=False,
                ALLOW_REGISTRATION=True,
                WAVES_CONFIG_KEY=SecretStr(Fernet.generate_key().decode()),
            ),
        ]:
            stub.start()
            cls.addClassCleanup(stub.stop)
        cls.client = TestClient(app).__enter__()
        cls.addClassCleanup(cls.client.__exit__, None, None, None)
        cls.tokens = {}
        for name in ["admin", "lead", "agent", "stranger"]:
            data = {"email": name + "@example.org", "password": "test-password"}
            cls.client.post("/api/v1/users/register", json=verified(cls.client, data)).raise_for_status()
            token = cls.client.post("/api/v1/users/login", json=data).json()["access_token"]
            cls.tokens[name] = {"Authorization": "Bearer " + token}

    def call(self, path, data=None, who="admin", method=None, status=None, headers=None):
        url = path if path.startswith("/api") else self.base + path
        r = self.client.request(
            method or ("GET" if data is None else "POST"),
            url,
            json=data,
            headers={**self.tokens[who], **(headers or {})},
        )
        if status:
            self.assertEqual(r.status_code, status, r.text)
        else:
            self.assertLess(r.status_code, 300, r.text)
        return r.json() if r.content else None

    def setUp(self):
        self.pid = self.call(API + "/projects", {"name": "华东", "company": "海岬"})["id"]
        self.base = API + "/projects/" + self.pid
        for role in ("lead", "agent"):
            code = self.call("/invitations", {"email": role + "@example.org", "role": role})
            self.call(API + "/invitations/accept", {"code": code["code"]}, role)
        self.grant = self.call("/permits/zhihu", GRANT, method="PUT")["id"]
        self.call("/permits/" + self.grant + "/approve", {}, who="lead")
        self.mid = self.call("/monitors", SPEC)["id"]

    def upload(self, rows=None, mid=None, **kwargs):
        return self.call(
            "/monitors/" + (mid or self.mid) + "/import?historical=false", rows or [BODY], **kwargs
        )

    def work(self, urgent=True):
        with self.assertNoLogs(worker.log, level="ERROR"):
            self.client.portal.call(worker.tick, urgent)

    def test_discussion_grants_limits_cost_and_isolation(self):
        posts = [dict(BODY, text="海岬耳机发布", comment_items=[{"external_id": "a", "text": "冒烟"}])]
        self.upload(posts, status=403)
        self.call("/contract", {"order": "demo", "plan": "入门", "until": 2100000000, "comments": 1,
                                    "comments_rate": 90}, method="PUT")
        self.call("/permits/zhihu", dict(GRANT, comments=True), method="PUT")
        self.call("/permits/" + self.grant + "/approve", {}, who="lead")
        self.upload(posts)
        self.upload(posts)
        data = self.call("/usage")
        self.assertEqual(data["usage"]["comments"], 1)
        self.assertEqual(data["costs"]["millifen"]["comments"], 90)
        self.assertEqual(data["health"]["sources"][0]["source"], "zhihu")
        item = self.call("/items", who="lead")[0]
        url = "/items/" + item["id"] + "/comments"
        self.assertEqual(self.call(url, who="lead")["items"][0]["body"], "冒烟")
        self.call(url, who="stranger", status=404)
        self.assertEqual(self.call("/alerts")["rows"][0]["risk"], 3)
        posts[0]["comment_items"][0]["external_id"] = "b"
        self.upload(posts, status=429)
        self.call("/permits/zhihu", GRANT, method="PUT")
        self.call("/permits/" + self.grant + "/approve", {}, who="lead")
        self.call(url, who="lead", status=404)

    def test_case(self):
        self.call("/alerts", who="stranger", status=404)
        self.call("/invitations", {"email": "x@example.org", "role": "admin"}, who="agent", status=403)
        self.assertEqual(self.upload([BODY, BODY, {**BODY, "text": "求购海岬耳机"}])["added"], 1)
        self.assertEqual(self.upload()["added"], 0)
        other = self.call("/monitors", SPEC)["id"]
        self.assertEqual(self.upload(mid=other)["hits"], 1)
        self.assertEqual(self.call("/usage")["usage"]["items"], 1)
        (row,) = self.call("/alerts")["rows"]
        self.assertEqual(row["risk"], 3)
        path = "/alerts/" + row["id"] + "/actions"

        def act(a, v, who="agent", status=None, key=None, **extra):
            return self.call(
                path,
                dict(action=a, **extra),
                who,
                status=status,
                headers={"If-Match": str(v), "Idempotency-Key": key or "action-" + a},
            )

        act("read", 1)
        claimed = act("claim", 1)
        self.assertEqual(claimed, act("claim", 1))
        act("claim", 1, "lead", 412)
        act("update", 2, key="action-claim", note="checked", status=409)
        act("submit", 2, note="已处理", evidence="CRM-1", outcome="resolved")
        act("close", 3, note="done", status=403)
        act("close", 3, "lead", note="确认")
        self.assertFalse(self.call("/alerts")["rows"])
        self.upload([{**BODY, "text": "海岬耳机再次冒烟"}])
        self.assertEqual(self.call("/alerts")["rows"][0]["cycle"], 2)
        self.call("/permits/" + self.grant, method="DELETE")
        self.assertFalse(self.call("/items", who="lead"))
        self.upload(status=403)

    def test_historical_and_erasure(self):
        self.call("/monitors/" + self.mid + "/import", [BODY])
        self.assertFalse(self.call("/alerts")["rows"])
        (item,) = self.call("/items", who="lead")
        self.call("/items/" + item["id"], method="DELETE")
        self.assertEqual(self.upload()["rejected"], 1)

    def channel(self, mode):
        d = self.call(
            "/destinations",
            {
                "name": mode,
                "provider": "email",
                "mode": mode,
                "approval": "internal",
                "credentials": {"recipient": mode + "@example.org"},
            },
        )
        path = "/destinations/" + d["id"] + "/"
        self.call(path + "approve", {}, status=403)
        self.call(path + "approve", {}, "lead")
        self.call(path + "test", {})
        self.work()
        self.call(path + "verify", {}, "lead")
        return d

    def test_notifications(self):
        with patch.object(delivery, "deliver", AsyncMock(return_value="sent")) as mock:
            self.channel("urgent")
            self.channel("backup")
            self.upload()
            mock.side_effect = ["push_unreachable", "sent"]
            self.work()
            self.work()
            jobs = self.call("/jobs?kind=notify")
            self.assertEqual({j["state"] for j in jobs}, {"unknown", "sent"})
            self.assertEqual(mock.await_count, 4)
            self.assertNotIn("冒烟", str(mock.call_args_list))
            self.assertNotIn("example.org", str(self.call("/destinations")))

    def test_collection(self):
        self.call(
            "/permits/zhihu", {**GRANT, "collect": True, "credentials": {"zhihu": "fixture"}}, method="PUT"
        )
        self.call("/permits/" + self.grant + "/approve", {}, "lead")
        h = {"Idempotency-Key": "request-123"}
        path = "/monitors/" + self.mid + "/runs"
        job = self.call(path, {}, headers=h)
        with patch.object(sources, "fetch", AsyncMock(return_value=[Post(**BODY)])) as mock:
            self.work(False)
            self.assertEqual(mock.await_count, 1)
        self.assertEqual(self.call(path, {}, headers=h)["id"], job["id"])
        self.assertEqual(self.call("/jobs/" + job["id"])["state"], "partial")
        self.assertEqual(len(self.call("/alerts")["rows"]), 1)

    def test_zhihu_collection_respects_comment_permission_and_budget(self):
        self.call("/contract", {"order": "fixture", "plan": "入门", "until": 2100000000,
                                "comments": 1}, method="PUT")
        content = Post(**dict(BODY, text="海岬耳机发布"),
                       comment_items=sources.zhihu_featured([{"Content": "冒烟"}, {"Content": "推荐"}]))
        path = "/monitors/" + self.mid + "/runs"
        for allowed in (False, True):
            self.call("/permits/zhihu", dict(GRANT, collect=True, comments=allowed,
                                              credentials={"zhihu": "fixture"}), method="PUT")
            self.call("/permits/" + self.grant + "/approve", {}, "lead")
            job = self.call(path, {}, headers={"Idempotency-Key": "collect-" + str(allowed)})
            with patch.object(sources, "fetch", AsyncMock(return_value=[content])) as fetch:
                self.work(False)
                fetch.assert_awaited_once()
            self.assertEqual(self.call("/jobs/" + job["id"])["state"], "partial")
            self.assertEqual(self.call("/usage")["usage"].get("comments", 0), int(allowed))
            (item,) = self.call("/items", who="lead")
            self.assertEqual(item["discussion"], allowed)
            self.assertEqual(len(self.call("/alerts")["rows"]), int(allowed))
        sample = self.call("/items/" + item["id"] + "/comments", who="lead")
        self.assertEqual([r["body"] for r in sample["items"]], ["冒烟"])

    def test_reminders(self):
        self.upload()

        async def expire():
            async with async_db.AsyncSessionLocal() as db:
                await db.execute(
                    update(Incident).where(Incident.project_id == self.pid).values(remind=0, deadline=0)
                )
                await db.commit()

        self.client.portal.call(expire)
        self.work()
        self.work()
        self.assertEqual(len(self.call("/jobs?kind=sla")), 1)
        self.assertEqual(len(self.call("/alerts?status=overdue")["rows"]), 1)
        self.assertEqual(self.call("/overview")["missed_claims"], 1)

    def test_internal_report_local_day_and_revocation(self):
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        from listening_ripples.business import reports

        self.upload()
        local = datetime.fromtimestamp(now(), ZoneInfo("Asia/Shanghai"))
        morning = (local + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        stamp = int(morning.timestamp())
        with (
            patch.object(worker, "now", return_value=stamp),
            patch.object(reports, "now", return_value=stamp),
        ):
            for _ in range(2):
                for jid in self.client.portal.call(worker.plan, self.pid, False):
                    self.client.portal.call(worker.execute, self.pid, jid)
            (report,) = self.call("/reports")
            self.assertTrue(report["internal"])
            self.assertEqual(report["stats"]["total"], 1)
            self.assertEqual(len(report["stats"]["attention"]), 1)
            self.assertNotIn("海岬", str(report))
            self.call("/reports/" + report["id"] + "/approve", {}, status=403)
            self.call("/reports/" + report["id"] + "/download", {}, who="lead", status=403)
            self.call("/permits/" + self.grant, method="DELETE")
            self.assertEqual(self.call("/reports"), [])

    def test_snapshot_approval_recheck(self):
        self.upload()
        s = self.call("/overview")
        self.assertEqual((s["total"], s["hits"], s["critical"]), (1, 1, 1))
        self.assertEqual(sum(x["count"] for x in s["trend"]), 1)
        r = self.call("/reports", {"purpose": "客服周会"}, who="lead")
        path = "/reports/" + r["id"]
        self.call(path + "/approve", {}, who="lead", status=403)
        self.call(path + "/approve", {})
        csv = self.client.post(self.base + path + "/download", headers=self.tokens["lead"])
        self.assertEqual(csv.status_code, 200, csv.text)
        self.assertNotIn("海岬", csv.text)
        self.assertIn("zhihu", csv.text)
        self.call("/permits/" + self.grant, method="DELETE")
        self.call(path + "/download", {}, who="lead", status=404)

    def test_quota_and_correction(self):
        self.call("/contract", {"order": "test", "items": 1, "until": 2100000000}, method="PUT")
        self.upload()
        self.upload([{**BODY, "external_id": "2"}], status=429)
        self.assertEqual(self.call("/usage")["warnings"], ["items"])
        item = self.call("/items", who="lead")[0]
        path = "/items/" + item["id"]
        self.call(
            path + "/review",
            {"risk": 1, "sentiment": "neutral", "topic": "product", "reason": "误报"},
            who="lead",
        )
        self.call(path + "/reanalyze", {}, who="lead", status=409)
        self.call("/contract", {"order": "test", "active": False, "until": 2100000000}, method="PUT")
        self.upload(status=409)

    def test_invitation_registration_rejects_public_and_replaced_codes(self):
        from listening_ripples.users import verification

        who = {"email": "second-invite@example.org", "password": "private-password"}
        target = {"email": who["email"], "role": "agent"}
        code = self.call("/invitations", target)["code"]
        public = verified(self.client, who)
        signup = API + "/invitations/signup"
        self.call(signup, dict(code=code, **public), status=400)
        with patch.object(verification, "now", return_value=verification.now() + 61):
            invited = verified(self.client, who, invitation=code)
            self.call("/api/v1/users/register", invited, status=400)
            replacement = self.call("/invitations", target)["code"]
            self.call(signup, dict(code=code, **invited), status=404)
            self.call(signup, dict(code=replacement, **invited), status=400)
        self.assertEqual(self.client.post("/api/v1/users/login", json=who).status_code, 401)

    def test_revocation(self):
        code = self.call("/invitations", {"email": "extra@example.org", "role": "agent"})["code"]
        who = {"email": "extra@example.org", "password": "extra-password"}
        with patch.object(settings, "ALLOW_REGISTRATION", False):
            self.call(API + "/invitations/signup", dict(code=code, **who), status=422)
            self.call("/api/v1/users/registration-code", {"email": "wrong@example.org",
                                                       "invitation_code": code}, status=404)
            data = verified(self.client, who, invitation=code)
            self.call(API + "/invitations/signup", dict(code=code, **data))
        token = self.client.post("/api/v1/users/login", json=who).json()
        self.tokens["extra"] = {"Authorization": "Bearer " + token["access_token"]}
        self.call(API + "/invitations/accept", {"code": code}, who="extra", status=404)
        self.call("/members/" + str(token["user"]["id"]), method="DELETE")
        self.call("/alerts", who="extra", status=401)
        token = self.client.post("/api/v1/users/login", json=who).json()
        self.tokens["extra"] = {"Authorization": "Bearer " + token["access_token"]}
        self.call("/alerts", who="extra", status=404)

    def test_mfa(self):
        import base64

        from cryptography.hazmat.primitives.hashes import SHA1
        from cryptography.hazmat.primitives.twofactor.totp import TOTP

        data = {"email": "mfa@example.org", "password": "temporary-password"}
        self.client.post("/api/v1/users/register", json=verified(self.client, data)).raise_for_status()
        token = self.client.post("/api/v1/users/login", json=data).json()["access_token"]
        self.tokens["mfa"] = {"Authorization": "Bearer " + token}
        info = self.call(API + "/account/enroll", {}, who="mfa")
        otp = TOTP(base64.b32decode(info["secret"]), 6, SHA1(), 30)
        code = otp.generate(now()).decode()
        self.call(API + "/account/confirm", {"code": code, "challenge": info["challenge"]}, who="mfa")
        self.call(API + "/projects", who="mfa", status=401)
        self.assertEqual(self.client.post("/api/v1/users/login", json=data).status_code, 401)
        with patch("listening_ripples.business.identity.now", return_value=now() + 60):
            self.client.post(
                "/api/v1/users/login", json=dict(**data, code=otp.generate(now() + 60).decode())
            ).raise_for_status()

    def test_model_fallback(self):
        self.call("/contract", {"order": "test", "models": 2, "until": 2100000000}, method="PUT")
        self.call("/permits/zhihu", {**GRANT, "model": "deepseek"}, method="PUT")
        self.call("/permits/" + self.grant + "/approve", {}, "lead")
        self.upload()
        self.assertEqual(len(self.call("/alerts")["rows"]), 1)
        with patch.object(settings, "WAVES_DEEPSEEK_API_KEY", None):
            self.work(False)
        self.assertEqual(self.call("/items", who="lead")[0]["analysis"]["method"], "fallback")
        self.assertEqual(self.call("/usage")["usage"].get("successful_analysis", 0), 0)

    def test_legacy_mapping_dry_run_idempotent(self):
        from listening_ripples.business.core import bind
        from listening_ripples.business.manage import migrate
        from listening_ripples.business.models import Hit, Item
        from listening_ripples.models.monitoring import Alert, Mention, Monitor

        owner = self.call(API + "/projects", who="stranger")["user"]

        async def migrate_twice():
            async with async_db.AsyncSessionLocal() as db:
                for index in range(2):
                    m = Monitor(
                        owner_id=owner,
                        keyword="海岬",
                        sources=["zhihu"],
                        locale="zh",
                        enabled=True,
                        next_run=now(),
                        threshold=2,
                        interval_minutes=60,
                    )
                    db.add(m)
                    await db.flush()
                    item = Mention(
                        monitor_id=m.id,
                        source="zhihu",
                        external_id="legacy-id",
                        text="海岬退款",
                        collected_at=now(),
                        origin="import",
                        language="zh",
                        summary="退款",
                        sentiment="negative",
                        topic="service",
                        risk=2,
                        method="rules",
                    )
                    db.add(item)
                    await db.flush()
                    db.add(Alert(mention_id=item.id, read_at=now()))
                await db.commit()
                result = await migrate(db, owner)
                self.assertFalse(result["applied"])
                self.assertTrue(m.enabled)
                result = await migrate(db, owner, True)
                repeated = await migrate(db, owner, True)
                self.assertEqual(result, repeated)
                pid = result["project"]
                await bind(db, pid)
                self.assertEqual(len((await db.scalars(select(Hit).where(Hit.project_id == pid))).all()), 2)
                self.assertEqual(len((await db.scalars(select(Item).where(Item.project_id == pid))).all()), 1)
                self.assertIsNone(await db.scalar(select(Job.id).where(Job.project_id == pid)))
                self.assertTrue(m.enabled)

        self.client.portal.call(migrate_twice)

    def test_daily_digest_is_project_scoped(self):
        async def advance():
            from listening_ripples.business.models import Destination

            async with async_db.AsyncSessionLocal() as db:
                await db.execute(
                    update(Destination).where(Destination.project_id == self.pid).values(due=now() + 1)
                )
                await db.commit()

        with patch.object(delivery, "deliver", AsyncMock(return_value="sent")) as sender:
            d = self.call(
                "/destinations",
                {
                    "name": "摘要",
                    "provider": "email",
                    "mode": "digest",
                    "interval": 15,
                    "approval": "internal",
                    "credentials": {"recipient": "digest@example.org"},
                },
            )
            path = "/destinations/" + d["id"] + "/"
            self.call(path + "approve", {}, "lead")
            self.call(path + "test", {})
            self.work()
            self.call(path + "verify", {}, "lead")
            self.upload()
            self.client.portal.call(advance)
            with patch.object(worker, "now", return_value=now() + 2):
                self.work(False)
            self.work()
            self.assertIn("本期新增 1 条", sender.call_args.args[-1])
            self.assertNotIn("冒烟", sender.call_args.args[-1])

    def test_new_destination_never_receives_old_queue(self):
        with patch.object(delivery, "deliver", AsyncMock(return_value="sent")) as sender:
            d = self.channel("urgent")
            self.upload()
            self.call(
                "/destinations/" + d["id"],
                {
                    "name": "替换",
                    "provider": "email",
                    "mode": "urgent",
                    "approval": "internal",
                    "credentials": {"recipient": "replacement@example.org"},
                },
                method="PUT",
            )
            self.work()
            self.assertEqual(sender.await_count, 1)
            self.assertEqual(self.call("/jobs?kind=notify")[0]["state"], "held")

    def test_eval_does_not_mix_distribution_or_training(self):
        from listening_ripples.business.evaluate import evaluate

        row = {
            "id": "a",
            "source": "zhihu",
            "language": "zh",
            "gold": 3,
            "event": "1",
            "sample": "urgent",
            "split": "test",
            "text": "冒烟",
        }
        score = evaluate([row])["zhihu/zh"]
        self.assertEqual(score["urgent_recall"]["rate"], 1)
        self.assertIsNone(score["alert_precision"]["rate"])
        self.assertFalse(score["passed"])
        with self.assertRaises(ValueError):
            evaluate([row, {**row, "id": "b", "split": "train"}])

    def test_source_pages_and_cursor(self):
        self.call(
            "/permits/douyin",
            {**GRANT, "collect": True, "credentials": {"douyin": {"device_id": "123", "token": "fixture"}}},
            method="PUT",
        )
        grant = next(g for g in self.call("/permits") if g["source"] == "douyin")
        self.call("/permits/" + grant["id"] + "/approve", {}, "lead")
        mid = self.call("/monitors", {**SPEC, "sources": ["douyin"], "pages": 2})["id"]
        job = self.call("/monitors/" + mid + "/runs", {}, headers={"Idempotency-Key": "douyin-pages-1"})
        post = Post(**{**BODY, "source": "douyin"})
        with patch.object(
            sources, "douyin_page", AsyncMock(side_effect=[([post], 10, True), ([post], None, True)])
        ) as page:
            self.work(False)
            self.work(False)
            self.assertEqual(page.call_args.args[-1], 10)
        self.assertEqual(self.call("/jobs/" + job["id"])["state"], "done")
        self.assertEqual(self.call("/usage")["usage"]["items"], 1)

    def test_scheduler_starts_alongside_personal_jobs(self):
        from listening_ripples.main import lifespan

        async def startup():
            with (
                patch.object(settings, "SCHEDULER_ENABLED", True),
                patch("listening_ripples.main.schedule", new_callable=AsyncMock) as personal,
                patch.object(worker, "loop", new_callable=AsyncMock) as team,
            ):
                async with lifespan(app):
                    await asyncio.sleep(0)
                    from listening_ripples.monitoring.conversation import run_briefs
                    from listening_ripples.workers.push import run_due_pushes
                    self.assertEqual(personal.await_count, 3)
                    personal.assert_any_await()
                    personal.assert_any_await(run_due_pushes, delay=5)
                    personal.assert_any_await(run_briefs, delay=15)
                    team.assert_any_await(True)
                    team.assert_any_await(False)

        self.client.portal.call(startup)

    def test_revoked_link_does_not_backfill(self):
        path = "/api/v1/monitors/" + str(
            self.call("/api/v1/monitors", {"keyword": "海岬", "sources": ["zhihu"]})["id"]
        )
        self.call(path + "/team", {"project_id": self.pid}, method="PUT")
        self.call(path + "/import", [{**BODY, "external_id": "before-expiry"}])
        self.call("/permits/" + self.grant, method="DELETE")
        self.call(path + "/import", [BODY])
        self.assertEqual(self.call(path + "/overview")["total"], 2)
        self.assertIn("受限", self.call(path + "/overview")["team"]["state"])
        new = self.call("/permits/zhihu", GRANT, method="PUT")
        self.call("/permits/" + new["id"] + "/approve", {}, who="lead")
        self.work(False)
        self.assertEqual(self.call("/items", who="lead"), [])

    def test_monitor_pipeline_check_and_delivery(self):
        """Only the provider responses and the final SMTP connection are simulated."""
        import json
        import httpx
        from listening_ripples.workers.push import run_due_pushes

        base, config = "/api/v1/monitors", "/api/v1/settings"
        channel = config + "/push/email"
        mid = self.call(base, {"keyword": "海岬", "sources": ["zhihu"], "exact_match": True,
                               "threshold": 2, "enabled": True})["id"]
        path = f"{base}/{mid}"
        check = path + "/checks"
        self.addCleanup(self.call, path, method="DELETE")
        self.call(check, who="stranger", status=404)
        initial = self.call(check)
        self.assertEqual(initial["sources"], {"zhihu": "unconfigured"})
        self.assertEqual(initial["counts"]["posts"], 0)
        self.assertFalse(initial["channels"])
        self.assertIsNone(initial["team"])
        prefs = self.call(config)
        self.call(config, dict(zhihu="private-source-key", scheduled=True, model="@custom",
                               llm=dict(base_url=prefs["llm_urls"][0], model="test", api_key="test-model"),
                               semantic=True, embedding=dict(base_url=prefs["embedding_urls"][0],
                               model="test", api_key="test-vector", dimensions=2)), method="PATCH")
        self.addCleanup(self.call, config, dict(zhihu=None, model=None, llm=None, embedding=None,
                                                scheduled=False), method="PATCH")
        self.call(path + "/team", {"project_id": self.pid}, method="PUT")
        self.call(channel, {"credentials": {"recipient": "sink@example.org"}}, method="PUT")
        self.addCleanup(self.call, channel, method="DELETE")
        self.assertEqual(self.call(check)["channels"][0]["state"], "briefOff")
        self.call(channel, {"enabled": True, "risk_levels": [1]}, method="PUT")
        self.assertEqual(self.call(check)["channels"][0]["state"], "riskConflict")
        plan = self.call(channel, dict(enabled=True, instant=True, risk_levels=[3],
                                      report_at="09:00", weekdays=[1, 2, 3, 4, 5]), method="PUT")

        async def respond(client, request, **kwargs):
            url = str(request.url)
            if request.method == "GET":
                self.assertEqual(request.url.params["Query"], "海岬")
                items = [dict(ContentType="article", ContentID=i, Title=title)
                         for i, title in enumerate([BODY["text"], "无关产品", BODY["text"]])]
                return httpx.Response(200, request=request, json={"Code": 0, "Data": {"Items": items}})
            payload = json.loads(request.content)
            if url.endswith("/embeddings"):
                data = {"data": [{"index": i, "embedding": [1, 0]} for i in range(len(payload["input"]))]}
            else:
                self.assertTrue(url.endswith("/chat/completions"))
                text = payload["messages"][1]["content"]
                if text.startswith("{"):
                    self.assertEqual(len(json.loads(text)["examples"]), 1)
                    result = dict(overview="合并讨论", risks="待核实", follow_up="核对原文")
                else:
                    result = dict(summary=text, language="zh", risk=0, sentiment="neutral", topic="other")
                data = {"choices": [{"message": {"content": json.dumps(result)}}]}
            return httpx.Response(200, request=request, json=data)

        with (
            patch.object(httpx.AsyncClient, "send", respond),
            patch.multiple(settings, SCHEDULER_ENABLED=True, WAVES_SMTP_HOST="127.0.0.1",
                           WAVES_SMTP_TLS="ssl", WAVES_SMTP_FROM="sender@example.org",
                           WAVES_SMTP_USER=None, WAVES_SMTP_PASSWORD=None),
            patch.object(delivery.smtplib, "SMTP_SSL") as smtp,
        ):
            inbox = smtp.return_value.__enter__.return_value.send_message
            self.call(path + "/run", {})
            info = self.call(check)
            self.assertEqual(info, self.call(check))
            self.assertEqual(info["schedule"], "active")
            self.assertEqual(info["sources"], {"zhihu": "configured"})
            self.assertEqual(info["results"]["zhihu"]["filtered"], 1)
            self.assertEqual(info["counts"], dict(posts=2, api=2, imports=0, comments=0,
                             rules=0, fallback=0, vectors=2, alerts=2, unread=2))
            self.assertEqual(info["channels"][0]["pending"], 2)
            self.assertEqual(info["channels"][0]["report_pending"], 2)
            for private in ("private-source-key", "sink@example.org", BODY["text"]):
                self.assertNotIn(private, str(info))
            inbox.assert_not_called()
            self.client.portal.call(run_due_pushes)
            self.call(path + "/run", {})
            self.client.portal.call(run_due_pushes)
            self.assertEqual(inbox.call_count, 1)
            self.assertEqual(self.call(check)["results"]["zhihu"]["added"], 0)
            self.assertEqual(self.call(check)["channels"][0]["pending"], 0)
            self.assertEqual(self.call(check)["channels"][0]["report_pending"], 2)
            self.work(False)
            self.assertEqual(self.call(check)["team"], "已同步")
            case = self.call("/alerts")["rows"][0]
            for version, (action, extra) in enumerate([
                ("claim", {}), ("submit", dict(note="已处理", evidence="CRM-1", outcome="resolved")),
                ("close", dict(note="确认")),
            ], 1):
                self.call("/alerts/" + case["id"] + "/actions", dict(action=action, **extra),
                          "lead" if action == "close" else "agent",
                          headers={"If-Match": str(version), "Idempotency-Key": "pipeline-" + action})
            with patch("listening_ripples.workers.push.now", return_value=plan["next_report"]):
                self.client.portal.call(run_due_pushes)
                self.client.portal.call(run_due_pushes)
            self.assertEqual(inbox.call_count, 2)
            mail = inbox.call_args.args[0]
            self.assertEqual(mail["To"], "sink@example.org")
            self.assertIn("核对原文", mail.get_content())
            self.assertEqual(self.call(check)["channels"][0]["report_pending"], 0)

    def test_existing_monitor_team_opt_in(self):
        base = "/api/v1/monitors"
        mid = self.call(base, {"keyword": "海岬", "sources": ["zhihu"]})["id"]
        path = f"{base}/{mid}"
        self.call(path + "/import", [BODY])
        self.assertNotIn("team", self.call(path + "/overview"))
        self.call(path + "/team", {"project_id": self.pid}, method="PUT", who="stranger", status=404)
        self.call(path + "/team", {"project_id": self.pid}, method="PUT")
        overview = self.call(path + "/overview")
        self.assertEqual(overview["team"]["cases"], {})
        aid = overview["items"][0]["alert_id"]
        self.call(path + f"/team/alerts/{aid}", {})
        self.assertIn(str(aid), self.call(path + "/overview")["team"]["cases"])
        self.call(path + "/import", [{**BODY, "external_id": "new"}])
        self.work(False)
        self.assertEqual(len(self.call("/alerts")["rows"]), 2)
        self.assertEqual(self.call(path + "/overview")["unread"], 2)
        self.call(path + "/import", [{**BODY, "external_id": "detached"}])
        self.call(path + "/team", method="DELETE")
        self.work(False)
        self.assertEqual(len(self.call("/alerts")["rows"]), 2)
        self.assertEqual(self.call(path + "/overview")["total"], 3)
        self.call(path, method="DELETE")

    def test_spike(self):
        self.assertIsNone(worker.spike_detect(21, [6] * 4))
        self.assertTrue(worker.spike_detect(20, [6] * 7)["trigger"])
        self.assertFalse(worker.spike_detect(18, [6] * 7)["trigger"])
