from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class AsyncSQLAlchemyExtension:
    def __init__(self, db_url: str):
        self.engine = create_async_engine(db_url, pool_pre_ping=True, hide_parameters=True)
        self.AsyncSessionLocal = async_sessionmaker(self.engine, expire_on_commit=False)

    async def create_db_and_tables(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def get_db(self) -> AsyncIterator[AsyncSession]:
        async with self.AsyncSessionLocal() as session:
            yield session
