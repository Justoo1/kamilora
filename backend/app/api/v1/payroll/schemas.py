"""Payroll — request and response schemas (the API contract).

Text is trimmed and whitespace-only is empty; lengths match the columns
(CB-10). Money in requests is a Decimal of at most 2 decimal places, never
negative and never above what the column holds (CB-06/07/09: refused, not
rounded); rates are percentages 0–100 with at most 2 decimal places. Money
in responses is a float already rounded to 2 places. Months are dates: the
service keeps the first of the month.
"""

import datetime as dt
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from core.validators import MAX_MONEY, FieldValueError, clean_text

from .models import AmountType, ComponentKind, PaymentMethod, RunState

Money = Annotated[Decimal, Field(ge=0, le=MAX_MONEY, decimal_places=2)]
Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)]


def _clean(value):
    return clean_text(value) if isinstance(value, str) else value


def first_of_month(value: dt.date | None) -> dt.date | None:
    return value.replace(day=1) if value is not None else None


class Ref(BaseModel):
    id: UUID
    name: str


class AccountRef(BaseModel):
    id: UUID
    code: str
    name: str


class BulkIds(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class BulkDeleteFailure(BaseModel):
    id: UUID
    label: str
    reason: str


class BulkDeleteResult(BaseModel):
    deleted: int
    failed: list[BulkDeleteFailure] = Field(default_factory=list)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)

    _clean_reason = field_validator("reason", mode="before")(_clean)


# ── Settings ──────────────────────────────────────────────────────────────────

#: Settings field → label, for messages and the audit trail.
ACCOUNT_FIELDS: dict[str, str] = {
    "salaries_expense_account_id": "Salaries expense account",
    "employer_ssnit_expense_account_id": "Employer SSNIT expense account",
    "paye_payable_account_id": "PAYE payable account",
    "tier1_payable_account_id": "SSNIT Tier 1 payable account",
    "tier2_payable_account_id": "SSNIT Tier 2 payable account",
    "deductions_payable_account_id": "Other deductions payable account",
    "net_payable_account_id": "Net salaries payable account",
}


class SettingsOut(BaseModel):
    #: The settings row, for its audit trail.
    id: UUID
    ssnit_enabled: bool
    paye_enabled: bool
    ssnit_employee_rate: float
    ssnit_employer_rate: float
    ssnit_tier1_rate: float
    ssnit_tier2_rate: float
    ssnit_cap: float | None
    journal: Ref | None = None
    salaries_expense_account: AccountRef | None = None
    employer_ssnit_expense_account: AccountRef | None = None
    paye_payable_account: AccountRef | None = None
    tier1_payable_account: AccountRef | None = None
    tier2_payable_account: AccountRef | None = None
    deductions_payable_account: AccountRef | None = None
    net_payable_account: AccountRef | None = None
    #: Labels of the accounts (and the journal) not set yet.
    missing: list[str] = Field(default_factory=list)


class SettingsIn(BaseModel):
    ssnit_enabled: bool
    paye_enabled: bool
    ssnit_employee_rate: Percent
    ssnit_employer_rate: Percent
    ssnit_tier1_rate: Percent
    ssnit_tier2_rate: Percent
    ssnit_cap: Money | None = None
    journal_id: UUID | None = None
    salaries_expense_account_id: UUID | None = None
    employer_ssnit_expense_account_id: UUID | None = None
    paye_payable_account_id: UUID | None = None
    tier1_payable_account_id: UUID | None = None
    tier2_payable_account_id: UUID | None = None
    deductions_payable_account_id: UUID | None = None
    net_payable_account_id: UUID | None = None

    @model_validator(mode="after")
    def _rules(self):
        if self.ssnit_cap is not None and self.ssnit_cap <= 0:
            raise FieldValueError(
                "ssnit_cap",
                "Monthly cap must be greater than zero, or left blank for no cap.",
            )
        if (
            self.ssnit_tier1_rate + self.ssnit_tier2_rate
            != self.ssnit_employee_rate + self.ssnit_employer_rate
        ):
            raise FieldValueError(
                "ssnit_tier2_rate",
                "Tier 1 and Tier 2 rates must add up to the employee and employer "
                "rates together "
                f"({self.ssnit_employee_rate + self.ssnit_employer_rate}%).",
            )
        return self


class AccountOption(BaseModel):
    id: UUID
    code: str
    name: str
    type: str


class JournalOption(BaseModel):
    id: UUID
    code: str
    name: str
    type: str


class Options(BaseModel):
    accounts: list[AccountOption]
    journals: list[JournalOption]
    #: Journals a run can be paid from (bank and cash).
    payment_journals: list[JournalOption]


# ── PAYE bands ────────────────────────────────────────────────────────────────


