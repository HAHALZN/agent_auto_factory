"""Add the business task control-plane schema.

Revision ID: 0007_business_task_control_plane
Revises: 0006_runtime_approvals_recovery
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from agent_sdk.db.base import Base
from agent_sdk.db.legacy_models import (
    AlgorithmCallbackInbox,
    BusinessOutbox,
    BusinessTask,
    BusinessTaskAttempt,
    BusinessTaskEvent,
)

revision = "0007_business_task_control_plane"
down_revision = "0006_runtime_approvals_recovery"
branch_labels = None
depends_on = None

TASK_TABLES = (
    BusinessTask.__table__,
    BusinessTaskAttempt.__table__,
    BusinessTaskEvent.__table__,
    BusinessOutbox.__table__,
    AlgorithmCallbackInbox.__table__,
)
RLS_TABLES = (
    "business_tasks",
    "business_task_attempts",
    "business_task_events",
    "business_outbox",
    "algorithm_callback_inbox",
)


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("CREATE SCHEMA IF NOT EXISTS tasks")
    Base.metadata.create_all(bind=bind, tables=list(TASK_TABLES))

    inspector = sa.inspect(bind)
    build_columns = {
        column["name"]
        for column in inspector.get_columns("builds", schema="builder")
    }
    if "current_business_task_id" not in build_columns:
        op.add_column(
            "builds",
            sa.Column(
                "current_business_task_id",
                postgresql.UUID(as_uuid=True),
                nullable=True,
            ),
            schema="builder",
        )
    run_columns = {
        column["name"] for column in inspector.get_columns("runs", schema="runtime")
    }
    if "business_task_id" not in run_columns:
        op.add_column(
            "runs",
            sa.Column("business_task_id", postgresql.UUID(as_uuid=True), nullable=True),
            schema="runtime",
        )
    run_constraints = {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("runs", schema="runtime")
    }
    if "uq_runtime_runs_business_task_id" not in run_constraints:
        op.create_unique_constraint(
            "uq_runtime_runs_business_task_id",
            "runs",
            ["business_task_id"],
            schema="runtime",
        )

    for table in RLS_TABLES:
        qualified = f'tasks."{table}"'
        policy = f"tasks_{table}_workspace_isolation"
        op.execute(f"ALTER TABLE {qualified} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {qualified} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"DROP POLICY IF EXISTS {policy} ON {qualified}"
        )
        op.execute(
            f"CREATE POLICY {policy} ON {qualified} "
            "USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid) "
            "WITH CHECK (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid)"
        )

    op.execute("GRANT USAGE ON SCHEMA platform, tasks TO task_service")
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA platform TO task_service")
    op.execute("GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA tasks TO task_service")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON builder.builds, builder.manifest_revisions, "
        "builder.evaluations TO task_service"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE ON runtime.runs, runtime.approvals TO task_service")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION tasks.claim_business_outbox(batch_size integer DEFAULT 20)
        RETURNS TABLE(workspace_id uuid, outbox_id uuid)
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog
        SET row_security = off
        AS $$
          UPDATE tasks.business_outbox AS item
          SET locked_until = now() + interval '30 seconds',
              updated_at = now()
          WHERE item.id IN (
            SELECT candidate.id
            FROM tasks.business_outbox AS candidate
            WHERE candidate.processed_at IS NULL
              AND candidate.next_attempt_at <= now()
              AND (
                candidate.locked_until IS NULL
                OR candidate.locked_until < now()
              )
            ORDER BY candidate.created_at
            FOR UPDATE SKIP LOCKED
            LIMIT batch_size
          )
          RETURNING item.workspace_id, item.id
        $$
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION tasks.reconcilable_business_tasks(stale_before timestamptz)
        RETURNS TABLE(workspace_id uuid, business_task_id uuid)
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog
        SET row_security = off
        AS $$
          SELECT task.workspace_id, task.id
          FROM tasks.business_tasks AS task
          WHERE task.status IN ('SUBMITTING', 'PROCESSING')
            AND task.updated_at < stale_before
          ORDER BY task.updated_at
          LIMIT 100
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION tasks.claim_business_outbox(integer) FROM PUBLIC")
    op.execute(
        "REVOKE ALL ON FUNCTION tasks.reconcilable_business_tasks(timestamptz) FROM PUBLIC"
    )
    op.execute("GRANT EXECUTE ON FUNCTION tasks.claim_business_outbox(integer) TO task_service")
    op.execute(
        "GRANT EXECUTE ON FUNCTION tasks.reconcilable_business_tasks(timestamptz) TO task_service"
    )


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("DROP FUNCTION IF EXISTS tasks.reconcilable_business_tasks(timestamptz)")
    op.execute("DROP FUNCTION IF EXISTS tasks.claim_business_outbox(integer)")
    op.drop_constraint(
        "uq_runtime_runs_business_task_id",
        "runs",
        schema="runtime",
        type_="unique",
    )
    op.drop_column("runs", "business_task_id", schema="runtime")
    op.drop_column("builds", "current_business_task_id", schema="builder")
    Base.metadata.drop_all(bind=bind, tables=list(reversed(TASK_TABLES)))
    op.execute("DROP SCHEMA IF EXISTS tasks")
