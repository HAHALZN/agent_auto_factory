"""Add optional pgvector capability embeddings.

Revision ID: 0006_capability_embeddings
Revises: 0005_contextual_planning_quality
"""

from alembic import op

revision = "0006_capability_embeddings"
down_revision = "0005_contextual_planning_quality"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("ALTER TABLE capability_catalog_projection ADD COLUMN embedding vector(1536)")
    op.execute(
        "CREATE INDEX ix_capability_catalog_projection_embedding "
        "ON capability_catalog_projection USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_capability_catalog_projection_embedding")
    op.execute("ALTER TABLE capability_catalog_projection DROP COLUMN embedding")
