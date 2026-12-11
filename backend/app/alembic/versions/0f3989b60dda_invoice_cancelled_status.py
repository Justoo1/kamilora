"""invoice cancelled status

Revision ID: 0f3989b60dda
Revises: 486dafb9215f
Create Date: 2026-10-28 12:43:26.880733

Adds Reset to Draft / Cancel for invoices, bills and credit notes (Odoo 17's
button_draft / button_cancel on account.move). `cancelled` is a new member of
the existing `invoice_status_enum`. The follow-up migration that references it
in a partial index's WHERE clause has to be separate: Postgres refuses to
*use* a new enum value, even just name it, inside the transaction that added
it -- and `env.py` runs every pending revision of one `alembic upgrade` inside
a single outer transaction, so even being a later revision isn't enough; the
`ADD VALUE` itself has to commit on its own (same pattern as
8c2fd105e6b4's `autocommit_block()`).
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0f3989b60dda"
down_revision: str | Sequence[str] | None = "486dafb9215f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Must commit on its own -- see module docstring. The follow-up migration
    # that *uses* 'cancelled' runs after this block has already committed.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE invoice_status_enum ADD VALUE IF NOT EXISTS 'cancelled'")


def downgrade() -> None:
    pass
    # `cancelled` is left in invoice_status_enum on purpose -- Postgres cannot
    # drop an enum value, and recreating the type to remove it would mean
    # rewriting the whole `invoices` table for no benefit.
