"""Create V2 agent creation state tables.

Revision ID: 0002_agent_creation_v2
Revises: 0001_algorithm_execution_plane
"""

from alembic import op

from algorithm_api.models import (
    AgentSessionEventRecord,
    AgentSessionRecord,
    RequirementContextRecord,
    WorkflowDraftRecord,
)

revision = "0002_agent_creation_v2"
down_revision = "0001_algorithm_execution_plane"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    AgentSessionRecord.__table__.create(bind=bind, checkfirst=True)
    RequirementContextRecord.__table__.create(bind=bind, checkfirst=True)
    WorkflowDraftRecord.__table__.create(bind=bind, checkfirst=True)
    AgentSessionEventRecord.__table__.create(bind=bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    AgentSessionEventRecord.__table__.drop(bind=bind, checkfirst=True)
    WorkflowDraftRecord.__table__.drop(bind=bind, checkfirst=True)
    RequirementContextRecord.__table__.drop(bind=bind, checkfirst=True)
    AgentSessionRecord.__table__.drop(bind=bind, checkfirst=True)
