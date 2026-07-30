"""Add immutable V2 Workflow Graph releases.

Revision ID: 0014_workflow_graph_v2
Revises: 0013_blueprint_construction
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014_workflow_graph_v2"
down_revision = "0013_blueprint_construction"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_releases",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", sa.String(200), nullable=False),
        sa.Column("draft_id", sa.String(300), nullable=False),
        sa.Column("graph_id", sa.String(200), nullable=False),
        sa.Column("version", sa.String(50), nullable=False),
        sa.Column("graph", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("capability_lock", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("graph_sha256", sa.String(64), nullable=False),
        sa.Column("package_sha256", sa.String(64), nullable=False),
        sa.Column("object_key", sa.String(1000), nullable=False),
        sa.Column("published_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "workspace_id",
            "graph_id",
            "version",
            name="uq_workflow_releases_workspace_graph_version",
        ),
        sa.UniqueConstraint("object_key"),
        schema="builder",
    )
    for column in ("workspace_id", "session_id", "draft_id", "graph_id"):
        op.create_index(
            f"ix_builder_workflow_releases_{column}",
            "workflow_releases",
            [column],
            schema="builder",
        )
    op.execute("ALTER TABLE builder.workflow_releases ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE builder.workflow_releases FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY builder_workflow_releases_workspace_isolation "
        "ON builder.workflow_releases "
        "USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid) "
        "WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid)"
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON builder.workflow_releases TO builder_service"
    )


def downgrade() -> None:
    op.drop_table("workflow_releases", schema="builder")
