"""Allow the worker to validate and read invocation artifacts."""

from alembic import op

revision = "0004_worker_artifact_access"
down_revision = "0003_solution_workspace_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT SELECT ON runtime.artifacts TO worker_service")


def downgrade() -> None:
    op.execute("REVOKE SELECT ON runtime.artifacts FROM worker_service")
