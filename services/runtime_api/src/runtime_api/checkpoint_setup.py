from __future__ import annotations

import asyncio

from agent_sdk.db.session import Database
from agent_sdk.settings import get_settings
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy import text


async def setup() -> None:
    settings = get_settings()
    async with AsyncPostgresSaver.from_conn_string(
        settings.migrator_checkpoint_url
    ) as checkpointer:
        await checkpointer.setup()
    database = Database(settings.database_url)
    try:
        async with database.session() as session:
            await session.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE, DELETE "
                    "ON ALL TABLES IN SCHEMA runtime TO runtime_service"
                )
            )
    finally:
        await database.dispose()


if __name__ == "__main__":
    asyncio.run(setup())
