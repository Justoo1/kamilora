"""merge the purchase and facility migration heads

Two lineages ran in parallel and both reached a head, so `alembic upgrade head`
refused to pick one and the backend could not boot:

  * 8a9b0c1d2e3f — purchase: one live receipt/bill per PO
  * 2f2cfb953f46 — facility: child tasks, allow_overtime

Neither touches the other's tables, so this is a pure join: no DDL, it only
gives the graph a single head again.

Revision ID: 9b0c1d2e3f4a
Revises: 8a9b0c1d2e3f, 2f2cfb953f46
Create Date: 2026-09-15

"""

# revision identifiers, used by Alembic.
revision = "9b0c1d2e3f4a"
down_revision = ("8a9b0c1d2e3f", "2f2cfb953f46")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """No-op: a merge point carries no DDL of its own."""


def downgrade() -> None:
    """No-op: splitting back into two heads needs no DDL either."""
