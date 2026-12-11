"""Backfill legacy document-number codes into the new Sequence table

Revision ID: 3b4c5d6e7f8a
Revises: 2a3b4c5d6e7f
Create Date: 2026-09-11 00:00:00.000000

Migrates the 9 hardcoded document-number codes (po, so, bill, rinv, rbill, pay, stm,
misc, invoice) from SequenceConfig + per-module counter logic into the new unified
Sequence table. One row per Company per code, implementation=no_gap for all.

Seeding logic:
- po: reads from purchase_sequences.sequence_number + 1 directly (exact)
- so/bill/rinv/rbill/pay/stm/misc: COUNT(*) of existing rows per company/year + 1
- invoice: COUNT(*) of all non-draft out_invoice rows per company + 1
  (Note: invoice is globally scoped, not per-day, per the decision to drop daily resets)
"""
from collections.abc import Sequence as AlembicSequence
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3b4c5d6e7f8a"
down_revision: str | AlembicSequence[str] | None = "2a3b4c5d6e7f"
branch_labels: str | AlembicSequence[str] | None = None
depends_on: str | AlembicSequence[str] | None = None


def upgrade() -> None:
    """Backfill legacy sequence codes into the Sequence table."""
    connection = op.get_bind()

    # Get all companies
    companies = connection.execute(
        sa.text("SELECT id FROM companies ORDER BY created_at")
    ).fetchall()

    if not companies:
        # No companies yet; nothing to backfill
        return

    # Map of code -> (prefix, suffix, padding, separator, reset_frequency, seed_query_fn)
    # seed_query_fn is a callable that takes (connection, company_id) and returns the seeded number_next
    defaults = {
        "po": ("PO", "", 5, "/", "yearly"),
        "so": ("SO", "", 5, "/", "yearly"),
        "bill": ("BILL", "", 4, "/", "yearly"),
        "rinv": ("RINV", "", 5, "/", "yearly"),
        "rbill": ("RBILL", "", 5, "/", "yearly"),
        "pay": ("PAY", "", 5, "/", "yearly"),
        "stm": ("STM", "", 5, "/", "yearly"),
        "misc": ("MISC", "", 5, "/", "yearly"),
        "invoice": ("%(range_year)s%(doy)s-", "", 3, "", "daily"),
    }

    def seed_po(conn, company_id):
        """PO: read directly from purchase_sequences."""
        row = conn.execute(
            sa.text(
                "SELECT sequence_number FROM purchase_sequences "
                "WHERE company_id = :cid AND sequence_code = 'PO' LIMIT 1"
            ),
            {"cid": company_id},
        ).first()
        return (row[0] + 1) if row else 1

    def seed_so(conn, company_id):
        """SO: COUNT(*) of sale orders for current year."""
        row = conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM sale_orders "
                "WHERE company_id = :cid AND EXTRACT(YEAR FROM date_order) = EXTRACT(YEAR FROM NOW()) "
            ),
            {"cid": company_id},
        ).first()
        return (row[0] + 1) if row and row[0] else 1

    def seed_bill(conn, company_id):
        """Bill (in_invoice): COUNT(*) for current year."""
        row = conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM invoices "
                "WHERE company_id = :cid AND invoice_type = 'in_invoice' "
                "AND EXTRACT(YEAR FROM date) = EXTRACT(YEAR FROM NOW()) "
            ),
            {"cid": company_id},
        ).first()
        return (row[0] + 1) if row and row[0] else 1

    def seed_rinv(conn, company_id):
        """Refund out (out_refund): COUNT(*) for current year."""
        row = conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM invoices "
                "WHERE company_id = :cid AND invoice_type = 'out_refund' "
                "AND EXTRACT(YEAR FROM date) = EXTRACT(YEAR FROM NOW()) "
            ),
            {"cid": company_id},
        ).first()
        return (row[0] + 1) if row and row[0] else 1

    def seed_rbill(conn, company_id):
        """Refund in (in_refund): COUNT(*) for current year."""
        row = conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM invoices "
                "WHERE company_id = :cid AND invoice_type = 'in_refund' "
                "AND EXTRACT(YEAR FROM date) = EXTRACT(YEAR FROM NOW()) "
            ),
            {"cid": company_id},
        ).first()
        return (row[0] + 1) if row and row[0] else 1

    def seed_pay(conn, company_id):
        """Payment: COUNT(*) for current year."""
        row = conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM payments "
                "WHERE company_id = :cid AND EXTRACT(YEAR FROM date) = EXTRACT(YEAR FROM NOW()) "
            ),
            {"cid": company_id},
        ).first()
        return (row[0] + 1) if row and row[0] else 1

    def seed_stm(conn, company_id):
        """Statement: COUNT(*) for current year."""
        row = conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM bank_statements "
                "WHERE company_id = :cid AND EXTRACT(YEAR FROM date) = EXTRACT(YEAR FROM NOW()) "
            ),
            {"cid": company_id},
        ).first()
        return (row[0] + 1) if row and row[0] else 1

    def seed_misc(conn, company_id):
        """Misc (journal entry): COUNT(*) for current year."""
        row = conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM account_moves "
                "WHERE company_id = :cid AND move_type = 'misc' "
                "AND EXTRACT(YEAR FROM date) = EXTRACT(YEAR FROM NOW()) "
            ),
            {"cid": company_id},
        ).first()
        return (row[0] + 1) if row and row[0] else 1

    def seed_invoice(conn, company_id):
        """Invoice (out_invoice, non-draft): COUNT(*) globally (not per-day)."""
        row = conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM invoices "
                "WHERE company_id = :cid AND invoice_type = 'out_invoice' AND status != 'draft'"
            ),
            {"cid": company_id},
        ).first()
        return (row[0] + 1) if row and row[0] else 1

    seed_funcs = {
        "po": seed_po,
        "so": seed_so,
        "bill": seed_bill,
        "rinv": seed_rinv,
        "rbill": seed_rbill,
        "pay": seed_pay,
        "stm": seed_stm,
        "misc": seed_misc,
        "invoice": seed_invoice,
    }

    # For each company, create one Sequence row per code
    for company_row in companies:
        company_id = company_row[0]

        for code, (prefix, suffix, padding, separator, reset_freq) in defaults.items():
            seq_id = str(uuid4())
            seed_func = seed_funcs[code]
            number_next = seed_func(connection, company_id)

            connection.execute(
                sa.text(
                    """
                    INSERT INTO sequences
                    (id, created_at, updated_at, name, code, implementation, active,
                     prefix, suffix, number_next, number_increment, padding, company_id, use_date_range, db_sequence_name)
                    VALUES
                    (:id, NOW(), NOW(), :name, :code, 'no_gap', true,
                     :prefix, :suffix, :number_next, 1, :padding, :company_id, false, NULL)
                    ON CONFLICT DO NOTHING
                    """
                ),
                {
                    "id": seq_id,
                    "name": f"{code.upper()} Sequence",
                    "code": code,
                    "prefix": prefix,
                    "suffix": suffix,
                    "number_next": number_next,
                    "padding": padding,
                    "company_id": company_id,
                },
            )


def downgrade() -> None:
    """Remove backfilled sequences."""
    # Delete all sequences with codes matching the 9 legacy codes
    connection = op.get_bind()
    codes = ("po", "so", "bill", "rinv", "rbill", "pay", "stm", "misc", "invoice")
    connection.execute(
        sa.text(f"DELETE FROM sequences WHERE code IN ({','.join('?' * len(codes))})"),
        codes,
    )
