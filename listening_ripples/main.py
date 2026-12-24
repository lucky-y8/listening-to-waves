import asyncio
import sys
from uuid import uuid4
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from listening_ripples.config import settings
from listening_ripples.business import admin, identity, cases, ingest, outbox, worker, reports, bridge
from listening_ripples.initialization import api_router
from listening_ripples.monitoring import connectors, conversation
from listening_ripples.users.dependencies import async_db
from listening_ripples.workers.scheduler import schedule
from listening_ripples.workers.push import run_due_pushes

if settings.SENTRY_DSN and settings.ENVIRONMENT != "local":
    import sentry_sdk

    sentry_sdk.init(dsn=str(settings.SENTRY_DSN), send_default_pii=False)


def migrate_local(connection):
    config = Config(str(Path(__file__).with_name("alembic.ini")))
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.ENVIRONMENT == "local" and async_db.engine.dialect.name == "sqlite":
        async with async_db.engine.begin() as connection:
            await connection.run_sync(migrate_local)
    elif async_db.engine.dialect.name == "postgresql":
        # Fail startup if the database or the monitoring migration is unavailable.
        async with async_db.engine.connect() as connection:
            await connection.exec_driver_sql("SELECT bucket, digest, remaining FROM registration_challenge LIMIT 0")
            await connection.exec_driver_sql("SELECT id FROM monitor LIMIT 0")
            await connection.exec_driver_sql("SELECT keyword_level, region, places, likes, comments, shares, favorites, interaction_at FROM mention LIMIT 0")
            await connection.exec_driver_sql("SELECT owner_id, semantic, embedding, inherit_server FROM account_settings LIMIT 0")
            await connection.exec_driver_sql("SELECT id, ai_daily, instant, next_report FROM push_channel LIMIT 0")
            await connection.exec_driver_sql("SELECT mention_id FROM mention_vector LIMIT 0")
            await connection.exec_driver_sql("SELECT channel_id FROM pending_push LIMIT 0")
            await connection.exec_driver_sql("SELECT id FROM project_job LIMIT 0")
            await connection.exec_driver_sql("SELECT mention_id FROM mention_feedback LIMIT 0")
            await connection.exec_driver_sql("SELECT heat_delta, discussion_risk FROM mention LIMIT 0")
            await connection.exec_driver_sql("SELECT unit_cost FROM project_usage LIMIT 0")
    workers = []
    if settings.SCHEDULER_ENABLED:
        workers.extend(asyncio.create_task(worker.loop(urgent)) for urgent in (True, False))
        workers.append(asyncio.create_task(schedule(conversation.run_briefs, delay=15)))
        workers.extend([asyncio.create_task(schedule()), asyncio.create_task(schedule(run_due_pushes, delay=5))])
    try:
        yield
    finally:
        for task in workers:
            task.cancel()
        for task in workers:
            with suppress(asyncio.CancelledError):
                await task
        await async_db.engine.dispose()


app = FastAPI(title=settings.PROJECT_NAME, openapi_url=f"{settings.API_V1_STR}/openapi.json",
              lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=settings.all_cors_origins, allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)
app.include_router(api_router, prefix=settings.API_V1_STR)
app.include_router(bridge.router, prefix=settings.API_V1_STR)
app.include_router(connectors.router, prefix=settings.API_V1_STR)
app.include_router(conversation.router, prefix=settings.API_V1_STR)
for module in (admin, identity, cases, ingest, outbox, reports):
    app.include_router(module.router, prefix="/api/v2")


@app.middleware("http")
async def trace(request, call_next):
    response = await call_next(request)
    response.headers["X-Request-ID"] = uuid4().hex
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/health")
async def health():
    return {"status": "ok", "registration": settings.registration_open}


app.mount("/", StaticFiles(directory=Path(__file__).with_name("static"), html=True), name="ui")


if __name__ == "__main__":
    config = uvicorn.Config(app, host="127.0.0.1", port=settings.SERVER_PORT)
    server = uvicorn.Server(config)
    if sys.platform == "win32" and async_db.engine.dialect.name == "postgresql":
        # Psycopg needs a selector loop. Recent Uvicorn versions explicitly
        # create a ProactorEventLoop on Windows, overriding the policy.
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(server.serve())
    else:
        server.run()
