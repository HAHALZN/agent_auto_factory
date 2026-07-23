"""Add durable runtime deadlines, approval uniqueness, and recovery scan.

Revision ID: 0006_runtime_approvals_recovery
Revises: 0005_builder_release_artifacts
"""

from alembic import op
import sqlalchemy as sa

revision = "0006_runtime_approvals_recovery"
down_revision = "0005_builder_release_artifacts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    run_columns = {
        column["name"] for column in inspector.get_columns("runs", schema="runtime")
    }
    if "deadline_at" not in run_columns:
        op.add_column(
            "runs",
            sa.Column(
                "deadline_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("now() + interval '10 minutes'"),
            ),
            schema="runtime",
        )
    approval_constraints = {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("approvals", schema="runtime")
    }
    if "uq_runtime_approval_run_step" not in approval_constraints:
        op.create_unique_constraint(
            "uq_runtime_approval_run_step",
            "approvals",
            ["run_id", "step_id"],
            schema="runtime",
        )
    op.execute(
        """
        CREATE FUNCTION runtime.recoverable_runs(include_running boolean DEFAULT false)
        RETURNS TABLE(workspace_id uuid, run_id uuid)
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog
        SET row_security = off
        AS $$
          SELECT r.workspace_id, r.id
          FROM runtime.runs AS r
          WHERE r.status = 'QUEUED'
             OR (include_running AND r.status IN ('RUNNING', 'CANCELLING'))
          ORDER BY r.created_at
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION runtime.recoverable_runs(boolean) FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION runtime.recoverable_runs(boolean) TO runtime_service"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION runtime.recoverable_runs(boolean)")
    op.drop_constraint(
        "uq_runtime_approval_run_step",
        "approvals",
        schema="runtime",
        type_="unique",
    )
    op.drop_column("runs", "deadline_at", schema="runtime")
