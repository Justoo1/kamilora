"""tms: an ID number belongs to one animal per species

Revision ID: e7a9c1d3f5b6
Revises: d6f8b0c2e4a5
Create Date: 2026-11-12 00:00:00.000000

The colony numbers each species on its own: Odoo holds hamsters 1001-1011
(2020-21) and rabbits 1001-1011 (2022-24), different animals with the same ID
number, and the import had to leave the second of each out. The unique index
on (company, lower(name)) becomes (company, species, lower(name)): still one
animal per ID number, ignoring case, within a species (Nii, 2026-11-12).
Loosening only: no existing row can break the new rule.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e7a9c1d3f5b6"
down_revision: str | Sequence[str] | None = "d6f8b0c2e4a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_tms_test_systems_name_ci")
    op.execute(
        "CREATE UNIQUE INDEX uq_tms_test_systems_name_ci "
        "ON tms_test_systems (company_id, species_id, lower(name))"
    )


def downgrade() -> None:
    # The older rule cannot hold once two species share an ID number: stop,
    # naming them, rather than drop an animal to make it fit.
    clashes = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT string_agg(name, ', ' ORDER BY name) FROM tms_test_systems "
                "GROUP BY company_id, lower(name) HAVING count(*) > 1"
            )
        )
        .fetchall()
    )
    if clashes:
        raise RuntimeError(
            "These ID numbers are used by animals of more than one species; "
            "rename them before downgrading:\n  "
            + "\n  ".join(row[0] for row in clashes)
        )
    op.execute("DROP INDEX IF EXISTS uq_tms_test_systems_name_ci")
    op.execute(
        "CREATE UNIQUE INDEX uq_tms_test_systems_name_ci "
        "ON tms_test_systems (company_id, lower(name))"
    )
