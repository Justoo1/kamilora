"""supply ordering: the Odoo purchase order number on an imported request

Revision ID: f8b0d2e4a6c7
Revises: b4d6f8a0c2e5
Create Date: 2026-11-18 00:00:00.000000

The Odoo import brings item requests but not purchase orders (another
module's import). A request Odoo had on an order keeps that order's number
here as text, and while it is set and no purchase order line is linked,
purchase_link leaves the request's status alone. One nullable column; no
existing row changes.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f8b0d2e4a6c7"
down_revision: str | Sequence[str] | None = "b4d6f8a0c2e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "so_item_requests",
        sa.Column("odoo_po_name", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("so_item_requests", "odoo_po_name")
