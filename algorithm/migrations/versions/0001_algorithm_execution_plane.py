"""Create the algorithm execution-plane tables.

Revision ID: 0001_algorithm_execution_plane
Revises:
"""

from alembic import op

from algorithm_api.models import AlgorithmBase

revision = "0001_algorithm_execution_plane"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    AlgorithmBase.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    AlgorithmBase.metadata.drop_all(bind=op.get_bind())
