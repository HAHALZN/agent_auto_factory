"""Add layered blueprint construction persistence.

Revision ID: 0013_blueprint_construction
Revises: 0012_agent_deployments
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013_blueprint_construction"
down_revision = "0012_agent_deployments"
branch_labels = None
depends_on = None


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE builder.{table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE builder.{table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS builder_{table}_workspace_isolation ON builder.{table}")
    op.execute(
        f"CREATE POLICY builder_{table}_workspace_isolation ON builder.{table} "
        "USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid) "
        "WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid)"
    )
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON builder.{table} TO builder_service")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON builder.{table} TO task_service")


def upgrade() -> None:
    op.add_column(
        "builds",
        sa.Column("current_blueprint_revision", sa.Integer(), nullable=True),
        schema="builder",
    )
    op.add_column(
        "builds",
        sa.Column(
            "construction_state",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text(
                '\'{"phase": "PROPOSE_BLUEPRINT", "blueprint_revision": 0}\'::jsonb'
            ),
        ),
        schema="builder",
    )
    op.create_table(
        "blueprint_revisions",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("build_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("blueprint", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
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
        sa.ForeignKeyConstraint(["build_id"], ["builder.builds.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("build_id", "revision"),
        schema="builder",
    )
    op.create_index(
        "ix_builder_blueprint_revisions_workspace_id",
        "blueprint_revisions",
        ["workspace_id"],
        schema="builder",
    )
    op.create_index(
        "ix_builder_blueprint_revisions_build_id",
        "blueprint_revisions",
        ["build_id"],
        schema="builder",
    )
    op.create_table(
        "block_subgraph_revisions",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("build_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("block_id", sa.String(200), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("subgraph", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="DRAFT"),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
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
        sa.ForeignKeyConstraint(["build_id"], ["builder.builds.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("build_id", "block_id", "revision"),
        schema="builder",
    )
    op.create_index(
        "ix_builder_block_subgraph_revisions_workspace_id",
        "block_subgraph_revisions",
        ["workspace_id"],
        schema="builder",
    )
    op.create_index(
        "ix_builder_block_subgraph_revisions_build_id",
        "block_subgraph_revisions",
        ["build_id"],
        schema="builder",
    )
    op.add_column(
        "edit_proposals",
        sa.Column("scope_type", sa.String(30), nullable=False, server_default="manifest"),
        schema="builder",
    )
    op.add_column(
        "edit_proposals", sa.Column("scope_id", sa.String(200), nullable=True), schema="builder"
    )
    op.add_column(
        "edit_proposals",
        sa.Column("candidate_artifact", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        schema="builder",
    )
    op.add_column(
        "design_messages",
        sa.Column("blueprint_revision", sa.Integer(), nullable=False, server_default="0"),
        schema="builder",
    )
    op.add_column(
        "design_messages", sa.Column("block_id", sa.String(200), nullable=True), schema="builder"
    )
    op.add_column(
        "design_messages",
        sa.Column("block_revision", sa.Integer(), nullable=True),
        schema="builder",
    )
    _rls("blueprint_revisions")
    _rls("block_subgraph_revisions")


def downgrade() -> None:
    op.drop_column("design_messages", "block_revision", schema="builder")
    op.drop_column("design_messages", "block_id", schema="builder")
    op.drop_column("design_messages", "blueprint_revision", schema="builder")
    op.drop_column("edit_proposals", "candidate_artifact", schema="builder")
    op.drop_column("edit_proposals", "scope_id", schema="builder")
    op.drop_column("edit_proposals", "scope_type", schema="builder")
    op.drop_table("block_subgraph_revisions", schema="builder")
    op.drop_table("blueprint_revisions", schema="builder")
    op.drop_column("builds", "construction_state", schema="builder")
    op.drop_column("builds", "current_blueprint_revision", schema="builder")
