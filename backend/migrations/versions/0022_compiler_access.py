"""Allow the compiler worker to access lifecycle tables in control.

Revision ID: 0022_compiler_access
Revises: 0021_project_solutions
"""

from alembic import op

revision = "0022_compiler_access"
down_revision = "0021_project_solutions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Table grants from 0020 are ineffective without schema usage. Keep the
    # worker isolated from DDL and grant only namespace traversal here.
    op.execute("GRANT USAGE ON SCHEMA control TO worker_service")


def downgrade() -> None:
    op.execute("REVOKE USAGE ON SCHEMA control FROM worker_service")
