"""Persist rebuildable asset reports and evolution proposals.

Revision ID: 0007_asset_governance_projections
Revises: 0006_capability_embeddings
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007_asset_governance_projections"
down_revision = "0006_capability_embeddings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Alembic defaults version_num to VARCHAR(32), while this revision ID is
    # longer. Widen the bookkeeping column before Alembic records this version.
    op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(64)")
    jsonb = postgresql.JSONB(astext_type=sa.Text())
    op.create_table(
        "agent_asset_projections",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("workspace_id", sa.String(100), nullable=False),
        sa.Column("agent_version_id", sa.String(100), nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("report", jsonb, nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_agent_asset_projections_workspace_id",
        "agent_asset_projections",
        ["workspace_id"],
    )
    op.create_index(
        "ix_agent_asset_projections_agent_version_id",
        "agent_asset_projections",
        ["agent_version_id"],
    )
    op.create_table(
        "evolution_proposals",
        sa.Column("id", sa.String(300), primary_key=True),
        sa.Column("workspace_id", sa.String(100), nullable=False),
        sa.Column("target_agent_id", sa.String(200), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("proposal", jsonb, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    for column in ("workspace_id", "target_agent_id", "status"):
        op.create_index(f"ix_evolution_proposals_{column}", "evolution_proposals", [column])


def downgrade() -> None:
    op.drop_table("evolution_proposals")
    op.drop_table("agent_asset_projections")
