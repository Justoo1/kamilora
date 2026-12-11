"""drop chem_chemical.lot_end_date

Revision ID: b9f1a4c7d820
Revises: d5a8e3f1b724
Create Date: 2026-10-14 00:00:00.000000

The "Lot end date" field is removed from the Chemical Inventory register —
unused by any downstream logic (no CheckConstraint, no service-layer
reference, not a CSV import column) and dropped at the user's request.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b9f1a4c7d820"
down_revision: Union[str, Sequence[str], None] = "d5a8e3f1b724"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column("chem_chemical", "lot_end_date")


def downgrade() -> None:
    op.add_column(
        "chem_chemical", sa.Column("lot_end_date", sa.Date(), nullable=True)
    )
