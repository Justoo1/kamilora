"""payroll: Ghana PAYE and SSNIT pay runs

Kamilora Phase 5: every ``pay_*`` table of ``api/v1/payroll/models.py``:
settings per company, dated PAYE band sets and their bands, employee pay
profiles and their allowances and deductions, pay runs and payslips. New
tables and enums; nothing existing changes.

Every company that already exists gets its payroll settings (the Ghana
SSNIT rates; salaries expense = its account 5100 if it has one) and the 2024
GRA monthly PAYE bands effective 2024-01-01, the same as
``api/v1/payroll/seed.py`` gives a new company.

Revision ID: f2b4d6e8a0c1
Revises: e8a1c3b5d7f9
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f2b4d6e8a0c1"
down_revision: str | Sequence[str] | None = "e8a1c3b5d7f9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PAYMENT_METHOD = postgresql.ENUM(
    "bank", "mobile_money", "cash", name="pay_payment_method", create_type=False
)
COMPONENT_KIND = postgresql.ENUM(
    "allowance", "deduction", name="pay_component_kind", create_type=False
)
AMOUNT_TYPE = postgresql.ENUM(
    "fixed", "percent", name="pay_amount_type", create_type=False
)
RUN_STATE = postgresql.ENUM(
    "draft", "posted", "paid", "cancelled", name="pay_run_state", create_type=False
)
ENUMS = (PAYMENT_METHOD, COMPONENT_KIND, AMOUNT_TYPE, RUN_STATE)

TABLES = (
    "pay_payslips",
    "pay_runs",
    "pay_salary_components",
    "pay_employee_profiles",
    "pay_tax_bands",
    "pay_tax_band_sets",
    "pay_settings",
)

# 2024 GRA monthly bands: (sequence, width or None for the rest, rate %).
GRA_2024_BANDS = (
    (0, "490.00", "0.00"),
    (1, "110.00", "5.00"),
    (2, "130.00", "10.00"),
    (3, "3166.67", "17.50"),
    (4, "16000.00", "25.00"),
    (5, "30520.00", "30.00"),
    (6, None, "35.00"),
)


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


def _money(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.Numeric(precision=12, scale=2), nullable=nullable)


def upgrade() -> None:
    bind = op.get_bind()
    for enum in ENUMS:
        postgresql.ENUM(*enum.enums, name=enum.name).create(bind, checkfirst=True)

    # ── pay_settings ──────────────────────────────────────────────────────
    op.create_table(
        "pay_settings",
        sa.Column(
            "ssnit_enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "paye_enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "ssnit_employee_rate",
            sa.Numeric(precision=5, scale=2),
            server_default="5.50",
            nullable=False,
        ),
        sa.Column(
            "ssnit_employer_rate",
            sa.Numeric(precision=5, scale=2),
            server_default="13.00",
            nullable=False,
        ),
        sa.Column(
            "ssnit_tier1_rate",
            sa.Numeric(precision=5, scale=2),
            server_default="13.50",
            nullable=False,
        ),
        sa.Column(
            "ssnit_tier2_rate",
            sa.Numeric(precision=5, scale=2),
            server_default="5.00",
            nullable=False,
        ),
        _money("ssnit_cap", nullable=True),
        sa.Column("journal_id", sa.UUID(), nullable=True),
        sa.Column("salaries_expense_account_id", sa.UUID(), nullable=True),
        sa.Column("employer_ssnit_expense_account_id", sa.UUID(), nullable=True),
        sa.Column("paye_payable_account_id", sa.UUID(), nullable=True),
        sa.Column("tier1_payable_account_id", sa.UUID(), nullable=True),
        sa.Column("tier2_payable_account_id", sa.UUID(), nullable=True),
        sa.Column("deductions_payable_account_id", sa.UUID(), nullable=True),
        sa.Column("net_payable_account_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.CheckConstraint(
            "ssnit_employee_rate >= 0 AND ssnit_employee_rate <= 100 "
            "AND ssnit_employer_rate >= 0 AND ssnit_employer_rate <= 100 "
            "AND ssnit_tier1_rate >= 0 AND ssnit_tier1_rate <= 100 "
            "AND ssnit_tier2_rate >= 0 AND ssnit_tier2_rate <= 100",
            name="ck_pay_settings_rates",
        ),
        sa.CheckConstraint(
            "ssnit_tier1_rate + ssnit_tier2_rate "
            "= ssnit_employee_rate + ssnit_employer_rate",
            name="ck_pay_settings_tiers",
        ),
        sa.CheckConstraint(
            "ssnit_cap IS NULL OR ssnit_cap > 0", name="ck_pay_settings_cap"
        ),
        sa.ForeignKeyConstraint(["journal_id"], ["journals.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["salaries_expense_account_id"], ["accounts.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["employer_ssnit_expense_account_id"], ["accounts.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["paye_payable_account_id"], ["accounts.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["tier1_payable_account_id"], ["accounts.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["tier2_payable_account_id"], ["accounts.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["deductions_payable_account_id"], ["accounts.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["net_payable_account_id"], ["accounts.id"], ondelete="SET NULL"
        ),
        *_base_constraints(),
        sa.UniqueConstraint("company_id", name="uq_pay_settings_company"),
    )
    _base_indexes("pay_settings")

    # ── pay_tax_band_sets / pay_tax_bands ─────────────────────────────────
    op.create_table(
        "pay_tax_band_sets",
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("notes", sa.String(length=500), nullable=True),
        *_base_columns(),
        *_base_constraints(),
        sa.UniqueConstraint(
            "company_id", "effective_from", name="uq_pay_tax_band_sets_effective"
        ),
    )
    _base_indexes("pay_tax_band_sets")

    op.create_table(
        "pay_tax_bands",
        sa.Column("band_set_id", sa.UUID(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        _money("width", nullable=True),
        sa.Column("rate", sa.Numeric(precision=5, scale=2), nullable=False),
        *_base_columns(),
        sa.CheckConstraint("width IS NULL OR width > 0", name="ck_pay_tax_bands_width"),
        sa.CheckConstraint("rate >= 0 AND rate <= 100", name="ck_pay_tax_bands_rate"),
        sa.ForeignKeyConstraint(
            ["band_set_id"], ["pay_tax_band_sets.id"], ondelete="CASCADE"
        ),
        *_base_constraints(),
        sa.UniqueConstraint(
            "band_set_id", "sequence", name="uq_pay_tax_bands_sequence"
        ),
    )
    _base_indexes("pay_tax_bands")
    op.create_index(
        op.f("ix_pay_tax_bands_band_set_id"),
        "pay_tax_bands",
        ["band_set_id"],
        unique=False,
    )

    # ── pay_employee_profiles / pay_salary_components ─────────────────────
    op.create_table(
        "pay_employee_profiles",
        sa.Column("employee_id", sa.UUID(), nullable=False),
        _money("basic_salary"),
        sa.Column("tax_id", sa.String(length=32), nullable=True),
        sa.Column("ssnit_number", sa.String(length=32), nullable=True),
        sa.Column(
            "payment_method",
            PAYMENT_METHOD,
            server_default="bank",
            nullable=False,
        ),
        sa.Column("bank_name", sa.String(length=128), nullable=True),
        sa.Column("bank_branch", sa.String(length=128), nullable=True),
        sa.Column("bank_account_number", sa.String(length=64), nullable=True),
        sa.Column("mobile_money_number", sa.String(length=32), nullable=True),
        sa.Column(
            "ssnit_exempt",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "paye_exempt",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "on_payroll",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        *_base_columns(),
        sa.CheckConstraint(
            "basic_salary >= 0", name="ck_pay_employee_profiles_basic_salary"
        ),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="RESTRICT"),
        *_base_constraints(),
        sa.UniqueConstraint("employee_id", name="uq_pay_employee_profiles_employee"),
    )
    _base_indexes("pay_employee_profiles")

    op.create_table(
        "pay_salary_components",
        sa.Column("profile_id", sa.UUID(), nullable=False),
        sa.Column("sequence", sa.Integer(), server_default="0", nullable=False),
        sa.Column("kind", COMPONENT_KIND, nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("amount_type", AMOUNT_TYPE, nullable=False),
        _money("amount"),
        sa.Column(
            "taxable", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "before_tax",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("start_month", sa.Date(), nullable=True),
        sa.Column("end_month", sa.Date(), nullable=True),
        *_base_columns(),
        sa.CheckConstraint("amount >= 0", name="ck_pay_salary_components_amount"),
        sa.CheckConstraint(
            "amount_type = 'fixed' OR amount <= 100",
            name="ck_pay_salary_components_percent",
        ),
        sa.CheckConstraint(
            "start_month IS NULL OR end_month IS NULL OR end_month >= start_month",
            name="ck_pay_salary_components_months",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["pay_employee_profiles.id"], ondelete="CASCADE"
        ),
        *_base_constraints(),
    )
    _base_indexes("pay_salary_components")
    op.create_index(
        op.f("ix_pay_salary_components_profile_id"),
        "pay_salary_components",
        ["profile_id"],
        unique=False,
    )

    # ── pay_runs / pay_payslips ───────────────────────────────────────────
    op.create_table(
        "pay_runs",
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("pay_date", sa.Date(), nullable=False),
        sa.Column("state", RUN_STATE, server_default="draft", nullable=False),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column("rates", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("tax_band_set_id", sa.UUID(), nullable=True),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("computed_by_id", sa.UUID(), nullable=True),
        sa.Column("move_id", sa.UUID(), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("posted_by_id", sa.UUID(), nullable=True),
        sa.Column("payment_move_id", sa.UUID(), nullable=True),
        sa.Column("payment_journal_id", sa.UUID(), nullable=True),
        sa.Column("paid_on", sa.Date(), nullable=True),
        sa.Column("paid_by_id", sa.UUID(), nullable=True),
        *_base_columns(),
        sa.CheckConstraint("pay_date >= period", name="ck_pay_runs_pay_date"),
        sa.CheckConstraint(
            "EXTRACT(DAY FROM period) = 1", name="ck_pay_runs_period_first_day"
        ),
        sa.ForeignKeyConstraint(
            ["tax_band_set_id"], ["pay_tax_band_sets.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["computed_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["move_id"], ["account_moves.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["posted_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["payment_move_id"], ["account_moves.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["payment_journal_id"], ["journals.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["paid_by_id"], ["users.id"], ondelete="SET NULL"),
        *_base_constraints(),
    )
    _base_indexes("pay_runs")
    op.create_index(
        "uq_pay_runs_period",
        "pay_runs",
        ["company_id", "period"],
        unique=True,
        postgresql_where=sa.text("state <> 'cancelled'"),
    )

    op.create_table(
        "pay_payslips",
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("employee_id", sa.UUID(), nullable=False),
        sa.Column("employee_name", sa.String(length=255), nullable=False),
        sa.Column("employee_number", sa.String(length=64), nullable=True),
        sa.Column("department", sa.String(length=255), nullable=True),
        sa.Column("job_title", sa.String(length=255), nullable=True),
        sa.Column("tax_id", sa.String(length=32), nullable=True),
        sa.Column("ssnit_number", sa.String(length=32), nullable=True),
        sa.Column("payment_method", PAYMENT_METHOD, nullable=False),
        sa.Column("bank_name", sa.String(length=128), nullable=True),
        sa.Column("bank_branch", sa.String(length=128), nullable=True),
        sa.Column("bank_account_number", sa.String(length=64), nullable=True),
        sa.Column("mobile_money_number", sa.String(length=32), nullable=True),
        sa.Column("ssnit_exempt", sa.Boolean(), nullable=False),
        sa.Column("paye_exempt", sa.Boolean(), nullable=False),
        _money("basic_salary"),
        _money("total_allowances"),
        _money("taxable_allowances"),
        _money("gross_pay"),
        _money("ssnit_base"),
        _money("employee_ssnit"),
        _money("before_tax_deductions"),
        _money("taxable_income"),
        _money("paye"),
        _money("after_tax_deductions"),
        _money("total_deductions"),
        _money("net_pay"),
        _money("employer_ssnit"),
        _money("tier1"),
        _money("tier2"),
        sa.Column(
            "lines",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "paye_bands",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("emailed_at", sa.DateTime(timezone=True), nullable=True),
        *_base_columns(),
        sa.CheckConstraint("net_pay >= 0", name="ck_pay_payslips_net_pay"),
        sa.ForeignKeyConstraint(["run_id"], ["pay_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="RESTRICT"),
        *_base_constraints(),
        sa.UniqueConstraint(
            "run_id", "employee_id", name="uq_pay_payslips_run_employee"
        ),
    )
    _base_indexes("pay_payslips")
    op.create_index(
        op.f("ix_pay_payslips_run_id"), "pay_payslips", ["run_id"], unique=False
    )
    op.create_index(
        op.f("ix_pay_payslips_employee_id"),
        "pay_payslips",
        ["employee_id"],
        unique=False,
    )

    _seed_existing_companies()


def _seed_existing_companies() -> None:
    """Settings and the 2024 GRA bands for every company already here."""
    op.execute(
        """
        INSERT INTO pay_settings (id, company_id, salaries_expense_account_id)
        SELECT gen_random_uuid(), c.id,
               (SELECT a.id FROM accounts a
                 WHERE a.company_id = c.id AND a.code = '5100'
                 LIMIT 1)
          FROM companies c
        """
    )
    op.execute(
        """
        INSERT INTO pay_tax_band_sets (id, company_id, effective_from, name, notes)
        SELECT gen_random_uuid(), c.id, DATE '2024-01-01',
               'GRA monthly bands 2024',
               'Resident individuals, monthly chargeable income.'
          FROM companies c
        """
    )
    values = ", ".join(
        f"({seq}, {('NULL' if width is None else width)}, {rate})"
        for seq, width, rate in GRA_2024_BANDS
    )
    op.execute(
        f"""
        INSERT INTO pay_tax_bands (id, company_id, band_set_id, sequence, width, rate)
        SELECT gen_random_uuid(), s.company_id, s.id, b.seq, b.width, b.rate
          FROM pay_tax_band_sets s
         CROSS JOIN (VALUES {values}) AS b(seq, width, rate)
        """
    )


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
    bind = op.get_bind()
    for enum in ENUMS:
        postgresql.ENUM(name=enum.name).drop(bind, checkfirst=True)
