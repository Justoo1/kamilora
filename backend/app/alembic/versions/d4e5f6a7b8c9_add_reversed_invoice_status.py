"""add reversed invoice status

Adds a ``reversed`` value to ``invoice_status_enum`` so a customer invoice or
vendor bill that has been fully offset by a posted credit note is shown as
reversed (rather than ``paid``) everywhere the status appears.

Revision ID: d4e5f6a7b8c9
Revises: ecfad4e828b9
Create Date: 2026-06-05

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: str | Sequence[str] | None = "ecfad4e828b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ALTER TYPE ... ADD VALUE cannot run inside a transaction block. Alembic
    # wraps migrations in a transaction, so commit it first and run the DDL on
    # the raw connection with autocommit.
    op.execute("COMMIT")
    op.execute("ALTER TYPE invoice_status_enum ADD VALUE IF NOT EXISTS 'reversed'")


def downgrade() -> None:
    # PostgreSQL cannot drop a single enum value. Rebuild the type without
    # 'reversed', mapping any rows that use it back to 'paid' (the prior
    # behaviour for a fully-offset document).
    op.execute("COMMIT")
    op.execute("UPDATE invoices SET status = 'paid' WHERE status = 'reversed'")
    op.execute("ALTER TYPE invoice_status_enum RENAME TO invoice_status_enum_old")
    op.execute("CREATE TYPE invoice_status_enum AS ENUM ('draft', 'posted', 'paid')")
    op.execute(
        "ALTER TABLE invoices ALTER COLUMN status TYPE invoice_status_enum "
        "USING status::text::invoice_status_enum"
    )
    op.execute("DROP TYPE invoice_status_enum_old")
