"""Isolate the thin V2 control plane and retire legacy Builder/Task tables.

Revision ID: 0019_thin_control_plane
Revises: 0018_release_risk_lock
"""

from alembic import op

revision = "0019_thin_control_plane"
down_revision = "0018_release_risk_lock"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS control")
    op.execute("ALTER TABLE builder.capability_packages SET SCHEMA control")
    op.execute("ALTER TABLE builder.workflow_releases SET SCHEMA control")

    for table in ("capability_packages", "workflow_releases"):
        op.execute(
            f"DROP POLICY IF EXISTS builder_{table}_workspace_isolation "
            f"ON control.{table}"
        )
        op.execute(
            f"CREATE POLICY control_{table}_workspace_isolation ON control.{table} "
            "USING (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid) "
            "WITH CHECK (workspace_id = "
            "nullif(current_setting('app.workspace_id', true), '')::uuid)"
        )

    op.execute("GRANT USAGE ON SCHEMA platform, control, runtime TO control_service")
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA platform TO control_service")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE ON control.capability_packages, "
        "control.workflow_releases TO control_service"
    )
    op.execute("GRANT SELECT, INSERT ON runtime.artifacts TO control_service")

    # V1 design, proposal, deployment and task state is intentionally not part
    # of the V2 architecture.  Immutable V2 packages/releases were moved above.
    op.execute(
        """
        DROP TABLE IF EXISTS
          builder.block_subgraph_revisions,
          builder.blueprint_revisions,
          builder.design_messages,
          builder.resource_versions,
          builder.resource_drafts,
          builder.customization_requests,
          builder.deployments,
          builder.reviews,
          builder.evaluations,
          builder.edit_proposals,
          builder.manifest_revisions,
          builder.builds,
          builder.requirement_versions,
          builder.requirements,
          builder.published_solutions
        CASCADE
        """
    )
    op.execute("DROP SCHEMA IF EXISTS tasks CASCADE")
    op.execute("DROP TABLE IF EXISTS registry.capabilities CASCADE")
    op.execute(
        """
        DROP TABLE IF EXISTS
          runtime.invocations,
          runtime.approvals,
          runtime.run_events,
          runtime.steps,
          runtime.runs,
          runtime.threads
        CASCADE
        """
    )


def downgrade() -> None:
    # Removed V1 state is deliberately not reconstructed.  The two immutable
    # V2 assets can still be moved back for schema-level rollback.
    op.execute("CREATE SCHEMA IF NOT EXISTS builder")
    op.execute("ALTER TABLE control.capability_packages SET SCHEMA builder")
    op.execute("ALTER TABLE control.workflow_releases SET SCHEMA builder")
    op.execute("DROP SCHEMA IF EXISTS control")
