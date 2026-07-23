"""Scope published solution versions to a workspace."""

from alembic import op
import sqlalchemy as sa

revision = "0003_solution_workspace_unique"
down_revision = "0002_runtime_durability"
branch_labels = None
depends_on = None


def upgrade() -> None:
    constraints = {
        constraint["name"]
        for constraint in sa.inspect(op.get_bind()).get_unique_constraints(
            "published_solutions",
            schema="builder",
        )
    }
    if "uq_published_solutions_solution_id" in constraints:
        op.drop_constraint(
            "uq_published_solutions_solution_id",
            "published_solutions",
            schema="builder",
            type_="unique",
        )
    if "uq_published_solutions_workspace_solution_version" not in constraints:
        op.create_unique_constraint(
            "uq_published_solutions_workspace_solution_version",
            "published_solutions",
            ["workspace_id", "solution_id", "version"],
            schema="builder",
        )


def downgrade() -> None:
    op.drop_constraint(
        "uq_published_solutions_workspace_solution_version",
        "published_solutions",
        schema="builder",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_published_solutions_solution_id",
        "published_solutions",
        ["solution_id", "version"],
        schema="builder",
    )
