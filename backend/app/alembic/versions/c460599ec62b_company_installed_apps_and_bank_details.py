"""company installed apps and bank details

Two additions to ``companies`` for Kamilora's Phase 1:

* ``installed_apps``: the apps a company uses (Settings → Apps), as launcher
  ids. NULL means every app the deployment offers, so every existing company
  keeps exactly what it had.
* Bank and remittance details (``bank_*``, ``payment_instructions``), printed
  on the invoice's remittance page instead of details hard-coded in the
  template. All NULL to start: an invoice then names the payee and address.

Revision ID: c460599ec62b
Revises: f1a3c5e7b9d2
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision: str = "c460599ec62b"
down_revision: str | Sequence[str] | None = "f1a3c5e7b9d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BANK_COLUMNS: list[tuple[str, sa.types.TypeEngine]] = [
    ("bank_name", sa.String(200)),
    ("bank_account_name", sa.String(200)),
    ("bank_account_number", sa.String(64)),
    ("bank_branch_code", sa.String(64)),
    ("bank_swift_code", sa.String(16)),
    ("payment_instructions", sa.Text()),
]


def upgrade() -> None:
    op.add_column(
        "companies",
        sa.Column("installed_apps", ARRAY(sa.String(64)), nullable=True),
    )
    for name, type_ in _BANK_COLUMNS:
        op.add_column("companies", sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(_BANK_COLUMNS):
        op.drop_column("companies", name)
    op.drop_column("companies", "installed_apps")
