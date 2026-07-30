"""Persist planning feedback and deterministic ranking aggregates.

Revision ID: 0004_planning_feedback
Revises: 0003_capability_projection
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_planning_feedback"
down_revision = "0003_capability_projection"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "planning_feedback",
        sa.Column("id", sa.String(200), nullable=False),
        sa.Column("workspace_id", sa.String(100), nullable=False),
        sa.Column("session_id", sa.String(100), nullable=False),
        sa.Column("draft_id", sa.String(300), nullable=False),
        sa.Column("outcome", sa.String(40), nullable=False),
        sa.Column("feedback", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ("workspace_id", "session_id", "draft_id", "outcome"):
        op.create_index(f"ix_planning_feedback_{column}", "planning_feedback", [column])
    op.create_table(
        "planning_quality",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.String(100), nullable=False),
        sa.Column("subject_id", sa.String(200), nullable=False),
        sa.Column("accepted_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("rejected_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("success_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failure_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "human_intervention_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("total_cost", sa.Float(), server_default="0", nullable=False),
        sa.Column("total_latency_seconds", sa.Float(), server_default="0", nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "subject_id"),
    )
    op.create_index("ix_planning_quality_workspace_id", "planning_quality", ["workspace_id"])
    op.create_index("ix_planning_quality_subject_id", "planning_quality", ["subject_id"])


def downgrade() -> None:
    op.drop_table("planning_quality")
    op.drop_table("planning_feedback")
