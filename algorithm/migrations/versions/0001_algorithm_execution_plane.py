"""Create the algorithm execution-plane tables.

Revision ID: 0001_algorithm_execution_plane
Revises:
"""

revision = "0001_algorithm_execution_plane"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The active tables are owned by explicit migrations starting at 0002.
    # Importing live model metadata here would make a fresh migration create
    # tables belonging to future revisions.
    pass


def downgrade() -> None:
    pass
