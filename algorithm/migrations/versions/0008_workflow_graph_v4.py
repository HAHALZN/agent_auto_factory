"""Create immutable V4 draft revisions and graph patches.

Revision ID: 0008_workflow_graph_v4
Revises: 0007_asset_governance_projections
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008_workflow_graph_v4"
down_revision = "0007_asset_governance_projections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    jsonb = postgresql.JSONB(astext_type=sa.Text())
    op.create_table(
        "workflow_draft_revisions_v4",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("graph", jsonb, nullable=True),
        sa.Column("graph_sha256", sa.String(64), nullable=True),
        sa.Column("created_from_patch_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", sa.String(500), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("session_id", "revision"),
    )
    op.create_index(
        "ix_workflow_draft_revisions_v4_session_id",
        "workflow_draft_revisions_v4",
        ["session_id"],
    )
    op.create_table(
        "graph_patches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agent_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("base_revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("patch_sha256", sa.String(64), nullable=False),
        sa.Column("operations", jsonb, nullable=False),
        sa.Column(
            "validation_errors",
            jsonb,
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("supersedes_patch_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by_message_id", sa.String(200), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("session_id", "patch_sha256"),
    )
    for column in ("session_id", "status", "supersedes_patch_id"):
        op.create_index(f"ix_graph_patches_{column}", "graph_patches", [column])
    op.create_index(
        "uq_graph_patches_one_pending_per_session",
        "graph_patches",
        ["session_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('PROPOSED', 'VALIDATING', 'VALIDATED')"),
    )


def downgrade() -> None:
    op.drop_table("graph_patches")
    op.drop_table("workflow_draft_revisions_v4")