class BandIn(BaseModel):
    #: The slice of monthly income; None on the last band (the rest).
    width: Money | None = None
    rate: Percent


class BandSetIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    effective_from: dt.date
    notes: str | None = Field(None, max_length=500)
    bands: list[BandIn] = Field(min_length=1, max_length=30)

    _clean_text = field_validator("name", "notes", mode="before")(_clean)

    @model_validator(mode="after")
    def _bands(self):
        last = len(self.bands) - 1
        for index, band in enumerate(self.bands):
            if index < last:
                if band.width is None:
                    raise FieldValueError(
                        f"bands.{index}.width",
                        f"Band {index + 1}: only the last band is open-ended. "
                        "Enter the amount of income in this band.",
                    )
                if band.width <= 0:
                    raise FieldValueError(
                        f"bands.{index}.width",
                        f"Band {index + 1}: the amount must be greater than zero.",
                    )
            elif band.width is not None:
                raise FieldValueError(
                    f"bands.{index}.width",
                    "The last band covers the rest of the income: leave its amount "
                    "blank.",
                )
        return self


class BandOut(BaseModel):
    sequence: int
    width: float | None
    rate: float
    #: Where the band starts and ends in monthly taxable income (None = no end).
    lower: float
    upper: float | None


class BandSetOut(BaseModel):
    id: UUID
    name: str
    effective_from: dt.date
    notes: str | None
    bands: list[BandOut]
    #: Pay runs whose payslips were computed with it.
    runs: int = 0
    #: The set a run for this month would use.
    is_current: bool = False


# ── Pay profiles ──────────────────────────────────────────────────────────────


class ComponentIn(BaseModel):
    kind: ComponentKind
    name: str = Field(min_length=1, max_length=64)
    amount_type: AmountType
    amount: Money
    taxable: bool = True
    before_tax: bool = False
    start_month: dt.date | None = None
    end_month: dt.date | None = None

    _clean_name = field_validator("name", mode="before")(_clean)
    _months = field_validator("start_month", "end_month", mode="after")(first_of_month)

    @model_validator(mode="after")
    def _rules(self):
        if self.amount_type == AmountType.percent and self.amount > 100:
            raise FieldValueError(
                "amount", "A percentage of basic salary must be 100 or less."
            )
        if (
            self.start_month is not None
            and self.end_month is not None
            and self.end_month < self.start_month
        ):
            raise FieldValueError(
                "end_month", "End month must be on or after Start month."
            )
        return self


class ComponentOut(BaseModel):
    id: UUID
    kind: ComponentKind
    name: str
    amount_type: AmountType
    amount: float
    taxable: bool
    before_tax: bool
    start_month: dt.date | None
    end_month: dt.date | None


class _ProfileFields(BaseModel):
    basic_salary: Money
    tax_id: str | None = Field(None, max_length=32)
    ssnit_number: str | None = Field(None, max_length=32)
    payment_method: PaymentMethod = PaymentMethod.bank
    bank_name: str | None = Field(None, max_length=128)
    bank_branch: str | None = Field(None, max_length=128)
    bank_account_number: str | None = Field(None, max_length=64)
    mobile_money_number: str | None = Field(None, max_length=32)
    ssnit_exempt: bool = False
    paye_exempt: bool = False
    on_payroll: bool = True
    components: list[ComponentIn] = Field(default_factory=list, max_length=50)

    _clean_text = field_validator(
        "tax_id",
        "ssnit_number",
        "bank_name",
        "bank_branch",
        "bank_account_number",
        "mobile_money_number",
        mode="before",
    )(_clean)

    def payment_problems(self) -> dict[str, str]:
        """The payment details the method needs and the form lacks, every one
        of them (the service refuses them together, CB-18)."""
        problems: dict[str, str] = {}
        if self.payment_method == PaymentMethod.bank:
            if not self.bank_name:
                problems["bank_name"] = "Bank is required for payment by bank."
            if not self.bank_account_number:
                problems["bank_account_number"] = (
                    "Account number is required for payment by bank."
                )
        elif self.payment_method == PaymentMethod.mobile_money:
            if not self.mobile_money_number:
                problems["mobile_money_number"] = (
                    "Mobile money number is required for payment by mobile money."
                )
        return problems


class ProfileCreate(_ProfileFields):
    employee_id: UUID


class ProfileUpdate(_ProfileFields):
    """A full replace of the profile and its components."""


class ProfileOut(BaseModel):
    id: UUID
    employee: Ref
    employee_number: str | None
    department: str | None
    job_title: str | None
    employee_active: bool
    basic_salary: float
    tax_id: str | None
    ssnit_number: str | None
    payment_method: PaymentMethod
    bank_name: str | None
    bank_branch: str | None
    bank_account_number: str | None
    mobile_money_number: str | None
    ssnit_exempt: bool
    paye_exempt: bool
    on_payroll: bool
    components: list[ComponentOut]
    created_at: dt.datetime | None = None
    updated_at: dt.datetime | None = None


