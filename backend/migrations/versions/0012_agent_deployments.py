"""Add immutable-release-backed Agent deployments.

Revision ID: 0012_agent_deployments
Revises: 0011_customer_customization
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision = "0012_agent_deployments"
down_revision = "0011_customer_customization"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "deployments" not in inspector.get_table_names(schema="builder"):
        op.create_table(
            "deployments",
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("build_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("solution_id", sa.String(length=200), nullable=False),
            sa.Column("solution_version", sa.String(length=50), nullable=False),
            sa.Column("release_artifact_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("release_artifact_sha256", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=63), nullable=False),
            sa.Column("exposure", sa.String(length=20), nullable=False),
            sa.Column("endpoint", sa.String(length=1000), nullable=False),
            sa.Column("status", sa.String(length=30), nullable=False),
            sa.Column("image_ref", sa.String(length=500), nullable=True),
            sa.Column("image_digest", sa.String(length=200), nullable=True),
            sa.Column("container_name", sa.String(length=200), nullable=True),
            sa.Column("replicas", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("max_concurrency", sa.Integer(), nullable=False, server_default="10"),
            sa.Column("auth_policy", sa.String(length=40), nullable=False),
            sa.Column("health_detail", postgresql.JSONB(), nullable=False, server_default="{}"),
            sa.Column("failure_detail", sa.Text(), nullable=True),
            sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.ForeignKeyConstraint(["build_id"], ["builder.builds.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("workspace_id", "name", name="uq_builder_deployments_workspace_name"),
            schema="builder",
        )
        op.create_index("ix_builder_deployments_workspace_id", "deployments", ["workspace_id"], schema="builder")
        op.create_index("ix_builder_deployments_build_id", "deployments", ["build_id"], schema="builder")
        op.create_index("ix_builder_deployments_status", "deployments", ["status"], schema="builder")
    op.execute("ALTER TABLE builder.deployments ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE builder.deployments FORCE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS builder_deployments_workspace_isolation ON builder.deployments")
    op.execute(
        "CREATE POLICY builder_deployments_workspace_isolation ON builder.deployments "
        "USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid) "
        "WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid)"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON builder.deployments TO builder_service")


def downgrade() -> None:
    op.drop_table("deployments", schema="builder")
