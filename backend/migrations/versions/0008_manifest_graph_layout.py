"""Store builder-only graph layout with each manifest revision.

Revision ID: 0008_manifest_graph_layout
Revises: 0007_business_task_control_plane
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008_manifest_graph_layout"
down_revision = "0007_business_task_control_plane"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {
        column["name"] for column in inspector.get_columns("manifest_revisions", schema="builder")
    }
    if "layout" not in columns:
        op.add_column(
            "manifest_revisions",
            sa.Column(
                "layout",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("""'{"nodes":[]}'::jsonb"""),
            ),
            schema="builder",
        )
    op.execute("GRANT SELECT, INSERT, UPDATE ON builder.edit_proposals TO task_service")


def downgrade() -> None:
    op.drop_column("manifest_revisions", "layout", schema="builder")
