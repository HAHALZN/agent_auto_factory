"""Add Agent lifecycle drafts, compile jobs and immutable versions.

Revision ID: 0020_agent_lifecycle
Revises: 0019_thin_control_plane
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0020_agent_lifecycle"
down_revision = "0019_thin_control_plane"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uuid = postgresql.UUID(as_uuid=True)
    jsonb = postgresql.JSONB(astext_type=sa.Text())
    op.create_table(
        "agents",
        sa.Column("id", uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", uuid, nullable=False),
        sa.Column("definition_id", sa.String(200), nullable=False),
        sa.Column("definition", jsonb, nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("created_by", uuid, nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("workspace_id", "definition_id", name="uq_agents_workspace_definition"),
        schema="control",
    )
    op.create_table(
        "agent_drafts",
        sa.Column("id", uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", uuid, nullable=False),
        sa.Column("agent_id", uuid, sa.ForeignKey("control.agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("current_revision", sa.Integer(), nullable=False),
        sa.Column("created_by", uuid, nullable=False),
        *_timestamps(),
        schema="control",
    )
    op.create_table(
        "agent_draft_revisions",
        sa.Column("id", uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", uuid, nullable=False),
        sa.Column("agent_id", uuid, sa.ForeignKey("control.agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("draft_id", uuid, sa.ForeignKey("control.agent_drafts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("proposal", jsonb, nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("approved_by", uuid),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.UniqueConstraint("draft_id", "revision", name="uq_agent_draft_revisions_revision"),
        schema="control",
    )
    op.create_table(
        "agent_compile_jobs",
        sa.Column("id", uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", uuid, nullable=False),
        sa.Column("agent_id", uuid, nullable=False),
        sa.Column("draft_id", uuid, nullable=False),
        sa.Column("revision_id", uuid, nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("requested_version", sa.String(50), nullable=False),
        sa.Column("compiler_version", sa.String(50), nullable=False),
        sa.Column("idempotency_key", sa.String(300), nullable=False, unique=True),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("claimed_by", sa.String(200)),
        sa.Column("result_version_id", uuid),
        sa.Column("error", jsonb),
        sa.Column("requested_by", uuid, nullable=False),
        *_timestamps(),
        schema="control",
    )
    op.create_table(
        "agent_versions",
        sa.Column("id", uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", uuid, nullable=False),
        sa.Column("agent_id", uuid, nullable=False),
        sa.Column("version", sa.String(50), nullable=False),
        sa.Column("approved_revision_id", uuid, nullable=False),
        sa.Column("approved_content_hash", sa.String(64), nullable=False),
        sa.Column("manifest", jsonb, nullable=False),
        sa.Column("manifest_sha256", sa.String(64), nullable=False),
        sa.Column("package_sha256", sa.String(64), nullable=False),
        sa.Column("object_key", sa.String(1000), nullable=False, unique=True),
        sa.Column("compiler_version", sa.String(50), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("published_by", uuid, nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("agent_id", "version", name="uq_agent_versions_agent_version"),
        schema="control",
    )
    _projection_table("agent_version_scenarios", "scenario_id", "scenario", jsonb)
    _projection_table("agent_version_workflows", "workflow_id", "graph", jsonb, execution_plan=True)
    op.create_table(
        "agent_evaluation_reports",
        sa.Column("id", uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", uuid, nullable=False),
        sa.Column("agent_version_id", uuid, nullable=False),
        sa.Column("report", jsonb, nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        *_timestamps(),
        schema="control",
    )
    tables = (
        "agents",
        "agent_drafts",
        "agent_draft_revisions",
        "agent_compile_jobs",
        "agent_versions",
        "agent_version_scenarios",
        "agent_version_workflows",
        "agent_evaluation_reports",
    )
    for table in tables:
        op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"], schema="control")
    # Compile jobs are queue scheduling metadata and must be claimable before the
    # worker knows which workspace-scoped transaction to open.
    for table in tuple(item for item in tables if item != "agent_compile_jobs"):
        op.execute(f"ALTER TABLE control.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE control.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY control_{table}_workspace_isolation ON control.{table} "
            "USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid) "
            "WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid)"
        )
    op.execute("GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA control TO control_service")
    op.execute("GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA control TO worker_service")


def downgrade() -> None:
    for table in (
        "agent_evaluation_reports",
        "agent_version_workflows",
        "agent_version_scenarios",
        "agent_versions",
        "agent_compile_jobs",
        "agent_draft_revisions",
        "agent_drafts",
        "agents",
    ):
        op.drop_table(table, schema="control")


def _timestamps() -> tuple[sa.Column[object], sa.Column[object]]:
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def _projection_table(
    table: str,
    subject_column: str,
    payload_column: str,
    jsonb: postgresql.JSONB,
    *,
    execution_plan: bool = False,
) -> None:
    columns: list[sa.Column[object] | sa.UniqueConstraint] = [
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(subject_column, sa.String(300), nullable=False),
        sa.Column(payload_column, jsonb, nullable=False),
    ]
    if execution_plan:
        columns.append(sa.Column("execution_plan", jsonb, nullable=False))
    columns.extend(_timestamps())
    columns.append(
        sa.UniqueConstraint(
            "agent_version_id",
            subject_column,
            name=f"uq_{table}_{subject_column}",
        )
    )
    op.create_table(table, *columns, schema="control")
