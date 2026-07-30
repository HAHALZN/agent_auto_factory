from __future__ import annotations

import asyncio
import os
import re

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
        login_roles = {
            "control_service": os.environ["CONTROL_DB_PASSWORD"],
            "runtime_service": os.environ["RUNTIME_DB_PASSWORD"],
            "worker_service": os.environ["WORKER_DB_PASSWORD"],
            "algorithm_service": os.environ["ALGORITHM_DB_PASSWORD"],
        }
        for role, password in login_roles.items():
            exists = await connection.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = $1)",
                role,
            )
            if exists:
                continue
            quoted_password = await connection.fetchval("SELECT quote_literal($1)", password)
            await connection.execute(f"CREATE ROLE {role} LOGIN PASSWORD {quoted_password}")
        for role in ("builder_service", "task_service"):
            exists = await connection.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = $1)",
                role,
            )
            if not exists:
                await connection.execute(f"CREATE ROLE {role} NOLOGIN")
        algorithm_database = os.environ.get(
            "ALGORITHM_DB",
            "agent_factory_algorithm",
        )
        if re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", algorithm_database) is None:
            raise ValueError("ALGORITHM_DB must be a PostgreSQL identifier")
        database_exists = await connection.fetchval(
            "SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname = $1)",
            algorithm_database,
        )
        if not database_exists:
            await connection.execute(
                f'CREATE DATABASE "{algorithm_database}" OWNER algorithm_service'
            )
        algorithm_connection = await asyncpg.connect(
            database_url,
            database=algorithm_database,
        )
        try:
            await algorithm_connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        finally:
            await algorithm_connection.close()
    finally:
        await connection.close()


if __name__ == "__main__":
    asyncio.run(prepare())
