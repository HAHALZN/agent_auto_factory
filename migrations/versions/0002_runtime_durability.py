"""Add durable runtime event fields and run idempotency."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_runtime_durability"
down_revision = "0001_initial_platform"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    run_constraints = {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("runs", schema="runtime")
    }
    if "uq_runs_workspace_id_idempotency_key" not in run_constraints:
        op.create_unique_constraint(
            "uq_runs_workspace_id_idempotency_key",
            "runs",
            ["workspace_id", "idempotency_key"],
            schema="runtime",
        )
    run_columns = {
        column["name"] for column in inspector.get_columns("runs", schema="runtime")
    }
    if "artifact_refs" not in run_columns:
        op.add_column(
            "runs",
            sa.Column(
                "artifact_refs",
                postgresql.JSONB(astext_type=sa.Text()),
                server_default=sa.text("'[]'::jsonb"),
                nullable=False,
            ),
            schema="runtime",
        )
    event_columns = {
        column["name"] for column in inspector.get_columns("run_events", schema="runtime")
    }
    additions = (
        sa.Column("thread_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("step_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("invocation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("solution_id", sa.String(length=200), nullable=False),
        sa.Column("solution_version", sa.String(length=50), nullable=False),
        sa.Column("capability_id", sa.String(length=200), nullable=True),
        sa.Column("capability_version", sa.String(length=50), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("trace_id", sa.String(length=100), nullable=False),
    )
    for column in additions:
        if column.name not in event_columns:
            op.add_column("run_events", column, schema="runtime")
    op.execute("GRANT USAGE ON SCHEMA builder TO worker_service")
    op.execute("GRANT SELECT ON builder.published_solutions TO worker_service")
    op.execute("ALTER TABLE platform.workspaces ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE platform.workspaces FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY platform_workspaces_workspace_isolation ON platform.workspaces "
        "USING (id = nullif(current_setting('app.workspace_id', true), '')::uuid)"
    )


def downgrade() -> None:
    op.execute("DROP POLICY platform_workspaces_workspace_isolation ON platform.workspaces")
    op.execute("ALTER TABLE platform.workspaces NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE platform.workspaces DISABLE ROW LEVEL SECURITY")
    for column in (
        "trace_id",
        "status",
        "capability_version",
        "capability_id",
        "solution_version",
        "solution_id",
        "invocation_id",
        "step_id",
        "thread_id",
    ):
        op.drop_column("run_events", column, schema="runtime")
    op.drop_column("runs", "artifact_refs", schema="runtime")
    op.drop_constraint(
        "uq_runs_workspace_id_idempotency_key",
        "runs",
        schema="runtime",
        type_="unique",
    )
