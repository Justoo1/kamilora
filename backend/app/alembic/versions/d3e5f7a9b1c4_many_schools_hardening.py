"""Phase 15a: many schools on one database.

- users.is_operator (staff who run the server) and users.is_support (the
  hidden account a support session acts as).
- security_groups: a group an administrator makes belongs to their company;
  built-in groups (no company) stay unique per app, a company's own per
  company and app.
- The (external_system, external_id) uniques of sr_reference_value,
  sr_study_integration and st_reference_value gain company_id, so two
  companies importing from the same system don't collide.

Revision ID: d3e5f7a9b1c4
Revises: c2d4f6a8b0e3
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d3e5f7a9b1c4"
down_revision: str | None = "c2d4f6a8b0e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_EXTERNAL = [
    ("ix_sr_reference_value_external", "sr_reference_value"),
    ("uq_sr_study_integration_external", "sr_study_integration"),
    ("ix_st_reference_value_external", "st_reference_value"),
]


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "is_operator", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.add_column(
        "users",
        sa.Column("is_support", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    op.drop_constraint(
        "uq_security_group_name_app", "security_groups", type_="unique"
    )
    op.create_index(
        "uq_security_group_name_app",
        "security_groups",
        ["name", "app_name"],
        unique=True,
        postgresql_where=sa.text("company_id IS NULL"),
    )
    op.create_index(
        "uq_security_group_company_name_app",
        "security_groups",
        ["company_id", "name", "app_name"],
        unique=True,
        postgresql_where=sa.text("company_id IS NOT NULL"),
    )

    for name, table in _EXTERNAL:
        op.drop_index(name, table_name=table)
        op.create_index(
            name,
            table,
            ["company_id", "external_system", "external_id"],
            unique=True,
            postgresql_where=sa.text("external_id IS NOT NULL"),
        )


def downgrade() -> None:
    for name, table in _EXTERNAL:
        op.drop_index(name, table_name=table)
        op.create_index(
            name,
            table,
            ["external_system", "external_id"],
            unique=True,
            postgresql_where=sa.text("external_id IS NOT NULL"),
        )

    op.drop_index("uq_security_group_company_name_app", table_name="security_groups")
    op.drop_index("uq_security_group_name_app", table_name="security_groups")
    op.create_unique_constraint(
        "uq_security_group_name_app", "security_groups", ["name", "app_name"]
    )

    op.drop_column("users", "is_support")
    op.drop_column("users", "is_operator")
