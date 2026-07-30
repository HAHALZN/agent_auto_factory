"""Add V2 versioned Capability Packages.

Revision ID: 0015_capability_packages_v2
Revises: 0014_workflow_graph_v2
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0015_capability_packages_v2"
down_revision = "0014_workflow_graph_v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "capability_packages",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("package_id", sa.String(200), nullable=False),
        sa.Column("version", sa.String(50), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("package", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("registered_by", postgresql.UUID(as_uuid=True), nullable=False),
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
            "package_id",
            "version",
            name="uq_capability_packages_workspace_package_version",
        ),
        schema="builder",
    )
    for column in ("workspace_id", "package_id", "status"):
        op.create_index(
            f"ix_builder_capability_packages_{column}",
            "capability_packages",
            [column],
            schema="builder",
        )
    op.execute("ALTER TABLE builder.capability_packages ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE builder.capability_packages FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY builder_capability_packages_workspace_isolation "
        "ON builder.capability_packages "
        "USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid) "
        "WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid)"
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON builder.capability_packages TO builder_service"
    )


def downgrade() -> None:
    op.drop_table("capability_packages", schema="builder")
