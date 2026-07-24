"""Grant the task projector access to business domain schemas.

Revision ID: 0009_task_schema_access
Revises: 0008_manifest_graph_layout
"""

from alembic import op

revision = "0009_task_schema_access"
down_revision = "0008_manifest_graph_layout"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT USAGE ON SCHEMA builder, runtime TO task_service")


def downgrade() -> None:
    op.execute("REVOKE USAGE ON SCHEMA builder, runtime FROM task_service")
