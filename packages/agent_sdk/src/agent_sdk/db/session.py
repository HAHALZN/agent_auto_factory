from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


class Database:
    def __init__(self, url: str, *, echo: bool = False) -> None:
        self.engine: AsyncEngine = create_async_engine(url, pool_pre_ping=True, echo=echo)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self, *, workspace_id: UUID | None = None) -> AsyncIterator[AsyncSession]:
        async with self.sessions() as session:
            async with session.begin():
                if workspace_id is not None:
                    await session.execute(
                        text("SELECT set_config('app.workspace_id', :workspace_id, true)"),
                        {"workspace_id": str(workspace_id)},
                    )
                yield session

    async def dispose(self) -> None:
        await self.engine.dispose()
