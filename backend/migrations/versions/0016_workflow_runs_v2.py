"""Add V2 Workflow production runs and event stream.

Revision ID: 0016_workflow_runs_v2
Revises: 0015_capability_packages_v2
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016_workflow_runs_v2"
down_revision = "0015_capability_packages_v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workflow_releases",
        sa.Column(
            "package_lock",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        schema="builder",
    )
    op.alter_column(
        "workflow_releases",
        "package_lock",
        server_default=None,
        schema="builder",
    )
    op.create_table(
        "workflow_runs",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("release_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("graph_id", sa.String(200), nullable=False),
        sa.Column("graph_version", sa.String(50), nullable=False),
        sa.Column("entrypoint_id", sa.String(200), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("input", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("output", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("trace_id", sa.String(200), nullable=False),
        sa.Column("execution_request", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_by", sa.String(500), nullable=False),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trace_id"),
        schema="runtime",
    )
    for column in ("workspace_id", "release_id", "graph_id", "status"):
        op.create_index(
            f"ix_runtime_workflow_runs_{column}",
            "workflow_runs",
            [column],
            schema="runtime",
        )
    op.create_table(
        "workflow_run_events",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("node_id", sa.String(200), nullable=True),
        sa.Column("capability_id", sa.String(300), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["runtime.workflow_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "run_id",
            "sequence",
            name="uq_runtime_workflow_run_events_run_sequence",
        ),
        schema="runtime",
    )
    for column in ("workspace_id", "run_id", "event_type"):
        op.create_index(
            f"ix_runtime_workflow_run_events_{column}",
            "workflow_run_events",
            [column],
            schema="runtime",
        )
    for table in ("workflow_runs", "workflow_run_events"):
        op.execute(f"ALTER TABLE runtime.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE runtime.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY runtime_{table}_workspace_isolation ON runtime.{table} "
            "USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid) "
            "WITH CHECK (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid)"
        )
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON runtime.{table} TO runtime_service")


def downgrade() -> None:
    op.drop_table("workflow_run_events", schema="runtime")
    op.drop_table("workflow_runs", schema="runtime")
    op.drop_column("workflow_releases", "package_lock", schema="builder")
