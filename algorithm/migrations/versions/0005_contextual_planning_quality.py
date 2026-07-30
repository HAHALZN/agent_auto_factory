"""Scope planning quality by workspace, scenario and subject.

Revision ID: 0005_contextual_planning_quality
Revises: 0004_planning_feedback
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_contextual_planning_quality"
down_revision = "0004_planning_feedback"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "planning_quality",
        sa.Column(
            "scenario_id",
            sa.String(200),
            nullable=False,
            server_default="global",
        ),
    )
    op.drop_constraint(
        "planning_quality_workspace_id_subject_id_key",
        "planning_quality",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_planning_quality_context_subject",
        "planning_quality",
        ["workspace_id", "scenario_id", "subject_id"],
    )
    op.create_index(
        "ix_planning_quality_scenario_id",
        "planning_quality",
        ["scenario_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_planning_quality_scenario_id", table_name="planning_quality")
    op.drop_constraint(
        "uq_planning_quality_context_subject",
        "planning_quality",
        type_="unique",
    )
    op.create_unique_constraint(
        "planning_quality_workspace_id_subject_id_key",
        "planning_quality",
        ["workspace_id", "subject_id"],
    )
    op.drop_column("planning_quality", "scenario_id")
