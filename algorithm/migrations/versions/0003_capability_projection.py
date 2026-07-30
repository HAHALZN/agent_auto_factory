"""Create the read-only planning capability projection.

Revision ID: 0003_capability_projection
Revises: 0002_agent_creation_v2
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_capability_projection"
down_revision = "0002_agent_creation_v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "capability_catalog_projection",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("scope_key", sa.String(100), nullable=False),
        sa.Column("capability_id", sa.String(200), nullable=False),
        sa.Column("version", sa.String(50), nullable=False),
        sa.Column("artifact_kind", sa.String(30), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("search_document", sa.Text(), nullable=False),
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('simple', search_document)", persisted=True),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope_key", "artifact_kind", "capability_id", "version"),
    )
    for column in ("scope_key", "capability_id", "artifact_kind", "status"):
        op.create_index(
            f"ix_capability_catalog_projection_{column}",
            "capability_catalog_projection",
            [column],
        )
    op.create_index(
        "ix_capability_catalog_projection_search_vector",
        "capability_catalog_projection",
        ["search_vector"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_table("capability_catalog_projection")
