"""Add project solution revisions and immutable project releases.

Revision ID: 0021_project_solutions
Revises: 0020_agent_lifecycle
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0021_project_solutions"
down_revision = "0020_agent_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uuid = postgresql.UUID(as_uuid=True)
    jsonb = postgresql.JSONB(astext_type=sa.Text())
    op.create_table(
        "project_solutions",
        sa.Column("id", uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", uuid, nullable=False),
        sa.Column("project_id", uuid, nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("current_revision", sa.Integer(), nullable=False),
        sa.Column("created_by", uuid, nullable=False),
        *_timestamps(),
        schema="control",
    )
    op.create_table(
        "project_solution_revisions",
        sa.Column("id", uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", uuid, nullable=False),
        sa.Column(
            "solution_id",
            uuid,
            sa.ForeignKey("control.project_solutions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("proposal", jsonb, nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("confirmed_by", uuid),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.UniqueConstraint("solution_id", "revision", name="uq_project_solution_revision"),
        schema="control",
    )
    op.create_table(
        "project_releases",
        sa.Column("id", uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", uuid, nullable=False),
        sa.Column("project_id", uuid, nullable=False),
        sa.Column("solution_revision_id", uuid, nullable=False),
        sa.Column("base_agent_version_id", uuid, nullable=False),
        sa.Column("base_agent_version_hash", sa.String(64), nullable=False),
        sa.Column("project_diff", jsonb, nullable=False),
        sa.Column("package_sha256", sa.String(64), nullable=False),
        sa.Column("object_key", sa.String(1000), nullable=False, unique=True),
        sa.Column("compiler_version", sa.String(50), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("released_by", uuid, nullable=False),
        *_timestamps(),
        sa.UniqueConstraint(
            "solution_revision_id",
            name="uq_project_releases_solution_revision",
        ),
        schema="control",
    )
    for table in ("project_solutions", "project_solution_revisions", "project_releases"):
        op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"], schema="control")
        op.execute(f"ALTER TABLE control.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE control.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY control_{table}_workspace_isolation ON control.{table} "
            "USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid) "
            "WITH CHECK (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid)"
        )
    op.execute("GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA control TO control_service")


def downgrade() -> None:
    for table in ("project_releases", "project_solution_revisions", "project_solutions"):
        op.drop_table(table, schema="control")


def _timestamps() -> tuple[sa.Column[object], sa.Column[object]]:
    return (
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
    )
