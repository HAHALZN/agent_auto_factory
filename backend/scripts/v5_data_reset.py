"""Guarded, irreversible development-only reset for the V5 cutover."""

from __future__ import annotations

import argparse
import asyncio
import os
from dataclasses import dataclass
from typing import Literal

from agent_sdk.artifacts import ArtifactObjectStore
from agent_sdk.settings import Settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

MAIN_TARGET = "0027_v5_foundation"
ALGORITHM_TARGET = "0009_v5_foundation"

MAIN_OBJECT_KEY_TABLES = (
    "runtime.artifacts",
    "control.workflow_releases",
    "control.agent_versions",
    "control.project_releases",
    "control.workflow_releases_v5",
)

MAIN_DELETE_ORDER = (
    "runtime.process_capture_events_v5",
    "runtime.runtime_events_v5",
    "runtime.human_task_submissions_v5",
    "runtime.human_task_events",
    "runtime.graph_run_events",
    "runtime.workflow_run_events",
    "runtime.stage_checkpoints_v5",
    "runtime.human_tasks_v5",
    "runtime.human_tasks",
    "runtime.invocations_v5",
    "runtime.governance_decisions_v5",
    "runtime.action_executions_v5",
    "runtime.workflow_run_queue_v5",
    "runtime.workflow_run_queue",
    "runtime.graph_checkpoints",
    "runtime.workflow_runs_v5",
    "runtime.workflow_runs",
    "runtime.artifacts",
    "control.workflow_compile_jobs_v5",
    "control.workflow_releases_v5",
    "control.execution_plan_snapshots_v5",
    "control.capability_gaps_v5",
    "control.capability_requirements_v5",
    "control.execution_bindings_v5",
    "control.execution_binding_proposals_v5",
    "control.workflow_build_candidates_v5",
    "control.registry_lifecycle_events_v5",
    "control.registry_imports_v5",
    "control.capability_provider_bindings_v5",
    "control.provider_executors_v5",
    "control.provider_definitions_v5",
    "control.capability_definitions_v5",
    "control.human_provider_templates_v5",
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
    "control.capability_packages",
)

ALGORITHM_DELETE_ORDER = (
    "dataset_adjudications_v5",
    "dataset_reviews_v5",
    "dataset_items_v5",
    "promotion_evaluations_v5",
    "process_metric_observations_v5",
    "stage_flow_patches_v5",
    "workflow_patches_v5",
    "reference_datasets_v5",
    "workflow_revisions_v5",
    "workflow_definitions_v5",
    "graph_patches",
    "workflow_draft_revisions_v4",
    "agent_session_events",
    "workflow_drafts",
    "requirement_context_revisions",
    "planning_feedback",
    "planning_quality",
    "agent_asset_projections",
    "evolution_proposals",
    "capability_embeddings",
    "capability_catalog_projection",
    "agent_sessions",
)

ACTIVE_RUN_STATUSES = (
    "QUEUED",
    "PENDING",
    "RUNNING",
    "WAITING_USER",
    "WAITING_EXTERNAL",
    "WAITING_FOR_HUMAN",
    "CANCELLING",
)

IDENTITY_DELETE_ORDER = (
    "platform.memberships",
    "platform.users",
    "platform.workspaces",
    "platform.organizations",
)


@dataclass(frozen=True)
class ResetReport:
    action: Literal["skip", "reset"]
    object_keys_deleted: int
    before_rows: int
    after_rows: int


