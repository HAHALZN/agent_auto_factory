"""Add Business Stage human task execution state.

Revision ID: 0024_business_stage_human_tasks
Revises: 0023_graph_runtime_debugger
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0024_business_stage_human_tasks"
down_revision = "0023_graph_runtime_debugger"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workflow_runs",
        sa.Column("waiting_task_id", postgresql.UUID(as_uuid=True), nullable=True),
        schema="runtime",
    )
    op.create_index(
        "ix_runtime_workflow_runs_waiting_task_id",
        "workflow_runs",
        ["waiting_task_id"],
        schema="runtime",
    )
    op.create_table(
        "human_tasks",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("stage_id", sa.String(200), nullable=False),
        sa.Column("node_id", sa.String(200), nullable=False),
        sa.Column("delegation_sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("request", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("claimed_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_output", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "validation_errors",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runtime.workflow_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "run_id",
            "stage_id",
            "delegation_sequence",
            name="uq_runtime_human_tasks_run_stage_delegation",
        ),
        schema="runtime",
    )
    for column in ("workspace_id", "run_id", "stage_id", "status", "claimed_by", "deadline_at"):
        op.create_index(
            f"ix_runtime_human_tasks_{column}",
            "human_tasks",
            [column],
            schema="runtime",
        )
    op.create_foreign_key(
        "fk_runtime_workflow_runs_waiting_task",
        "workflow_runs",
        "human_tasks",
        ["waiting_task_id"],
        ["id"],
        source_schema="runtime",
        referent_schema="runtime",
        ondelete="SET NULL",
    )
    op.create_table(
        "human_task_events",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("source_event_id", sa.String(200), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["task_id"], ["runtime.human_tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_id", "sequence", name="uq_runtime_human_task_events_task_sequence"
        ),
        sa.UniqueConstraint(
            "task_id", "source_event_id", name="uq_runtime_human_task_events_source"
        ),
        schema="runtime",
    )
    for column in ("workspace_id", "task_id", "event_type"):
        op.create_index(
            f"ix_runtime_human_task_events_{column}",
            "human_task_events",
            [column],
            schema="runtime",
        )
    for table in ("human_tasks", "human_task_events"):
        op.execute(f"ALTER TABLE runtime.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE runtime.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY runtime_{table}_workspace_isolation ON runtime.{table} "
            "USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid) "
            "WITH CHECK (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid)"
        )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON runtime.human_tasks TO runtime_service"
    )
    op.execute(
        "GRANT SELECT, INSERT ON runtime.human_task_events TO runtime_service"
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_runtime_workflow_runs_waiting_task",
        "workflow_runs",
        schema="runtime",
        type_="foreignkey",
    )
    op.drop_table("human_task_events", schema="runtime")
    op.drop_table("human_tasks", schema="runtime")
    op.drop_index(
        "ix_runtime_workflow_runs_waiting_task_id",
        table_name="workflow_runs",
        schema="runtime",
    )
    op.drop_column("workflow_runs", "waiting_task_id", schema="runtime")
