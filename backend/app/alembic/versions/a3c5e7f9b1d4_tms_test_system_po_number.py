"""tms: the purchase order number an animal arrived on

Revision ID: a3c5e7f9b1d4
Revises: a3c5e7f9b1d2
Create Date: 2026-11-18 00:00:00.000000

Staff asked for the arrival date, the supplier and the PO number on the
animal's form, and to find an animal by its PO number (user feedback,
2026-11-18). Arrival date and supplier were already columns; the PO number is
new. Free text, not a link to a purchase order: most animals were ordered
before Kamilora held the orders. Additive only: a nullable column and its index.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3c5e7f9b1d4"
down_revision: str | Sequence[str] | None = "a3c5e7f9b1d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tms_test_systems", sa.Column("po_number", sa.String(length=64), nullable=True)
    )
    op.create_index("ix_tms_test_systems_po_number", "tms_test_systems", ["po_number"])
    op.create_index(
        "ix_tms_test_systems_company_arrival",
        "tms_test_systems",
        ["company_id", "date_of_arrival"],
    )


def downgrade() -> None:
    op.drop_index("ix_tms_test_systems_company_arrival", table_name="tms_test_systems")
    op.drop_index("ix_tms_test_systems_po_number", table_name="tms_test_systems")
    op.drop_column("tms_test_systems", "po_number")
