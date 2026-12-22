import asyncio
import sys
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from listening_ripples.config import settings
from listening_ripples.initialization import api_router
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
            await connection.exec_driver_sql("SELECT id FROM monitor LIMIT 0")
            await connection.exec_driver_sql("SELECT owner_id FROM account_settings LIMIT 0")
            await connection.exec_driver_sql("SELECT id FROM push_channel LIMIT 0")
            await connection.exec_driver_sql("SELECT channel_id FROM pending_push LIMIT 0")
    workers = []
    if settings.SCHEDULER_ENABLED:
        workers = [asyncio.create_task(schedule()), asyncio.create_task(schedule(run_due_pushes))]
    try:
        yield
    finally:
        for worker in workers:
            worker.cancel()
        for worker in workers:
            with suppress(asyncio.CancelledError):
                await worker
        await async_db.engine.dispose()


app = FastAPI(title=settings.PROJECT_NAME, openapi_url=f"{settings.API_V1_STR}/openapi.json",
              lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=settings.all_cors_origins, allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)
app.include_router(api_router, prefix=settings.API_V1_STR)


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
