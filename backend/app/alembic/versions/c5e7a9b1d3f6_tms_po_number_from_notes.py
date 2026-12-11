"""tms: fill the PO number from what staff wrote in Additional Notes

Revision ID: c5e7a9b1d3f6
Revises: f8b0d2e4a6c7
Create Date: 2026-11-18 00:00:02.000000

Until the animal had a PO number field, staff wrote the purchase order in
Additional Notes: "PO AS2508-2388", "PO: AS2510-2569", "PO 0527-2026",
sometimes followed by other lines. On the US data that is 2,412 animals and
65 orders, every one of them in a shape the pattern below reads (Nii,
2026-11-18). The number is copied into `po_number` so the list finds those
animals by it; the notes are left exactly as they are.

Only where `po_number` is still empty, so a number somebody has typed is
never overwritten, and running it where there is nothing to copy changes
nothing. "AS 2508-2388" is stored as "AS2508-2388", the way the orders are
numbered everywhere else.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c5e7a9b1d3f6"
down_revision: str | Sequence[str] | None = "f8b0d2e4a6c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# "PO", then an optional ":", "#" or "-", then the order number: an optional
# "AS" and two or three groups of digits joined by hyphens.
_PO_IN_NOTES = r"(?i)\mP\.?O\M\s*[:#-]?\s*((?:AS\s*)?[0-9]{2,4}(?:-[0-9]{2,5}){1,2})"


UPGRADE_SQL = f"""
    UPDATE tms_test_systems
    SET po_number = regexp_replace(
        upper(substring(additional_notes from '{_PO_IN_NOTES}')),
        '^AS\\s+',
        'AS'
    )
    WHERE po_number IS NULL
      AND additional_notes IS NOT NULL
      AND substring(additional_notes from '{_PO_IN_NOTES}') IS NOT NULL
"""


def upgrade() -> None:
    # Sent as it is written: `op.execute` would read the ":AS" inside the
    # pattern as a parameter to bind.
    op.get_bind().exec_driver_sql(UPGRADE_SQL)


def downgrade() -> None:
    # Nothing to undo: a copied number cannot be told from one typed since,
    # and the column itself goes with the migration that added it.
    pass
