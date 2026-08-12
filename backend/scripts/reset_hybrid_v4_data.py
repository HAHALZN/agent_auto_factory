"""One-time, irreversible V4 design/runtime reset for a maintenance deployment."""

from __future__ import annotations

import asyncio
import os
from typing import Literal

from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.settings import Settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

_MAIN_TARGET = "0026_provider_execution_upgrade"
_ALGORITHM_TARGET = "0008_workflow_graph_v4"
_MAIN_RESET_SOURCE = "0024_business_stage_human_tasks"
_ALGORITHM_RESET_SOURCE = "0007_asset_governance_projections"

_MAIN_OBJECT_KEY_TABLES = (
    "runtime.artifacts",
    "control.workflow_releases",
    "control.agent_versions",
    "control.project_releases",
)

_MAIN_DELETE_ORDER = (
    "runtime.human_task_events",
    "runtime.human_tasks",
    "runtime.graph_run_events",
    "runtime.graph_checkpoints",
    "runtime.workflow_run_queue",
    "runtime.workflow_run_events",
    "runtime.workflow_runs",
    "runtime.artifacts",
    "control.project_releases",
    "control.project_solution_revisions",
    "control.project_solutions",
    "control.agent_evaluation_reports",
    "control.agent_version_workflows",
    "control.agent_version_scenarios",
    "control.agent_compile_jobs",
    "control.agent_versions",
    "control.agent_draft_revisions",
    "control.agent_drafts",
    "control.agents",
    "control.workflow_releases",
)

_ALGORITHM_DELETE_ORDER = (
    "graph_patches",
    "workflow_draft_revisions_v4",
    "agent_session_events",
    "workflow_drafts",
    "requirement_context_revisions",
    "planning_feedback",
    "planning_quality",
    "agent_asset_projections",
    "evolution_proposals",
    "agent_sessions",
)


async def _versions(engine: AsyncEngine) -> tuple[str, ...]:
    async with engine.connect() as connection:
        exists = await connection.scalar(text("SELECT to_regclass('alembic_version')"))
        if exists is None:
            return ()
        revisions = await connection.scalars(text("SELECT version_num FROM alembic_version"))
        return tuple(sorted(str(revision) for revision in revisions))


def _format_versions(revisions: tuple[str, ...]) -> str:
    return ",".join(revisions) if revisions else "<new>"


def _reset_action(
    main_versions: tuple[str, ...], algorithm_versions: tuple[str, ...]
) -> Literal["skip", "reset"]:
    if not main_versions and not algorithm_versions:
        return "skip"
    if main_versions == (_MAIN_TARGET,) and algorithm_versions == (_ALGORITHM_TARGET,):
        return "skip"
    if (
        main_versions == (_MAIN_RESET_SOURCE,)
        and algorithm_versions == (_ALGORITHM_RESET_SOURCE,)
    ):
        return "reset"
    raise RuntimeError(
        "V4 reset refuses unsupported database revisions: "
        f"main={_format_versions(main_versions)}, "
        f"algorithm={_format_versions(algorithm_versions)}"
    )


async def _object_keys(engine: AsyncEngine) -> list[str]:
    keys: set[str] = set()
    async with engine.connect() as connection:
        for table in _MAIN_OBJECT_KEY_TABLES:
            exists = await connection.scalar(
                text("SELECT to_regclass(:table) IS NOT NULL"), {"table": table}
            )
            if not exists:
                continue
            rows = await connection.scalars(
                text(f"SELECT object_key FROM {table} WHERE object_key IS NOT NULL")  # noqa: S608
            )
            keys.update(str(key) for key in rows if key)
    return sorted(keys)


async def _delete_rows(engine: AsyncEngine, tables: tuple[str, ...]) -> None:
    async with engine.begin() as connection:
        for table in tables:
            exists = await connection.scalar(
                text("SELECT to_regclass(:table) IS NOT NULL"), {"table": table}
            )
            if exists:
                await connection.execute(text(f"DELETE FROM {table}"))  # noqa: S608


async def reset() -> None:
    settings = Settings()
    # Production must fail before opening a database/object-store connection.
    if settings.app_env == "production":
        raise RuntimeError("V4 reset migration is forbidden when APP_ENV=production")
    algorithm_url = os.environ.get(
        "ALGORITHM_DATABASE_URL",
        "postgresql+asyncpg://algorithm_service:change-me-algorithm"
        "@localhost:5432/agent_factory_algorithm",
    )
    main = create_async_engine(settings.database_url)
    algorithm = create_async_engine(algorithm_url)
    try:
        main_versions, algorithm_versions = await asyncio.gather(
            _versions(main), _versions(algorithm)
        )
        if _reset_action(main_versions, algorithm_versions) == "skip":
            print(
                "V4 reset no-op: "
                f"main={_format_versions(main_versions)}, "
                f"algorithm={_format_versions(algorithm_versions)}"
            )
            return
        # This guard runs before object-store clients, row reads, or deletion.
        if os.environ.get("MAINTENANCE_WINDOW") != "1":
            raise RuntimeError(
                "V4 reset requires MAINTENANCE_WINDOW=1: "
                f"main={_format_versions(main_versions)}, "
                f"algorithm={_format_versions(algorithm_versions)}"
            )

        object_keys = await _object_keys(main)
        store = ArtifactObjectStore(settings)
        # Exact keys come only from database references. Any object failure aborts
        # before either database transaction starts.
        for object_key in object_keys:
            store.delete(object_key)
        await _delete_rows(main, _MAIN_DELETE_ORDER)
        await _delete_rows(algorithm, _ALGORITHM_DELETE_ORDER)
    finally:
        await main.dispose()
        await algorithm.dispose()


def main() -> None:
    asyncio.run(reset())


if __name__ == "__main__":
    main()
