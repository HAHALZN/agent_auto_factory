"""Add clinical signoff and controlled Builder artifact writes."""

from alembic import op
import sqlalchemy as sa

revision = "0005_builder_release_artifacts"
down_revision = "0004_worker_artifact_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns("reviews", schema="builder")
    }
    if "clinical_signoff" not in columns:
        op.add_column(
            "reviews",
            sa.Column(
                "clinical_signoff",
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            ),
            schema="builder",
        )
    op.execute("GRANT USAGE ON SCHEMA runtime TO builder_service")
    op.execute("GRANT SELECT, INSERT ON runtime.artifacts TO builder_service")


def downgrade() -> None:
    op.execute("REVOKE SELECT, INSERT ON runtime.artifacts FROM builder_service")
    op.drop_column("reviews", "clinical_signoff", schema="builder")
