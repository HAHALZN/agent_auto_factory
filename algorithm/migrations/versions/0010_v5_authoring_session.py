"""Create tenant-scoped V5 Authoring Session persistence.

Revision ID: 0010_v5_authoring_session
Revises: 0009_v5_foundation
"""

from alembic import op
from algorithm_api import v5_models  # noqa: F401
from algorithm_api.models import AlgorithmBase

revision = "0010_v5_authoring_session"
down_revision = "0009_v5_foundation"
branch_labels = None
depends_on = None

V5_AUTHORING_TABLES = (
    "authoring_sessions_v5",
    "authoring_turns_v5",
    "authoring_messages_v5",
    "authoring_candidate_links_v5",
    "authoring_session_events_v5",
)


def upgrade() -> None:
    connection = op.get_bind()
    for table_name in V5_AUTHORING_TABLES:
        AlgorithmBase.metadata.tables[table_name].create(connection, checkfirst=False)
        qualified = f'"{table_name}"'
        policy = f'"{table_name}_workspace_isolation"'
        op.execute(f"ALTER TABLE {qualified} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {qualified} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {policy} ON {qualified} "
            "USING (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid) "
            "WITH CHECK (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid)"
        )
    tables = ", ".join(f'"{name}"' for name in V5_AUTHORING_TABLES)
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tables} TO algorithm_service")


def downgrade() -> None:
    connection = op.get_bind()
    for table_name in reversed(V5_AUTHORING_TABLES):
        policy = f'"{table_name}_workspace_isolation"'
        qualified = f'"{table_name}"'
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {qualified}")
        AlgorithmBase.metadata.tables[table_name].drop(connection, checkfirst=False)
