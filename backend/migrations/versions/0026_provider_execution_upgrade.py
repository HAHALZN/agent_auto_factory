"""Mark pre-provider releases incompatible during the breaking upgrade.

Revision ID: 0026_provider_execution_upgrade
Revises: 0025_hybrid_stage_v4
"""

import sqlalchemy as sa
from alembic import op

revision = "0026_provider_execution_upgrade"
down_revision = "0025_hybrid_stage_v4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workflow_releases",
        sa.Column("status", sa.String(30), nullable=False, server_default="PUBLISHED"),
        schema="control",
    )
    op.create_index(
        "ix_control_workflow_releases_status", "workflow_releases", ["status"], schema="control"
    )


def downgrade() -> None:
    op.drop_index(
        "ix_control_workflow_releases_status",
        table_name="workflow_releases",
        schema="control",
    )
    op.drop_column("workflow_releases", "status", schema="control")
