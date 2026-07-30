"""Add durable V2 workflow queue and resumable checkpoints.

Revision ID: 0017_durable_workflow_queue
Revises: 0016_workflow_runs_v2
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0017_durable_workflow_queue"
down_revision = "0016_workflow_runs_v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workflow_runs",
        sa.Column(
            "checkpoint",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        schema="runtime",
    )
    op.alter_column("workflow_runs", "checkpoint", server_default=None, schema="runtime")
    op.add_column(
        "workflow_runs",
        sa.Column("waiting_node_id", sa.String(200), nullable=True),
        schema="runtime",
    )
    op.create_table(
        "workflow_run_queue",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("claimed_by", sa.String(200), nullable=True),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runtime.workflow_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", name="uq_runtime_workflow_run_queue_run"),
        schema="runtime",
    )
    for column in ("workspace_id", "run_id", "available_at", "lease_expires_at"):
        op.create_index(
            f"ix_runtime_workflow_run_queue_{column}",
            "workflow_run_queue",
            [column],
            schema="runtime",
        )
    # Queue rows contain only scheduling metadata. They are deliberately readable
    # across workspaces by the isolated runtime service so it can claim jobs before
    # opening a tenant-scoped transaction for the actual run state.
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON runtime.workflow_run_queue TO runtime_service"
    )


def downgrade() -> None:
    op.drop_table("workflow_run_queue", schema="runtime")
    op.drop_column("workflow_runs", "waiting_node_id", schema="runtime")
    op.drop_column("workflow_runs", "checkpoint", schema="runtime")
