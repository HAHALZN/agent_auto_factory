"""Create the tenant-scoped V5 Algorithm foundation.

Revision ID: 0009_v5_foundation
Revises: 0008_workflow_graph_v4
"""

from algorithm_api import v5_models  # noqa: F401
from algorithm_api.models import AlgorithmBase
from alembic import op

revision = "0009_v5_foundation"
down_revision = "0008_workflow_graph_v4"
branch_labels = None
depends_on = None

V5_TABLES = (
    "workflow_definitions_v5",
    "workflow_revisions_v5",
    "workflow_patches_v5",
    "stage_flow_patches_v5",
    "process_metric_observations_v5",
    "reference_datasets_v5",
    "dataset_items_v5",
    "dataset_reviews_v5",
    "dataset_adjudications_v5",
    "promotion_evaluations_v5",
)


def upgrade() -> None:
    connection = op.get_bind()
    for table_name in V5_TABLES:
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
    tables = ", ".join(f'"{name}"' for name in V5_TABLES)
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tables} TO algorithm_service")


def downgrade() -> None:
    connection = op.get_bind()
    for table_name in reversed(V5_TABLES):
        policy = f'"{table_name}_workspace_isolation"'
        qualified = f'"{table_name}"'
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {qualified}")
        AlgorithmBase.metadata.tables[table_name].drop(connection, checkfirst=False)
