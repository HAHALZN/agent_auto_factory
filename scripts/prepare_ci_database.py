from __future__ import annotations

import asyncio
import os

import asyncpg  # type: ignore[import-untyped]


async def prepare() -> None:
    database_url = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)
    connection: asyncpg.Connection | None = None
    for attempt in range(30):
        try:
            connection = await asyncpg.connect(database_url)
            break
        except (OSError, asyncpg.PostgresConnectionError):
            if attempt == 29:
                raise
            await asyncio.sleep(1)
    if connection is None:
        raise RuntimeError("PostgreSQL did not become ready")
    try:
        roles = {
            "builder_service": os.environ["BUILDER_DB_PASSWORD"],
            "runtime_service": os.environ["RUNTIME_DB_PASSWORD"],
            "worker_service": os.environ["WORKER_DB_PASSWORD"],
        }
        for role, password in roles.items():
            exists = await connection.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = $1)",
                role,
            )
            if exists:
                continue
            quoted_password = await connection.fetchval("SELECT quote_literal($1)", password)
            await connection.execute(f"CREATE ROLE {role} LOGIN PASSWORD {quoted_password}")
    finally:
        await connection.close()


if __name__ == "__main__":
    asyncio.run(prepare())
