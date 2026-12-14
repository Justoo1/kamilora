"""fees: fee items, structures, discounts, bills, receipts and reminders

Kamilora Phase 5: every ``fee_*`` table of ``api/v1/fees/models.py``, and the
``fee_receipt`` sequence (RCT/2026/00001) for every existing company (new
companies get it from ``api/v1/sequences/seed.py``). New tables and enums;
nothing existing changes.

Revision ID: a7c9e1f3b5d2
Revises: f2b4d6e8a0c1
Create Date: 2026-12-11
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a7c9e1f3b5d2"
down_revision: str | Sequence[str] | None = "f2b4d6e8a0c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DISCOUNT_KIND = postgresql.ENUM(
    "percent", "fixed", name="fee_discount_kind", create_type=False
)
BILL_KIND = postgresql.ENUM("term", "extra", name="fee_bill_kind", create_type=False)
BILL_STATUS = postgresql.ENUM(
    "draft", "posted", "cancelled", name="fee_bill_status", create_type=False
)
RECEIPT_STATUS = postgresql.ENUM(
    "posted", "void", name="fee_receipt_status", create_type=False
)
REMINDER_KIND = postgresql.ENUM(
    "manual", "automatic", name="fee_reminder_kind", create_type=False
)
ENUMS = (DISCOUNT_KIND, BILL_KIND, BILL_STATUS, RECEIPT_STATUS, REMINDER_KIND)

TABLES = (
    "fee_reminder_bills",
    "fee_reminders",
    "fee_receipt_allocations",
    "fee_receipts",
    "fee_bill_lines",
    "fee_bills",
    "fee_discounts",
    "fee_student_options",
    "fee_structure_lines",
    "fee_structures",
    "fee_settings_journals",
    "fee_settings",
    "fee_items",
)

#: api/v1/sequences/seed.py SEQUENCE_DEFAULTS["fee_receipt"].
RECEIPT_SEQUENCE = ("fee_receipt", "RCT/%(range_year)s/", "", 5, "yearly")


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
    ]


def _base_constraints() -> list:
    return [
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    ]


def _base_indexes(table: str) -> None:
    op.create_index(op.f(f"ix_{table}_company_id"), table, ["company_id"], unique=False)
    op.create_index(op.f(f"ix_{table}_id"), table, ["id"], unique=False)


def _index(table: str, *columns: str) -> None:
    for column in columns:
        op.create_index(op.f(f"ix_{table}_{column}"), table, [column], unique=False)


def _money(name: str) -> sa.Column:
    return sa.Column(name, sa.Numeric(precision=12, scale=2), nullable=False)


def upgrade() -> None:
    bind = op.get_bind()
    for enum in ENUMS:
        postgresql.ENUM(*enum.enums, name=enum.name).create(bind, checkfirst=True)

    # ── fee_items ─────────────────────────────────────────────────────────
    op.create_table(
        "fee_items",
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("income_account_id", sa.UUID(), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column(
            "is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["income_account_id"], ["accounts.id"], ondelete="RESTRICT"
        ),
        *_base_constraints(),
    )
    _base_indexes("fee_items")
    _index("fee_items", "income_account_id")
    op.create_index(
        "uq_fee_items_name",
        "fee_items",
        ["company_id", sa.text("lower(name)")],
        unique=True,
    )

    # ── fee_settings (+ payment journals) ─────────────────────────────────
    op.create_table(
        "fee_settings",
        sa.Column("sales_journal_id", sa.UUID(), nullable=True),
        sa.Column("due_days", sa.Integer(), server_default="14", nullable=False),
        sa.Column(
            "reminders_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "reminder_first_after_days",
            sa.Integer(),
            server_default="7",
            nullable=False,
        ),
        sa.Column(
            "reminder_repeat_days", sa.Integer(), server_default="14", nullable=False
        ),
        sa.Column(
            "reminder_max_count", sa.Integer(), server_default="3", nullable=False
        ),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["sales_journal_id"], ["journals.id"], ondelete="SET NULL"
        ),
        *_base_constraints(),
        sa.UniqueConstraint("company_id", name="uq_fee_settings_company"),
        sa.CheckConstraint(
            "due_days >= 0 AND due_days <= 365", name="ck_fee_settings_due_days"
        ),
        sa.CheckConstraint(
            "reminder_first_after_days >= 0 AND reminder_first_after_days <= 365",
            name="ck_fee_settings_first_after",
        ),
        sa.CheckConstraint(
            "reminder_repeat_days >= 1 AND reminder_repeat_days <= 365",
            name="ck_fee_settings_repeat",
        ),
        sa.CheckConstraint(
            "reminder_max_count >= 1 AND reminder_max_count <= 20",
            name="ck_fee_settings_max_count",
        ),
    )
    _base_indexes("fee_settings")

    op.create_table(
        "fee_settings_journals",
        sa.Column("settings_id", sa.UUID(), nullable=False),
        sa.Column("journal_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["settings_id"], ["fee_settings.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["journal_id"], ["journals.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("settings_id", "journal_id"),
    )

    # ── fee_structures and their lines ────────────────────────────────────
    op.create_table(
        "fee_structures",
        sa.Column("academic_year_id", sa.UUID(), nullable=False),
        sa.Column("grade_level_id", sa.UUID(), nullable=False),
        sa.Column("programme_id", sa.UUID(), nullable=True),
        sa.Column("notes", sa.String(length=255), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["academic_year_id"], ["sch_academic_years.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["grade_level_id"], ["sch_grade_levels.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["programme_id"], ["sch_programmes.id"], ondelete="RESTRICT"
        ),
        *_base_constraints(),
    )
    _base_indexes("fee_structures")
    _index("fee_structures", "academic_year_id", "grade_level_id", "programme_id")
    op.create_index(
        "uq_fee_structures_level",
        "fee_structures",
        ["academic_year_id", "grade_level_id"],
        unique=True,
        postgresql_where=sa.text("programme_id IS NULL"),
    )
    op.create_index(
        "uq_fee_structures_programme",
        "fee_structures",
        ["academic_year_id", "grade_level_id", "programme_id"],
        unique=True,
        postgresql_where=sa.text("programme_id IS NOT NULL"),
    )

    op.create_table(
        "fee_structure_lines",
        sa.Column("structure_id", sa.UUID(), nullable=False),
        sa.Column("fee_item_id", sa.UUID(), nullable=False),
        _money("amount"),
        sa.Column("term_id", sa.UUID(), nullable=True),
        sa.Column(
            "new_students_only",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "is_optional", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("sequence", sa.Integer(), server_default="10", nullable=False),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["structure_id"], ["fee_structures.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["fee_item_id"], ["fee_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["term_id"], ["sch_terms.id"], ondelete="RESTRICT"),
        *_base_constraints(),
        sa.CheckConstraint(
            "amount > 0 AND amount <= 9999999999.99",
            name="ck_fee_structure_lines_amount",
        ),
    )
    _base_indexes("fee_structure_lines")
    _index("fee_structure_lines", "structure_id", "fee_item_id", "term_id")

    # ── fee_student_options ───────────────────────────────────────────────
    op.create_table(
        "fee_student_options",
        sa.Column("student_id", sa.UUID(), nullable=False),
        sa.Column("fee_item_id", sa.UUID(), nullable=False),
        sa.Column("academic_year_id", sa.UUID(), nullable=False),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["student_id"], ["sch_students.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["fee_item_id"], ["fee_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["academic_year_id"], ["sch_academic_years.id"], ondelete="RESTRICT"
        ),
        *_base_constraints(),
        sa.UniqueConstraint(
            "student_id",
            "fee_item_id",
            "academic_year_id",
            name="uq_fee_student_options",
        ),
    )
    _base_indexes("fee_student_options")
    _index("fee_student_options", "student_id", "fee_item_id", "academic_year_id")

    # ── fee_discounts ─────────────────────────────────────────────────────
    op.create_table(
        "fee_discounts",
        sa.Column("student_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("kind", DISCOUNT_KIND, nullable=False),
        _money("value"),
        sa.Column("fee_item_id", sa.UUID(), nullable=True),
        sa.Column("academic_year_id", sa.UUID(), nullable=True),
        sa.Column(
            "is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["student_id"], ["sch_students.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["fee_item_id"], ["fee_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["academic_year_id"], ["sch_academic_years.id"], ondelete="RESTRICT"
        ),
        *_base_constraints(),
        sa.CheckConstraint(
            "value > 0 AND value <= 9999999999.99 "
            "AND (kind <> 'percent' OR value <= 100)",
            name="ck_fee_discounts_value",
        ),
    )
    _base_indexes("fee_discounts")
    _index("fee_discounts", "student_id", "fee_item_id", "academic_year_id")

    # ── fee_bills ─────────────────────────────────────────────────────────
    op.create_table(
        "fee_bills",
        sa.Column("student_id", sa.UUID(), nullable=False),
        sa.Column("term_id", sa.UUID(), nullable=True),
        sa.Column("class_id", sa.UUID(), nullable=True),
        sa.Column("kind", BILL_KIND, nullable=False),
        sa.Column("status", BILL_STATUS, server_default="draft", nullable=False),
        sa.Column("invoice_id", sa.UUID(), nullable=False),
        sa.Column("cancel_reason", sa.String(length=500), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("emailed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["student_id"], ["sch_students.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["term_id"], ["sch_terms.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["class_id"], ["sch_classes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        *_base_constraints(),
        sa.UniqueConstraint("invoice_id", name="uq_fee_bills_invoice"),
    )
    _base_indexes("fee_bills")
    _index("fee_bills", "student_id", "term_id", "class_id")
    op.create_index(
        "uq_fee_bills_live_term",
        "fee_bills",
        ["student_id", "term_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'term' AND status <> 'cancelled'"),
    )
    op.create_index(
        "ix_fee_bills_company_status",
        "fee_bills",
        ["company_id", "status"],
        unique=False,
    )

    # ── fee_bill_lines: the fee item behind each invoice line ─────────────
    op.create_table(
        "fee_bill_lines",
        sa.Column("bill_id", sa.UUID(), nullable=False),
        sa.Column("invoice_line_id", sa.UUID(), nullable=False),
        sa.Column("fee_item_id", sa.UUID(), nullable=False),
        sa.Column("sequence", sa.Integer(), server_default="0", nullable=False),
        *_base_columns(),
        sa.ForeignKeyConstraint(["bill_id"], ["fee_bills.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["invoice_line_id"], ["invoice_lines.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["fee_item_id"], ["fee_items.id"], ondelete="RESTRICT"),
        *_base_constraints(),
        sa.UniqueConstraint("invoice_line_id", name="uq_fee_bill_lines_invoice_line"),
    )
    _base_indexes("fee_bill_lines")
    _index("fee_bill_lines", "bill_id", "fee_item_id")

    # ── fee_receipts and their allocations ────────────────────────────────
    op.create_table(
        "fee_receipts",
        sa.Column("number", sa.String(length=32), nullable=False),
        sa.Column("student_id", sa.UUID(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("journal_id", sa.UUID(), nullable=False),
        _money("amount"),
        sa.Column("reference", sa.String(length=100), nullable=True),
        sa.Column("payer_name", sa.String(length=120), nullable=True),
        sa.Column("status", RECEIPT_STATUS, server_default="posted", nullable=False),
        sa.Column("void_reason", sa.String(length=500), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_by_id", sa.UUID(), nullable=True),
        sa.Column("emailed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["student_id"], ["sch_students.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["journal_id"], ["journals.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["voided_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        *_base_constraints(),
        sa.UniqueConstraint("company_id", "number", name="uq_fee_receipts_number"),
        sa.CheckConstraint(
            "amount > 0 AND amount <= 9999999999.99", name="ck_fee_receipts_amount"
        ),
    )
    _base_indexes("fee_receipts")
    _index("fee_receipts", "student_id", "journal_id")
    op.create_index(
        "ix_fee_receipts_company_date",
        "fee_receipts",
        ["company_id", "date"],
        unique=False,
    )

    op.create_table(
        "fee_receipt_allocations",
        sa.Column("receipt_id", sa.UUID(), nullable=False),
        sa.Column("bill_id", sa.UUID(), nullable=False),
        sa.Column("payment_id", sa.UUID(), nullable=False),
        _money("amount"),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["receipt_id"], ["fee_receipts.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["bill_id"], ["fee_bills.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"], ondelete="RESTRICT"),
        *_base_constraints(),
        sa.UniqueConstraint("payment_id", name="uq_fee_receipt_allocations_payment"),
        sa.CheckConstraint(
            "amount > 0 AND amount <= 9999999999.99",
            name="ck_fee_receipt_allocations_amount",
        ),
    )
    _base_indexes("fee_receipt_allocations")
    _index("fee_receipt_allocations", "receipt_id", "bill_id")

    # ── fee_reminders (+ the bills each named) ────────────────────────────
    op.create_table(
        "fee_reminders",
        sa.Column("student_id", sa.UUID(), nullable=False),
        _money("amount"),
        sa.Column("sent_to", sa.String(length=1000), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", REMINDER_KIND, nullable=False),
        sa.Column("sent_by_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.ForeignKeyConstraint(
            ["student_id"], ["sch_students.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["sent_by_id"], ["users.id"], ondelete="SET NULL"),
        *_base_constraints(),
    )
    _base_indexes("fee_reminders")
    _index("fee_reminders", "student_id")

    op.create_table(
        "fee_reminder_bills",
        sa.Column("reminder_id", sa.UUID(), nullable=False),
        sa.Column("bill_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["reminder_id"], ["fee_reminders.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["bill_id"], ["fee_bills.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("reminder_id", "bill_id"),
    )

    # ── The receipt sequence for every existing company ───────────────────
    code, prefix, suffix, padding, restart = RECEIPT_SEQUENCE
    company_ids = [
        row[0]
        for row in bind.execute(
            sa.text(
                "SELECT c.id FROM companies c WHERE NOT EXISTS ("
                "SELECT 1 FROM sequences s WHERE s.company_id = c.id AND s.code = :code)"
            ),
            {"code": code},
        )
    ]
    for company_id in company_ids:
        bind.execute(
            sa.text(
                """
                INSERT INTO sequences
                (id, created_at, updated_at, name, code, implementation, active,
                 prefix, suffix, number_next, number_increment, padding,
                 company_id, restart_number, db_sequence_name)
                VALUES
                (:id, NOW(), NOW(), :name, :code, 'no_gap', true,
                 :prefix, :suffix, 1, 1, :padding,
                 :company_id, CAST(:restart AS sequence_restart_period_enum), NULL)
                """
            ),
            {
                "id": uuid.uuid4(),
                "name": f"{code.upper()} Sequence",
                "code": code,
                "prefix": prefix,
                "suffix": suffix,
                "padding": padding,
                "company_id": company_id,
                "restart": restart,
            },
        )


def downgrade() -> None:
    bind = op.get_bind()
    # Its date ranges go with it (ON DELETE CASCADE).
    bind.execute(
        sa.text("DELETE FROM sequences WHERE code = :code"),
        {"code": RECEIPT_SEQUENCE[0]},
    )
    for table in TABLES:
        op.drop_table(table)
    for enum in ENUMS:
        postgresql.ENUM(name=enum.name).drop(bind, checkfirst=True)
