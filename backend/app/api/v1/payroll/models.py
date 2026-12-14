"""Payroll — ORM models (tables ``pay_*``).

- ``PaySettings``: one row per company. SSNIT and PAYE switches (a company
  outside Ghana switches them off), the SSNIT rates and optional cap on
  insurable earnings, and where a pay run posts in accounting: the journal
  and seven accounts.
- ``PayTaxBandSet`` + ``PayTaxBand``: a dated table of monthly PAYE bands. A
  run uses the newest set effective on or before its month, so a new GRA
  table is added without losing the old one. A band is a width of income
  ("the next 110.00") at a rate; the last band has no width (the rest).
- ``PayEmployeeProfile`` + ``PaySalaryComponent``: an employee's basic
  monthly salary, tax and SSNIT numbers, how they are paid, exemptions, and
  their allowances and deductions.
- ``PayRun`` + ``PayPayslip``: one run per company per month, draft →
  posted → paid (or cancelled). A payslip is a frozen copy of every figure
  and component line, so a posted run never changes when a profile does.

Depends one way on ``hr`` (employees) and ``accounting`` (journals,
accounts, journal entries); neither imports from here.
"""

import enum
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.db import register_constraint_message
from core.model import BaseModel

APP = "hr_payroll"


class PaymentMethod(str, enum.Enum):
    bank = "bank"
    mobile_money = "mobile_money"
    cash = "cash"


class ComponentKind(str, enum.Enum):
    allowance = "allowance"
    deduction = "deduction"


class AmountType(str, enum.Enum):
    fixed = "fixed"
    percent = "percent"


class RunState(str, enum.Enum):
    draft = "draft"
    posted = "posted"
    paid = "paid"
    cancelled = "cancelled"


def _account_fk() -> Column:
    return Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )


# ── Settings ──────────────────────────────────────────────────────────────────


class PaySettings(Chattered, BaseModel):
    __tablename__ = "pay_settings"
    __chatter_model__ = "pay_settings"

    ssnit_enabled = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    paye_enabled = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    ssnit_employee_rate = Column(
        Numeric(5, 2), nullable=False, default=Decimal("5.50"), server_default="5.50"
    )
    ssnit_employer_rate = Column(
        Numeric(5, 2), nullable=False, default=Decimal("13.00"), server_default="13.00"
    )
    ssnit_tier1_rate = Column(
        Numeric(5, 2), nullable=False, default=Decimal("13.50"), server_default="13.50"
    )
    ssnit_tier2_rate = Column(
        Numeric(5, 2), nullable=False, default=Decimal("5.00"), server_default="5.00"
    )
    #: Monthly cap on insurable earnings; NULL = no cap.
    ssnit_cap = Column(Numeric(12, 2), nullable=True)
    journal_id = Column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="SET NULL"),
        nullable=True,
    )
    salaries_expense_account_id = _account_fk()
    employer_ssnit_expense_account_id = _account_fk()
    paye_payable_account_id = _account_fk()
    tier1_payable_account_id = _account_fk()
    tier2_payable_account_id = _account_fk()
    deductions_payable_account_id = _account_fk()
    net_payable_account_id = _account_fk()

    journal = relationship("Journal", foreign_keys=[journal_id])

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_pay_settings_company"),
        CheckConstraint(
            "ssnit_employee_rate >= 0 AND ssnit_employee_rate <= 100 "
            "AND ssnit_employer_rate >= 0 AND ssnit_employer_rate <= 100 "
            "AND ssnit_tier1_rate >= 0 AND ssnit_tier1_rate <= 100 "
            "AND ssnit_tier2_rate >= 0 AND ssnit_tier2_rate <= 100",
            name="ck_pay_settings_rates",
        ),
        CheckConstraint(
            "ssnit_tier1_rate + ssnit_tier2_rate "
            "= ssnit_employee_rate + ssnit_employer_rate",
            name="ck_pay_settings_tiers",
        ),
        CheckConstraint(
            "ssnit_cap IS NULL OR ssnit_cap > 0", name="ck_pay_settings_cap"
        ),
    )

    @property
    def title(self) -> str:
        return "Payroll settings"


register_chatter_model(
    PaySettings, app_name=APP, title_field="title", label="Payroll settings"
)


# ── PAYE bands ────────────────────────────────────────────────────────────────


class PayTaxBandSet(Chattered, BaseModel):
    __tablename__ = "pay_tax_band_sets"
    __chatter_model__ = "pay_tax_band_sets"

    effective_from = Column(Date, nullable=False)
    name = Column(String(100), nullable=False)
    notes = Column(String(500), nullable=True)

    bands = relationship(
        "PayTaxBand",
        back_populates="band_set",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="PayTaxBand.sequence",
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "effective_from", name="uq_pay_tax_band_sets_effective"
        ),
    )

    @property
    def title(self) -> str:
        return self.name


register_chatter_model(
    PayTaxBandSet, app_name=APP, title_field="title", label="PAYE tax bands"
)


