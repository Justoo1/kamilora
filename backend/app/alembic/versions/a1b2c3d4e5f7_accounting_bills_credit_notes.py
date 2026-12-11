"""accounting_bills_credit_notes

Adds vendor bills, credit notes, and refund support to the accounting module:
  - Extends move_type_enum with 'out_refund' and 'in_refund' values.
  - Creates invoice_type_enum and adds invoice_type column to invoices.
  - Adds source_invoice_id FK to invoices (links credit notes to source docs).

Revision ID: a1b2c3d4e5f7
Revises: c6889bf653ae
Create Date: 2026-05-06 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a1b2c3d4e5f7"
down_revision: Union[str, Sequence[str], None] = "c6889bf653ae"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── 1. Extend move_type_enum ──────────────────────────────────────────────
    # PostgreSQL only allows adding values to an existing native enum, never
    # removing them.  IF NOT EXISTS guards against re-running on an already
    # migrated database.
    op.execute("ALTER TYPE move_type_enum ADD VALUE IF NOT EXISTS 'out_refund'")
    op.execute("ALTER TYPE move_type_enum ADD VALUE IF NOT EXISTS 'in_refund'")

    # ── 2. Create invoice_type_enum ───────────────────────────────────────────
    invoice_type_enum = sa.Enum(
        "out_invoice", "in_invoice", "out_refund", "in_refund",
        name="invoice_type_enum",
    )
    invoice_type_enum.create(op.get_bind(), checkfirst=True)

    # ── 3. Add invoice_type column to invoices ────────────────────────────────
    # server_default ensures existing rows are populated as customer invoices.
    op.add_column(
        "invoices",
        sa.Column(
            "invoice_type",
            sa.Enum(
                "out_invoice", "in_invoice", "out_refund", "in_refund",
                name="invoice_type_enum",
                create_type=False,
            ),
            nullable=False,
            server_default="out_invoice",
        ),
    )
    # Drop the server_default after backfill so future inserts must be explicit.
    op.alter_column("invoices", "invoice_type", server_default=None)

    # ── 4. Add source_invoice_id FK to invoices ───────────────────────────────
    op.add_column(
        "invoices",
        sa.Column("source_invoice_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_invoices_source_invoice_id",
        "invoices",
        "invoices",
        ["source_invoice_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # ── 5. Indexes ────────────────────────────────────────────────────────────
    op.create_index(
        "ix_invoices_company_type", "invoices", ["company_id", "invoice_type"]
    )
    op.create_index(
        "ix_invoices_source_invoice_id", "invoices", ["source_invoice_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_invoices_source_invoice_id", table_name="invoices")
    op.drop_index("ix_invoices_company_type", table_name="invoices")

    op.drop_constraint(
        "fk_invoices_source_invoice_id", "invoices", type_="foreignkey"
    )
    op.drop_column("invoices", "source_invoice_id")
    op.drop_column("invoices", "invoice_type")

    sa.Enum(name="invoice_type_enum").drop(op.get_bind(), checkfirst=True)

    # Note: PostgreSQL does not support removing values from a native enum type.
    # The 'out_refund' and 'in_refund' values added to move_type_enum cannot be
    # rolled back without recreating the type (which would require migrating all
    # dependent tables).
