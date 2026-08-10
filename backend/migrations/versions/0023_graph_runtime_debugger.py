"""Add graph runtime debugger projections.

Revision ID: 0023_graph_runtime_debugger
Revises: 0022_compiler_access
"""

import sqlalchemy as sa
from alembic import op

revision = "0023_graph_runtime_debugger"
down_revision = "0022_compiler_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workflow_runs",
        sa.Column("thread_id", sa.String(length=200), nullable=True),
        schema="runtime",
    )
    op.execute("UPDATE runtime.workflow_runs SET thread_id = id::text WHERE thread_id IS NULL")
    op.alter_column("workflow_runs", "thread_id", nullable=False, schema="runtime")
    op.create_unique_constraint(
        "uq_runtime_workflow_runs_thread_id",
        "workflow_runs",
        ["thread_id"],
        schema="runtime",
    )
    op.add_column(
        "workflow_runs",
        sa.Column("latest_checkpoint_id", sa.String(length=200), nullable=True),
        schema="runtime",
    )
    op.create_index(
        "ix_runtime_workflow_runs_latest_checkpoint_id",
        "workflow_runs",
        ["latest_checkpoint_id"],
        schema="runtime",
    )
    op.add_column(
        "workflow_runs",
        sa.Column("compiler_version", sa.String(length=100), nullable=False, server_default="v3"),
        schema="runtime",
    )
    op.alter_column("workflow_runs", "compiler_version", server_default=None, schema="runtime")

    additions = [
        sa.Column("source_event_id", sa.String(length=200), nullable=True),
        sa.Column("checkpoint_id", sa.String(length=200), nullable=True),
        sa.Column("namespace", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("step", sa.Integer(), nullable=True),
        sa.Column("edge_id", sa.String(length=200), nullable=True),
        sa.Column("task_id", sa.String(length=200), nullable=True),
        sa.Column("attempt", sa.Integer(), nullable=True),
    ]
    for column in additions:
        op.add_column("workflow_run_events", column, schema="runtime")
    op.execute(
        "UPDATE runtime.workflow_run_events "
        "SET source_event_id = id::text WHERE source_event_id IS NULL"
    )
    op.alter_column("workflow_run_events", "source_event_id", nullable=False, schema="runtime")
    op.alter_column("workflow_run_events", "namespace", server_default=None, schema="runtime")
    op.create_unique_constraint(
        "uq_runtime_workflow_run_events_source",
        "workflow_run_events",
        ["run_id", "source_event_id"],
        schema="runtime",
    )
    op.create_index(
        "ix_runtime_workflow_run_events_checkpoint_id",
        "workflow_run_events",
        ["checkpoint_id"],
        schema="runtime",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_runtime_workflow_run_events_checkpoint_id",
        table_name="workflow_run_events",
        schema="runtime",
    )
    op.drop_constraint(
        "uq_runtime_workflow_run_events_source",
        "workflow_run_events",
        schema="runtime",
    )
    for name in [
        "attempt",
        "task_id",
        "edge_id",
        "step",
        "namespace",
        "checkpoint_id",
        "source_event_id",
    ]:
        op.drop_column("workflow_run_events", name, schema="runtime")
    op.drop_column("workflow_runs", "compiler_version", schema="runtime")
    op.drop_index(
        "ix_runtime_workflow_runs_latest_checkpoint_id",
        table_name="workflow_runs",
        schema="runtime",
    )
    op.drop_column("workflow_runs", "latest_checkpoint_id", schema="runtime")
    op.drop_constraint(
        "uq_runtime_workflow_runs_thread_id",
        "workflow_runs",
        schema="runtime",
    )
    op.drop_column("workflow_runs", "thread_id", schema="runtime")