class PayTaxBand(BaseModel):
    __tablename__ = "pay_tax_bands"

    band_set_id = Column(
        UUID(as_uuid=True),
        ForeignKey("pay_tax_band_sets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sequence = Column(Integer, nullable=False)
    #: The slice of monthly taxable income; NULL = everything above (last band).
    width = Column(Numeric(12, 2), nullable=True)
    rate = Column(Numeric(5, 2), nullable=False)

    band_set = relationship("PayTaxBandSet", back_populates="bands")

    __table_args__ = (
        UniqueConstraint("band_set_id", "sequence", name="uq_pay_tax_bands_sequence"),
        CheckConstraint("width IS NULL OR width > 0", name="ck_pay_tax_bands_width"),
        CheckConstraint("rate >= 0 AND rate <= 100", name="ck_pay_tax_bands_rate"),
    )


# ── Pay profiles ──────────────────────────────────────────────────────────────


class PayEmployeeProfile(Chattered, BaseModel):
    __tablename__ = "pay_employee_profiles"
    __chatter_model__ = "pay_employee_profiles"

    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="RESTRICT"),
        nullable=False,
    )
    basic_salary = Column(Numeric(12, 2), nullable=False)
    #: TIN or Ghana Card number.
    tax_id = Column(String(32), nullable=True)
    ssnit_number = Column(String(32), nullable=True)
    payment_method = Column(
        Enum(PaymentMethod, name="pay_payment_method", native_enum=True),
        nullable=False,
        default=PaymentMethod.bank,
        server_default=PaymentMethod.bank.value,
    )
    bank_name = Column(String(128), nullable=True)
    bank_branch = Column(String(128), nullable=True)
    bank_account_number = Column(String(64), nullable=True)
    mobile_money_number = Column(String(32), nullable=True)
    ssnit_exempt = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    paye_exempt = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    on_payroll = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    employee = relationship("Employee", lazy="joined")
    components = relationship(
        "PaySalaryComponent",
        back_populates="profile",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="PaySalaryComponent.sequence",
    )

    __table_args__ = (
        UniqueConstraint("employee_id", name="uq_pay_employee_profiles_employee"),
        CheckConstraint(
            "basic_salary >= 0", name="ck_pay_employee_profiles_basic_salary"
        ),
    )

    @property
    def title(self) -> str:
        emp = self.employee
        if emp is None:
            return "Pay profile"
        return f"{emp.first_name} {emp.last_name}".strip()


register_chatter_model(
    PayEmployeeProfile, app_name=APP, title_field="title", label="Pay profile"
)


class PaySalaryComponent(BaseModel):
    __tablename__ = "pay_salary_components"

    profile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("pay_employee_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sequence = Column(Integer, nullable=False, default=0, server_default="0")
    kind = Column(
        Enum(ComponentKind, name="pay_component_kind", native_enum=True),
        nullable=False,
    )
    name = Column(String(64), nullable=False)
    amount_type = Column(
        Enum(AmountType, name="pay_amount_type", native_enum=True), nullable=False
    )
    #: A fixed amount in cedis, or a percentage of basic salary.
    amount = Column(Numeric(12, 2), nullable=False)
    #: Allowances: counted in taxable income.
    taxable = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    #: Deductions: taken before PAYE (lowers taxable income).
    before_tax = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    #: First and last month it applies (the 1st of the month); NULL = open.
    start_month = Column(Date, nullable=True)
    end_month = Column(Date, nullable=True)

    profile = relationship("PayEmployeeProfile", back_populates="components")

    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_pay_salary_components_amount"),
        CheckConstraint(
            "amount_type = 'fixed' OR amount <= 100",
            name="ck_pay_salary_components_percent",
        ),
        CheckConstraint(
            "start_month IS NULL OR end_month IS NULL OR end_month >= start_month",
            name="ck_pay_salary_components_months",
        ),
    )


# ── Pay runs ──────────────────────────────────────────────────────────────────