class ProfileListItem(BaseModel):
    id: UUID
    employee: Ref
    employee_number: str | None
    department: str | None
    employee_active: bool
    basic_salary: float
    payment_method: PaymentMethod
    on_payroll: bool
    ssnit_exempt: bool
    paye_exempt: bool
    allowances: int
    deductions: int


class EmployeeOption(BaseModel):
    id: UUID
    name: str
    employee_number: str | None
    department: str | None


# ── Pay runs ──────────────────────────────────────────────────────────────────


class RunCreate(BaseModel):
    #: Any day of the month paid; kept as the 1st.
    period: dt.date
    pay_date: dt.date
    notes: str | None = Field(None, max_length=500)

    _clean_notes = field_validator("notes", mode="before")(_clean)
    _period = field_validator("period", mode="after")(first_of_month)

    @model_validator(mode="after")
    def _dates(self):
        if self.pay_date < self.period:
            raise FieldValueError(
                "pay_date",
                "Pay date must be on or after the first day of the month paid.",
            )
        return self


class RunUpdate(BaseModel):
    pay_date: dt.date | None = None
    notes: str | None = Field(None, max_length=500)

    _clean_notes = field_validator("notes", mode="before")(_clean)


class MarkPaid(BaseModel):
    paid_on: dt.date
    journal_id: UUID


class RunTotals(BaseModel):
    employees: int = 0
    basic: float = 0
    allowances: float = 0
    gross: float = 0
    employee_ssnit: float = 0
    before_tax_deductions: float = 0
    taxable_income: float = 0
    paye: float = 0
    after_tax_deductions: float = 0
    net: float = 0
    employer_ssnit: float = 0
    tier1: float = 0
    tier2: float = 0


class RunListItem(BaseModel):
    id: UUID
    title: str
    period: dt.date
    pay_date: dt.date
    state: RunState
    employees: int
    gross: float
    net: float
    posted_at: dt.datetime | None
    paid_on: dt.date | None
    currency: str = "GHS"


class PayslipRow(BaseModel):
    id: UUID
    employee: Ref
    employee_number: str | None
    department: str | None
    payment_method: PaymentMethod
    basic_salary: float
    total_allowances: float
    gross_pay: float
    employee_ssnit: float
    paye: float
    other_deductions: float
    net_pay: float
    employer_ssnit: float
    emailed_at: dt.datetime | None
    #: Has a work or personal email address to send the payslip to.
    has_email: bool


class MoveRef(BaseModel):
    id: UUID
    name: str
    date: dt.date


class RunOut(BaseModel):
    id: UUID
    title: str
    period: dt.date
    pay_date: dt.date
    state: RunState
    notes: str | None
    computed_at: dt.datetime | None
    computed_by: Ref | None
    posted_at: dt.datetime | None
    posted_by: Ref | None
    paid_on: dt.date | None
    paid_by: Ref | None
    payment_journal: Ref | None
    move: MoveRef | None
    payment_move: MoveRef | None
    tax_band_set: Ref | None
    rates: dict | None
    totals: RunTotals
    payslips: list[PayslipRow]
    #: What stops posting; empty = can post (drafts only).
    post_problems: list[str] = Field(default_factory=list)
    emails_enabled: bool = False
    currency: str = "GHS"


class EmailResult(BaseModel):
    queued: int
    no_address: int


class PayslipLine(BaseModel):
    kind: ComponentKind
    name: str
    amount_type: AmountType
    rate: float | None
    amount: float
    taxable: bool
    before_tax: bool


class PayslipBand(BaseModel):
    rate: float
    amount: float
    tax: float


class PayslipOut(BaseModel):
    id: UUID
    run: Ref
    run_state: RunState
    period: dt.date
    pay_date: dt.date
    employee: Ref
    employee_number: str | None
    department: str | None
    job_title: str | None
    tax_id: str | None
    ssnit_number: str | None
    payment_method: PaymentMethod
    bank_name: str | None
    bank_branch: str | None
    bank_account_number: str | None
    mobile_money_number: str | None
    ssnit_exempt: bool
    paye_exempt: bool
    basic_salary: float
    total_allowances: float
    taxable_allowances: float
    gross_pay: float
    ssnit_base: float
    employee_ssnit: float
    before_tax_deductions: float
    taxable_income: float
    paye: float
    after_tax_deductions: float
    total_deductions: float
    net_pay: float
    employer_ssnit: float
    tier1: float
    tier2: float
    lines: list[PayslipLine]
    paye_bands: list[PayslipBand]
    emailed_at: dt.datetime | None
    rates: dict | None
    currency: str = "GHS"
