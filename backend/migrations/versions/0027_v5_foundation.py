"""Create the V5 Control and Runtime foundation.

Revision ID: 0027_v5_foundation
Revises: 0026_provider_execution_upgrade
"""

from agent_sdk.db.base import Base
from agent_sdk.db import v5_models  # noqa: F401
from alembic import op

revision = "0027_v5_foundation"
down_revision = "0026_provider_execution_upgrade"
branch_labels = None
depends_on = None

V5_TABLES = (
    ("control", "capability_definitions_v5"),
    ("control", "provider_definitions_v5"),
    ("control", "capability_provider_bindings_v5"),
    ("control", "provider_executors_v5"),
    ("control", "human_provider_templates_v5"),
    ("control", "registry_lifecycle_events_v5"),
    ("control", "registry_imports_v5"),
    ("control", "workflow_build_candidates_v5"),
    ("control", "execution_binding_proposals_v5"),
    ("control", "execution_bindings_v5"),
    ("control", "capability_requirements_v5"),
    ("control", "capability_gaps_v5"),
    ("control", "execution_plan_snapshots_v5"),
    ("control", "workflow_releases_v5"),
    ("control", "workflow_compile_jobs_v5"),
    ("runtime", "workflow_runs_v5"),
    ("runtime", "workflow_run_queue_v5"),
    ("runtime", "action_executions_v5"),
    ("runtime", "governance_decisions_v5"),
    ("runtime", "invocations_v5"),
    ("runtime", "human_tasks_v5"),
    ("runtime", "human_task_submissions_v5"),
    ("runtime", "stage_checkpoints_v5"),
    ("runtime", "runtime_events_v5"),
    ("runtime", "process_capture_events_v5"),
)


def upgrade() -> None:
    connection = op.get_bind()
    for schema, table_name in V5_TABLES:
        Base.metadata.tables[f"{schema}.{table_name}"].create(connection, checkfirst=False)
        qualified = f'"{schema}"."{table_name}"'
        policy = f'"{schema}_{table_name}_workspace_isolation"'
        op.execute(f"ALTER TABLE {qualified} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {qualified} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {policy} ON {qualified} "
            "USING (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid) "
            "WITH CHECK (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid)"
        )
    control_tables = ", ".join(
        f'control."{name}"' for schema, name in V5_TABLES if schema == "control"
    )
    runtime_tables = ", ".join(
        f'runtime."{name}"' for schema, name in V5_TABLES if schema == "runtime"
    )
    immutable_runtime_inputs = ", ".join(
        f"control.{name}"
        for name in (
            "capability_definitions_v5",
            "provider_definitions_v5",
            "capability_provider_bindings_v5",
            "provider_executors_v5",
            "human_provider_templates_v5",
            "execution_plan_snapshots_v5",
            "workflow_releases_v5",
        )
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {control_tables} TO control_service")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {runtime_tables} TO runtime_service")
    op.execute(f"GRANT SELECT ON {immutable_runtime_inputs} TO runtime_service, worker_service")
    op.execute("GRANT SELECT, INSERT, UPDATE ON runtime.invocations_v5 TO worker_service")


def downgrade() -> None:
    connection = op.get_bind()
    for schema, table_name in reversed(V5_TABLES):
        policy = f'"{schema}_{table_name}_workspace_isolation"'
        qualified = f'"{schema}"."{table_name}"'
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {qualified}")
        Base.metadata.tables[f"{schema}.{table_name}"].drop(connection, checkfirst=False)
