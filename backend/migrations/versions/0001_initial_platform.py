"""Create v1 platform schemas, tables, grants, and workspace RLS."""

from alembic import op

from agent_sdk.db.base import Base
from agent_sdk.db import legacy_models, models  # noqa: F401

revision = "0001_initial_platform"
down_revision = None
branch_labels = None
depends_on = None

SCHEMAS = ("platform", "registry", "builder", "runtime", "audit")
RLS_TABLES = (
    ("platform", "memberships"),
    ("builder", "requirements"),
    ("builder", "requirement_versions"),
    ("builder", "builds"),
    ("builder", "manifest_revisions"),
    ("builder", "edit_proposals"),
    ("builder", "evaluations"),
    ("builder", "reviews"),
    ("builder", "published_solutions"),
    ("runtime", "threads"),
    ("runtime", "artifacts"),
    ("runtime", "runs"),
    ("runtime", "steps"),
    ("runtime", "run_events"),
    ("runtime", "approvals"),
    ("runtime", "invocations"),
    ("audit", "audit_logs"),
)
INITIAL_TABLE_KEYS = (
    "platform.organizations",
    "platform.workspaces",
    "platform.users",
    "platform.memberships",
    "registry.capabilities",
    *(f"{schema}.{table}" for schema, table in RLS_TABLES),
)


def upgrade() -> None:
    bind = op.get_bind()
    for schema in SCHEMAS:
        op.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    legacy_tables = [Base.metadata.tables[key] for key in INITIAL_TABLE_KEYS]
    Base.metadata.create_all(bind=bind, tables=legacy_tables)
    for schema, table in RLS_TABLES:
        qualified = f'"{schema}"."{table}"'
        policy = f"{schema}_{table}_workspace_isolation"
        op.execute(f"ALTER TABLE {qualified} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {qualified} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {policy} ON {qualified} "
            "USING (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid) "
            "WITH CHECK (workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid)"
        )

    op.execute("ALTER TABLE registry.capabilities ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE registry.capabilities FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY registry_capabilities_workspace_isolation ON registry.capabilities "
        "USING (workspace_id IS NULL OR workspace_id = "
        "nullif(current_setting('app.workspace_id', true), '')::uuid) "
        "WITH CHECK (workspace_id IS NULL OR workspace_id = "
        "nullif(current_setting('app.workspace_id', true), '')::uuid)"
    )

    op.execute("GRANT USAGE ON SCHEMA platform, registry, builder, audit TO builder_service")
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA platform TO builder_service")
    op.execute("GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA registry, builder TO builder_service")
    op.execute("GRANT INSERT, SELECT ON ALL TABLES IN SCHEMA audit TO builder_service")
    op.execute("GRANT USAGE ON SCHEMA platform, registry, builder, runtime, audit TO runtime_service")
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA platform, registry TO runtime_service")
    op.execute("GRANT SELECT ON builder.published_solutions TO runtime_service")
    op.execute("GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA runtime TO runtime_service")
    op.execute("GRANT INSERT, SELECT ON ALL TABLES IN SCHEMA audit TO runtime_service")
    op.execute("GRANT USAGE ON SCHEMA registry, runtime TO worker_service")
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA registry TO worker_service")
    op.execute("GRANT SELECT, UPDATE ON runtime.invocations TO worker_service")


def downgrade() -> None:
    bind = op.get_bind()
    legacy_tables = [Base.metadata.tables[key] for key in INITIAL_TABLE_KEYS]
    Base.metadata.drop_all(bind=bind, tables=legacy_tables)
    for schema in reversed(SCHEMAS):
        op.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
