"""add partner pricelist FK

PROD-304b (§4.14): partners.pricelist_id gains its real FK now that
`pricelists` exists (the column itself is foundations PROD-107 groundwork).

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
Create Date: 2026-07-19 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d0e1f2a3b4c5"
down_revision: Union[str, Sequence[str], None] = "c9d0e1f2a3b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_foreign_key(
        "fk_partners_pricelist_id",
        "partners",
        "pricelists",
        ["pricelist_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_partners_pricelist_id", "partners", type_="foreignkey")
