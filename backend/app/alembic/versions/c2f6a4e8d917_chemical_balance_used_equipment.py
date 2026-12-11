"""chem_chemical.balance_used -> balance_used_equipment_id

Revision ID: c2f6a4e8d917
Revises: 1e4bde8c8d0f
Create Date: 2026-11-05 20:00:00.000000

The "Balance used" field used to be free text (an asset number typed in by
hand) because this port had no equipment/maintenance entity to point at. The
`maintenance` module's own equipment register (`mt_equipment`) has since
landed, so this now FKs into it instead -- picked from equipment whose
category's `usage_key == "weighing"` (`GET
/maintenance/equipment/options?usage=weighing`), the cross-module contract
`maintenance/__init__.py` already documents for exactly this module.

Data: best-effort backfill by matching the old free-text value against an
equipment row's `asset_number` in the same company (case/whitespace
insensitive) before the text column is dropped. A value that does not match
any equipment row is simply lost -- there is no way to invent an equipment
record from a typed string, and `chem_inventory` has no production tenants
yet (dev/test only).
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c2f6a4e8d917"
down_revision: Union[str, Sequence[str], None] = "1e4bde8c8d0f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "chem_chemical",
        sa.Column("balance_used_equipment_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_chem_chemical_balance_used_equipment_id",
        "chem_chemical",
        "mt_equipment",
        ["balance_used_equipment_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.execute(
        """
        UPDATE chem_chemical AS c
        SET balance_used_equipment_id = e.id
        FROM mt_equipment AS e
        WHERE c.company_id = e.company_id
          AND c.balance_used IS NOT NULL
          AND e.asset_number IS NOT NULL
          AND lower(trim(c.balance_used)) = lower(trim(e.asset_number))
        """
    )
    op.drop_column("chem_chemical", "balance_used")


def downgrade() -> None:
    op.add_column(
        "chem_chemical", sa.Column("balance_used", sa.String(length=128), nullable=True)
    )
    op.execute(
        """
        UPDATE chem_chemical AS c
        SET balance_used = e.asset_number
        FROM mt_equipment AS e
        WHERE c.balance_used_equipment_id = e.id
        """
    )
    op.drop_constraint(
        "fk_chem_chemical_balance_used_equipment_id", "chem_chemical", type_="foreignkey"
    )
    op.drop_column("chem_chemical", "balance_used_equipment_id")