class PayRun(Chattered, BaseModel):
    __tablename__ = "pay_runs"
    __chatter_model__ = "pay_runs"

    #: The month paid, as its first day.
    period = Column(Date, nullable=False)
    pay_date = Column(Date, nullable=False)
    state = Column(
        Enum(RunState, name="pay_run_state", native_enum=True),
        nullable=False,
        default=RunState.draft,
        server_default=RunState.draft.value,
    )
    notes = Column(String(500), nullable=True)
    #: The rates and switches the payslips were computed with.
    rates = Column(JSONB(none_as_null=True), nullable=True)
    tax_band_set_id = Column(
        UUID(as_uuid=True),
        ForeignKey("pay_tax_band_sets.id", ondelete="SET NULL"),
        nullable=True,
    )
    computed_at = Column(DateTime(timezone=True), nullable=True)
    computed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )
    posted_at = Column(DateTime(timezone=True), nullable=True)
    posted_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    payment_move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )
    payment_journal_id = Column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="SET NULL"),
        nullable=True,
    )
    paid_on = Column(Date, nullable=True)
    paid_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    tax_band_set = relationship("PayTaxBandSet")
    move = relationship("AccountMove", foreign_keys=[move_id])
    payment_move = relationship("AccountMove", foreign_keys=[payment_move_id])
    payment_journal = relationship("Journal", foreign_keys=[payment_journal_id])
    computed_by = relationship("User", foreign_keys=[computed_by_id])
    posted_by = relationship("User", foreign_keys=[posted_by_id])
    paid_by = relationship("User", foreign_keys=[paid_by_id])
    payslips = relationship(
        "PayPayslip",
        back_populates="run",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        # One live run per month; a cancelled one frees the month.
        Index(
            "uq_pay_runs_period",
            "company_id",
            "period",
            unique=True,
            postgresql_where=text("state <> 'cancelled'"),
        ),
        CheckConstraint("pay_date >= period", name="ck_pay_runs_pay_date"),
        CheckConstraint(
            "EXTRACT(DAY FROM period) = 1", name="ck_pay_runs_period_first_day"
        ),
    )

    @property
    def title(self) -> str:
        return f"Payroll {self.period:%B %Y}" if self.period else "Pay run"


register_chatter_model(PayRun, app_name=APP, title_field="title", label="Pay run")


class PayPayslip(BaseModel):
    """One employee's pay in a run: a frozen copy of who they were, how they
    are paid, every figure and every component line."""

    __tablename__ = "pay_payslips"

    run_id = Column(
        UUID(as_uuid=True),
        ForeignKey("pay_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    employee_id = Column(
        UUID(as_uuid=True),
        ForeignKey("employees.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    employee_name = Column(String(255), nullable=False)
    employee_number = Column(String(64), nullable=True)
    department = Column(String(255), nullable=True)
    job_title = Column(String(255), nullable=True)
    tax_id = Column(String(32), nullable=True)
    ssnit_number = Column(String(32), nullable=True)
    payment_method = Column(
        Enum(PaymentMethod, name="pay_payment_method", native_enum=True),
        nullable=False,
    )
    bank_name = Column(String(128), nullable=True)
    bank_branch = Column(String(128), nullable=True)
    bank_account_number = Column(String(64), nullable=True)
    mobile_money_number = Column(String(32), nullable=True)
    ssnit_exempt = Column(Boolean, nullable=False, default=False)
    paye_exempt = Column(Boolean, nullable=False, default=False)

    basic_salary = Column(Numeric(12, 2), nullable=False)
    total_allowances = Column(Numeric(12, 2), nullable=False)
    taxable_allowances = Column(Numeric(12, 2), nullable=False)
    gross_pay = Column(Numeric(12, 2), nullable=False)
    ssnit_base = Column(Numeric(12, 2), nullable=False)
    employee_ssnit = Column(Numeric(12, 2), nullable=False)
    before_tax_deductions = Column(Numeric(12, 2), nullable=False)
    taxable_income = Column(Numeric(12, 2), nullable=False)
    paye = Column(Numeric(12, 2), nullable=False)
    after_tax_deductions = Column(Numeric(12, 2), nullable=False)
    total_deductions = Column(Numeric(12, 2), nullable=False)
    net_pay = Column(Numeric(12, 2), nullable=False)
    employer_ssnit = Column(Numeric(12, 2), nullable=False)
    tier1 = Column(Numeric(12, 2), nullable=False)
    tier2 = Column(Numeric(12, 2), nullable=False)
    #: Each component as counted: kind, name, amount type, rate, amount, flags.
    lines = Column(JSONB, nullable=False, default=list, server_default="[]")
    #: PAYE band by band: rate, income in the band, tax.
    paye_bands = Column(JSONB, nullable=False, default=list, server_default="[]")
    #: When the payslip was emailed to the employee; set once.
    emailed_at = Column(DateTime(timezone=True), nullable=True)

    run = relationship("PayRun", back_populates="payslips")

    __table_args__ = (
        UniqueConstraint("run_id", "employee_id", name="uq_pay_payslips_run_employee"),
        CheckConstraint("net_pay >= 0", name="ck_pay_payslips_net_pay"),
    )


# Records other modules' rows point at can't be deleted: say why.
register_constraint_message(
    "pay_employee_profiles_employee_id_fkey",
    "This employee has a pay profile in Payroll and can't be deleted. "
    "Take them off the payroll instead.",
)
register_constraint_message(
    "pay_payslips_employee_id_fkey",
    "This employee has payslips in Payroll and can't be deleted.",
)
register_constraint_message(
    "uq_pay_employee_profiles_employee",
    "This employee already has a pay profile.",
)
register_constraint_message(
    "uq_pay_runs_period", "There is already a pay run for that month."
)
register_constraint_message(
    "uq_pay_tax_band_sets_effective",
    "There is already a set of tax bands effective from that date.",
)
register_constraint_message(
    "ck_pay_settings_tiers",
    "Tier 1 and Tier 2 rates must add up to the employee and employer rates.",
)
