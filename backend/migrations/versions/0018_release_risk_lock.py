"""Lock risk decisions into immutable workflow releases.

Revision ID: 0018_release_risk_lock
Revises: 0017_durable_workflow_queue
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0018_release_risk_lock"
down_revision = "0017_durable_workflow_queue"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workflow_releases",
        sa.Column(
            "risk_decisions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        schema="builder",
    )
    op.alter_column(
        "workflow_releases",
        "risk_decisions",
        server_default=None,
        schema="builder",
    )


def downgrade() -> None:
    op.drop_column("workflow_releases", "risk_decisions", schema="builder")
