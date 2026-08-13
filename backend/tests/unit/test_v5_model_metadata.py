from agent_sdk.db import v5_models as control_v5_models  # noqa: F401
from agent_sdk.db.base import Base
from algorithm_api import v5_models as algorithm_v5_models  # noqa: F401
from algorithm_api.models import AlgorithmBase
from sqlalchemy import CheckConstraint

CONTROL_TABLES = {
    "workflow_build_candidates_v5",
    "execution_binding_proposals_v5",
    "execution_bindings_v5",
    "human_provider_templates_v5",
    "capability_definitions_v5",
    "provider_definitions_v5",
    "capability_provider_bindings_v5",
    "provider_executors_v5",
    "capability_requirements_v5",
    "capability_gaps_v5",
    "execution_plan_snapshots_v5",
    "workflow_releases_v5",
    "workflow_compile_jobs_v5",
    "registry_lifecycle_events_v5",
    "registry_imports_v5",
}
RUNTIME_TABLES = {
    "workflow_runs_v5",
    "workflow_run_queue_v5",
    "action_executions_v5",
    "invocations_v5",
    "human_tasks_v5",
    "stage_checkpoints_v5",
    "governance_decisions_v5",
    "human_task_submissions_v5",
    "runtime_events_v5",
    "process_capture_events_v5",
}
ALGORITHM_TABLES = {
    "workflow_definitions_v5",
    "workflow_revisions_v5",
    "workflow_patches_v5",
    "stage_flow_patches_v5",
    "process_metric_observations_v5",
    "reference_datasets_v5",
    "dataset_items_v5",
    "dataset_reviews_v5",
    "dataset_adjudications_v5",
    "promotion_evaluations_v5",
}


def test_control_and_runtime_v5_metadata_is_complete() -> None:
    tables = Base.metadata.tables
    assert {
        name.removeprefix("control.") for name in tables if name.startswith("control.")
    } >= CONTROL_TABLES
    assert {
        name.removeprefix("runtime.") for name in tables if name.startswith("runtime.")
    } >= RUNTIME_TABLES


def test_every_control_runtime_v5_table_starts_an_index_with_workspace() -> None:
    for table in Base.metadata.tables.values():
        if not table.name.endswith("_v5"):
            continue
        assert "workspace_id" in table.c
        assert any(
            tuple(column.name for column in index.columns)[:1] == ("workspace_id",)
            for index in table.indexes
        ), table.fullname


def test_downstream_runtime_and_worker_columns_are_frozen() -> None:
    assert {"version"} <= set(Base.metadata.tables["runtime.action_executions_v5"].c.keys())
    assert {
        "request_sha256",
        "request",
        "result",
        "result_sha256",
        "attempts",
        "available_at",
        "lease_expires_at",
        "claimed_by",
    } <= set(Base.metadata.tables["runtime.invocations_v5"].c.keys())
    assert {
        "workflow_revision_hash",
        "build_candidate_hash",
        "idempotency_key",
        "lease_expires_at",
        "claimed_by",
        "result_release_id",
    } <= set(Base.metadata.tables["control.workflow_compile_jobs_v5"].c.keys())


def test_algorithm_v5_metadata_is_complete_and_tenant_scoped() -> None:
    assert set(AlgorithmBase.metadata.tables) >= ALGORITHM_TABLES
    for name in ALGORITHM_TABLES:
        table = AlgorithmBase.metadata.tables[name]
        assert "workspace_id" in table.c
        assert any(
            tuple(column.name for column in index.columns)[:1] == ("workspace_id",)
            for index in table.indexes
        ), name


def test_human_task_target_check_is_frozen() -> None:
    table = Base.metadata.tables["runtime.human_tasks_v5"]
    checks = {
        constraint.name: str(constraint.sqltext)
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    name = next(key for key in checks if key and key.endswith("human_task_v5_exactly_one_target"))
    assert "ACTION_WORK" in checks[name]
    assert "GATE_DECISION" in checks[name]
