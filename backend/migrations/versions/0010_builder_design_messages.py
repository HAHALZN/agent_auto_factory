"""Add persisted conversational builder messages.

Revision ID: 0010_builder_design_messages
Revises: 0009_task_schema_access
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010_builder_design_messages"
down_revision = "0009_task_schema_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "design_messages" not in inspector.get_table_names(schema="builder"):
        op.create_table(
            "design_messages",
            sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("build_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("sequence", sa.Integer(), nullable=False),
            sa.Column("role", sa.String(length=20), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("business_task_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("requirement_version", sa.Integer(), nullable=False),
            sa.Column(
                "manifest_revision",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
            sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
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
            sa.ForeignKeyConstraint(["build_id"], ["builder.builds.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "build_id",
                "sequence",
                name="uq_builder_design_messages_build_sequence",
            ),
            schema="builder",
        )
        op.create_index(
            "ix_builder_design_messages_workspace_id",
            "design_messages",
            ["workspace_id"],
            schema="builder",
        )
        op.create_index(
            "ix_builder_design_messages_build_id",
            "design_messages",
            ["build_id"],
            schema="builder",
        )
    op.execute("ALTER TABLE builder.design_messages ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE builder.design_messages FORCE ROW LEVEL SECURITY")
    op.execute(
        "DROP POLICY IF EXISTS builder_design_messages_workspace_isolation "
        "ON builder.design_messages"
    )
    op.execute(
        "CREATE POLICY builder_design_messages_workspace_isolation "
        "ON builder.design_messages "
        "USING (workspace_id = "
        "nullif(current_setting('app.workspace_id', true), '')::uuid) "
        "WITH CHECK (workspace_id = "
        "nullif(current_setting('app.workspace_id', true), '')::uuid)"
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON builder.design_messages, "
        "builder.requirements, builder.requirement_versions TO task_service"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON builder.design_messages TO builder_service")


def downgrade() -> None:
    op.drop_table("design_messages", schema="builder")