def validate_environment(app_env: str | None, maintenance_window: str | None) -> None:
    if (app_env or "").casefold() == "production":
        raise RuntimeError("v5-data-reset is disabled in production")
    if maintenance_window != "1":
        raise RuntimeError(
            "v5-data-reset requires a non-production maintenance window: "
            "MAINTENANCE_WINDOW=1"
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
    if main_versions == (MAIN_TARGET,) and algorithm_versions == (ALGORITHM_TARGET,):
        return "reset"
    raise RuntimeError(
        "V5 data reset refuses unsupported database revisions: "
        f"main={_format_versions(main_versions)}, "
        f"algorithm={_format_versions(algorithm_versions)}"
    )


async def _table_exists(connection: object, table: str) -> bool:
    result = await connection.scalar(  # type: ignore[attr-defined]
        text("SELECT to_regclass(:table) IS NOT NULL"), {"table": table}
    )
    return bool(result)


async def _active_run_count(engine: AsyncEngine) -> int:
    total = 0
    placeholders = ", ".join(f"'{status}'" for status in ACTIVE_RUN_STATUSES)
    async with engine.connect() as connection:
        for table in ("runtime.workflow_runs_v5", "runtime.workflow_runs"):
            if await _table_exists(connection, table):
                count = await connection.scalar(
                    text(f"SELECT count(*) FROM {table} WHERE status IN ({placeholders})")  # noqa: S608
                )
                total += int(count or 0)
    return total


async def _object_keys(engine: AsyncEngine) -> list[str]:
    keys: set[str] = set()
    async with engine.connect() as connection:
        for table in MAIN_OBJECT_KEY_TABLES:
            if not await _table_exists(connection, table):
                continue
            rows = await connection.scalars(
                text(f"SELECT object_key FROM {table} WHERE object_key IS NOT NULL")  # noqa: S608
            )
            keys.update(str(key) for key in rows if key)
    return sorted(keys)


async def _delete_rows(engine: AsyncEngine, tables: tuple[str, ...]) -> None:
    async with engine.begin() as connection:
        for table in tables:
            if await _table_exists(connection, table):
                await connection.execute(text(f"DELETE FROM {table}"))  # noqa: S608


async def _row_count(engine: AsyncEngine, tables: tuple[str, ...]) -> int:
    total = 0
    async with engine.connect() as connection:
        for table in tables:
            if await _table_exists(connection, table):
                total += int(
                    await connection.scalar(text(f"SELECT count(*) FROM {table}")) or 0  # noqa: S608
                )
    return total


async def reset(*, include_identities: bool = False) -> ResetReport:
    validate_environment(os.environ.get("APP_ENV"), os.environ.get("MAINTENANCE_WINDOW"))
    settings = Settings()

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
            return ResetReport(
                action="skip", object_keys_deleted=0, before_rows=0, after_rows=0
            )
        if await _active_run_count(main):
            raise RuntimeError("V5 data reset refuses active workflow runs")
        main_tables = MAIN_DELETE_ORDER + (
            IDENTITY_DELETE_ORDER if include_identities else ()
        )
        before_main, before_algorithm = await asyncio.gather(
            _row_count(main, main_tables),
            _row_count(algorithm, ALGORITHM_DELETE_ORDER),
        )
        keys = await _object_keys(main)
        store = ArtifactObjectStore(settings)
        for key in keys:
            store.delete(key)
        await _delete_rows(main, main_tables)
        await _delete_rows(algorithm, ALGORITHM_DELETE_ORDER)
        after_main, after_algorithm = await asyncio.gather(
            _row_count(main, main_tables),
            _row_count(algorithm, ALGORITHM_DELETE_ORDER),
        )
        return ResetReport(
            action="reset",
            object_keys_deleted=len(keys),
            before_rows=before_main + before_algorithm,
            after_rows=after_main + after_algorithm,
        )
    finally:
        await main.dispose()
        await algorithm.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--execute",
        action="store_true",
        help="acknowledge the irreversible non-production data reset",
    )
    parser.add_argument("--include-identities", action="store_true")
    arguments = parser.parse_args()
    if not arguments.execute:
        raise SystemExit("refusing reset without --execute")
    report = asyncio.run(reset(include_identities=arguments.include_identities))
    print(
        f"action={report.action} object_keys_deleted={report.object_keys_deleted} "
        f"before_rows={report.before_rows} after_rows={report.after_rows}"
    )


if __name__ == "__main__":
    main()
