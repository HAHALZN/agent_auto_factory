"""Add customer customization requests and versioned resources.

Revision ID: 0011_customer_customization
Revises: 0010_builder_design_messages
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011_customer_customization"
down_revision = "0010_builder_design_messages"
branch_labels = None
depends_on = None


def _common_columns() -> list[sa.Column]:
    return [
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    ]


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names(schema="builder"))
    if "customization_requests" not in tables:
        op.create_table(
            "customization_requests",
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("build_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("status", sa.String(length=40), nullable=False),
            sa.Column("request", postgresql.JSONB(), nullable=False),
            sa.Column("decision", postgresql.JSONB(), nullable=True),
            sa.Column("proposal_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("business_task_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error", postgresql.JSONB(), nullable=True),
            sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
            *_common_columns(),
            sa.ForeignKeyConstraint(["build_id"], ["builder.builds.id"]),
            sa.PrimaryKeyConstraint("id"),
            schema="builder",
        )
        op.create_index(
            "ix_builder_customization_requests_workspace_id",
            "customization_requests",
            ["workspace_id"],
            schema="builder",
        )
        op.create_index(
            "ix_builder_customization_requests_build_id",
            "customization_requests",
            ["build_id"],
            schema="builder",
        )
    if "resource_drafts" not in tables:
        op.create_table(
            "resource_drafts",
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("build_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column(
                "customization_request_id",
                postgresql.UUID(as_uuid=True),
                nullable=False,
            ),
            sa.Column("resource_id", sa.String(length=300), nullable=False),
            sa.Column("resource_type", sa.String(length=40), nullable=False),
            sa.Column("proposed_version", sa.String(length=50), nullable=False),
            sa.Column("content", postgresql.JSONB(), nullable=False),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=40), nullable=False),
            sa.Column("target_node_id", sa.String(length=200), nullable=False),
            sa.Column("target_slot", sa.String(length=100), nullable=False),
            sa.Column("approved_by", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column(
                "approval_comment",
                sa.Text(),
                nullable=False,
                server_default="",
            ),
            *_common_columns(),
            sa.ForeignKeyConstraint(["build_id"], ["builder.builds.id"]),
            sa.ForeignKeyConstraint(
                ["customization_request_id"],
                ["builder.customization_requests.id"],
            ),
            sa.PrimaryKeyConstraint("id"),
            schema="builder",
        )
        op.create_index(
            "ix_builder_resource_drafts_workspace_id",
            "resource_drafts",
            ["workspace_id"],
            schema="builder",
        )
        op.create_index(
            "ix_builder_resource_drafts_build_id",
            "resource_drafts",
            ["build_id"],
            schema="builder",
        )
        op.create_index(
            "ix_builder_resource_drafts_customization_request_id",
            "resource_drafts",
            ["customization_request_id"],
            schema="builder",
        )
    if "resource_versions" not in tables:
        op.create_table(
            "resource_versions",
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("resource_id", sa.String(length=300), nullable=False),
            sa.Column("resource_type", sa.String(length=40), nullable=False),
            sa.Column("version", sa.String(length=50), nullable=False),
            sa.Column("content", postgresql.JSONB(), nullable=False),
            sa.Column("content_sha256", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=30), nullable=False),
            sa.Column("source_draft_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
            *_common_columns(),
            sa.ForeignKeyConstraint(
                ["source_draft_id"],
                ["builder.resource_drafts.id"],
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "workspace_id",
                "resource_id",
                "version",
                name="uq_builder_resource_versions_workspace_resource_version",
            ),
            schema="builder",
        )
        op.create_index(
            "ix_builder_resource_versions_workspace_id",
            "resource_versions",
            ["workspace_id"],
            schema="builder",
        )
    for table in (
        "customization_requests",
        "resource_drafts",
        "resource_versions",
    ):
        op.execute(f"ALTER TABLE builder.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE builder.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"DROP POLICY IF EXISTS builder_{table}_workspace_isolation "
            f"ON builder.{table}"
        )
        op.execute(
            f"CREATE POLICY builder_{table}_workspace_isolation ON builder.{table} "
            "USING (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid) "
            "WITH CHECK (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid)"
        )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON "
        "builder.customization_requests, builder.resource_drafts, builder.resource_versions "
        "TO builder_service, task_service"
    )


def downgrade() -> None:
    op.drop_table("resource_versions", schema="builder")
    op.drop_table("resource_drafts", schema="builder")
    op.drop_table("customization_requests", schema="builder")
