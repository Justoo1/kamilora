"""tms: one animal per ID number and per chip ID, ignoring case

QA round C (2026-10-12): "ts00001" was accepted beside "TS00001", and two
animals could share a chip ID, which leaves the weight import unable to tell
which animal a row means. The ID number's case-sensitive constraint becomes a
unique index on lower(name); chip IDs get one on lower(trim(chip_id)).

Stops, naming the clashing animals, if the data already breaks either rule:
they are fixed by hand first, as nothing here can know which one is right.

Revision ID: 6d1f3b8a2c47
Revises: 3c7e1a9b5d24
Create Date: 2026-10-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6d1f3b8a2c47"
down_revision: str | Sequence[str] | None = "3c7e1a9b5d24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _clashes(bind, expression: str, where: str) -> list[str]:
    rows = bind.execute(
        sa.text(
            f"SELECT string_agg(name, ', ' ORDER BY name) FROM tms_test_systems "
            f"WHERE {where} GROUP BY company_id, {expression} HAVING count(*) > 1"
        )
    ).fetchall()
    return [row[0] for row in rows]


def upgrade() -> None:
    refuse_clashes(op.get_bind())
    op.drop_constraint(
        "uq_tms_test_system_name_per_company", "tms_test_systems", type_="unique"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_tms_test_systems_name_ci "
        "ON tms_test_systems (company_id, lower(name))"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_tms_test_systems_chip_ci "
        "ON tms_test_systems (company_id, lower(trim(chip_id))) "
        "WHERE chip_id IS NOT NULL AND trim(chip_id) <> ''"
    )


def refuse_clashes(bind) -> None:
    """Stop, naming them, if any animals already break either rule."""
    names = _clashes(bind, "lower(name)", "TRUE")
    chips = _clashes(
        bind, "lower(trim(chip_id))", "chip_id IS NOT NULL AND trim(chip_id) <> ''"
    )
    if names or chips:
        lines = [f"ID numbers differing only in case: {group}" for group in names]
        lines += [f"Animals sharing a chip ID: {group}" for group in chips]
        raise RuntimeError(
            "Fix these test systems before upgrading:\n  " + "\n  ".join(lines)
        )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_tms_test_systems_chip_ci")
    op.execute("DROP INDEX IF EXISTS uq_tms_test_systems_name_ci")
    op.create_unique_constraint(
        "uq_tms_test_system_name_per_company",
        "tms_test_systems",
        ["company_id", "name"],
    )
