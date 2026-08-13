from __future__ import annotations

import asyncio
from logging.config import fileConfig
from typing import Any

from agent_sdk.db import models, v5_models  # noqa: F401
from agent_sdk.db.base import Base
from agent_sdk.settings import get_settings
from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

config.set_main_option("sqlalchemy.url", get_settings().database_url)
target_metadata = Base.metadata

LANGGRAPH_MANAGED_TABLES = {
    ("runtime", "checkpoint_blobs"),
    ("runtime", "checkpoint_migrations"),
    ("runtime", "checkpoint_writes"),
    ("runtime", "checkpoints"),
}


def include_object(
    object_: Any,
    name: str | None,
    type_: str,
    reflected: bool,
    compare_to: Any,
) -> bool:
    """Keep LangGraph-owned checkpoint storage outside Alembic ownership."""
    del name, compare_to
    if type_ == "table" and reflected:
        return (getattr(object_, "schema", None), object_.name) not in LANGGRAPH_MANAGED_TABLES
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
        include_object=include_object,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_schemas=True,
        include_object=include_object,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
