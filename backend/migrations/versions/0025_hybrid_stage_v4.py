"""Add workspace Stage policy, human assignment and constrained Agent providers.

Revision ID: 0025_hybrid_stage_v4
Revises: 0024_business_stage_human_tasks
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0025_hybrid_stage_v4"
down_revision = "0024_business_stage_human_tasks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    jsonb = postgresql.JSONB(astext_type=sa.Text())
    op.create_table(
        "workspace_stage_policies",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy", jsonb, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            primary_key=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("workspace_id"),
        schema="control",
    )
    op.create_index(
        "ix_control_workspace_stage_policies_workspace_id",
        "workspace_stage_policies",
        ["workspace_id"],
        schema="control",
    )
    for name in ("assigned_to", "assigned_by"):
        op.add_column(
            "human_tasks",
            sa.Column(name, postgresql.UUID(as_uuid=True), nullable=True),
            schema="runtime",
        )
    op.add_column(
        "human_tasks",
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True),
        schema="runtime",
    )
    op.create_index(
        "ix_runtime_human_tasks_assigned_to",
        "human_tasks",
        ["assigned_to"],
        schema="runtime",
    )
    op.create_table(
        "constrained_agent_providers",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("stage_id", sa.String(200), nullable=False),
        sa.Column("specification", jsonb, nullable=False),
        sa.Column("tool_allowlist", jsonb, nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("side_effect_class", sa.String(30), nullable=False),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            primary_key=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        schema="control",
    )
    for column in ("workspace_id", "stage_id", "status"):
        op.create_index(
            f"ix_control_constrained_agent_providers_{column}",
            "constrained_agent_providers",
            [column],
            schema="control",
        )
    for table in ("workspace_stage_policies", "constrained_agent_providers"):
        op.execute(f"ALTER TABLE control.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE control.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY control_{table}_workspace_isolation ON control.{table} "
            "USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid) "
            "WITH CHECK (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid)"
        )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON control.workspace_stage_policies TO control_service"
    )
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON control.constrained_agent_providers "
        "TO control_service"
    )


def downgrade() -> None:
    op.drop_table("constrained_agent_providers", schema="control")
    op.drop_index(
        "ix_runtime_human_tasks_assigned_to",
        table_name="human_tasks",
        schema="runtime",
    )
    for name in ("assigned_at", "assigned_by", "assigned_to"):
        op.drop_column("human_tasks", name, schema="runtime")
    op.drop_table("workspace_stage_policies", schema="control")
