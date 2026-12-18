"""Fees — request and response schemas (the API contract).

Text is trimmed and whitespace-only is empty; lengths match the columns
(CB-10). Money in requests is a Decimal with at most 2 decimal places,
never negative and never above the column's maximum (CB-06/07/09: refused,
not rounded); money in responses is a float already rounded to 2 dp.
Rules that need the database (a journal not offered for payments, more than
the student owes, a bill already paid) are the service's.
"""

import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from core.validators import MAX_MONEY, FieldValueError, clean_text

from .models import BillKind, DiscountKind, ReceiptStatus, ReminderKind

Money = Annotated[Decimal, Field(ge=0, le=MAX_MONEY, decimal_places=2)]
PositiveMoney = Annotated[Decimal, Field(gt=0, le=MAX_MONEY, decimal_places=2)]
Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)]

#: How a bill reads in lists: its fees state, and for a posted bill whether
#: its invoice is paid.
BILL_STATES = ("draft", "unpaid", "partly_paid", "paid", "cancelled")


def _clean(value):
    return clean_text(value) if isinstance(value, str) else value


class Ref(BaseModel):
    id: UUID
    name: str


class StudentRef(BaseModel):
    id: UUID
    student_number: str
    full_name: str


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


class EmailResult(BaseModel):
    queued: int
    no_address: int = 0


# ── Options (accounting records configuration picks from) ────────────────────


class JournalOption(BaseModel):
    id: UUID
    name: str
    code: str
    type: str


class AccountOption(BaseModel):
    id: UUID
    code: str
    name: str


# ── Fee items ─────────────────────────────────────────────────────────────────


class FeeItemOut(BaseModel):
    id: UUID
    name: str
    income_account: AccountOption
    description: str | None
    is_active: bool
    #: Structure lines, optional-item choices, discounts and bill lines using
    #: it (a used item can't be deleted).
    usage_count: int = 0


class FeeItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    income_account_id: UUID
    description: str | None = Field(None, max_length=255)
    is_active: bool = True

    _clean_text = field_validator("name", "description", mode="before")(_clean)


class FeeItemPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    income_account_id: UUID | None = None
    description: str | None = Field(None, max_length=255)
    is_active: bool | None = None

    _clean_text = field_validator("name", "description", mode="before")(_clean)


# ── Settings ──────────────────────────────────────────────────────────────────


class EmailSwitches(BaseModel):
    """Whether each fees email kind is on (Settings → Technical → Email
    Configuration), so the settings page can say so."""

    bills: bool
    receipts: bool
    reminders: bool


class SettingsOut(BaseModel):
    sales_journal: JournalOption | None
    payment_journals: list[JournalOption]
    due_days: int
    reminders_enabled: bool
    reminder_first_after_days: int
    reminder_repeat_days: int
    reminder_max_count: int
    currency: str
    emails: EmailSwitches


class SettingsIn(BaseModel):
    sales_journal_id: UUID | None = None
    payment_journal_ids: list[UUID] = Field(default_factory=list, max_length=50)
    due_days: int = Field(14, ge=0, le=365)
    reminders_enabled: bool = False
    reminder_first_after_days: int = Field(7, ge=0, le=365)
    reminder_repeat_days: int = Field(14, ge=1, le=365)
    reminder_max_count: int = Field(3, ge=1, le=20)


# ── Fee structures ────────────────────────────────────────────────────────────


class StructureLineIn(BaseModel):
    fee_item_id: UUID
    amount: PositiveMoney
    #: Blank: every term of the year.
    term_id: UUID | None = None
    new_students_only: bool = False
    is_optional: bool = False


class StructureIn(BaseModel):
    academic_year_id: UUID
    grade_level_id: UUID
    programme_id: UUID | None = None
    notes: str | None = Field(None, max_length=255)
    lines: list[StructureLineIn] = Field(default_factory=list, max_length=100)

    _clean_notes = field_validator("notes", mode="before")(_clean)


class StructureLineOut(BaseModel):
    id: UUID
    fee_item: Ref
    amount: float
    term: Ref | None
    new_students_only: bool
    is_optional: bool


class StructureListItem(BaseModel):
    id: UUID
    title: str
    academic_year: Ref
    grade_level: Ref
    programme: Ref | None
    notes: str | None
    line_count: int
    #: What a student billed every term pays (lines for every term, not
    #: optional, not new-students-only).
    base_per_term: float


class StructureOut(StructureListItem):
    lines: list[StructureLineOut]


class StructureCopyIn(BaseModel):
    academic_year_id: UUID


class YearCopyIn(BaseModel):
    """Copy every fee structure of one academic year to another."""

    from_year_id: UUID
    to_year_id: UUID


class YearCopyItem(BaseModel):
    structure_id: UUID
    name: str
    lines: int
    total: float
    status: Literal["copy", "exists", "skip"]
    reason: str | None = None


class YearCopyPreview(BaseModel):
    from_year: str
    to_year: str
    structures: list[YearCopyItem] = []


class YearCopyDone(BaseModel):
    structure_id: UUID
    name: str


class YearCopySkipped(BaseModel):
    name: str
    reason: str


class YearCopyResult(BaseModel):
    copied: list[YearCopyDone] = []
    skipped: list[YearCopySkipped] = []


# ── A student's optional items and discounts ──────────────────────────────────


class StudentOptionsOut(BaseModel):
    academic_year: Ref
    items: list[Ref]
    #: Active items that are optional on some structure line: what can be
    #: opted into.
    available: list[Ref]


class StudentOptionsIn(BaseModel):
    academic_year_id: UUID
    fee_item_ids: list[UUID] = Field(default_factory=list, max_length=50)


class DiscountOut(BaseModel):
    id: UUID
    student_id: UUID
    name: str
    kind: DiscountKind
    value: float
    fee_item: Ref | None
    academic_year: Ref | None
    is_active: bool


def _check_discount_value(kind: DiscountKind | None, value: Decimal | None):
    if kind == DiscountKind.percent and value is not None and value > 100:
        raise FieldValueError("value", "A percent discount can be at most 100.")


class DiscountIn(BaseModel):
    student_id: UUID
    name: str = Field(min_length=1, max_length=100)
    kind: DiscountKind
    value: PositiveMoney
    #: Blank: the whole bill.
    fee_item_id: UUID | None = None
    #: Blank: every year until removed.
    academic_year_id: UUID | None = None
    is_active: bool = True

    _clean_name = field_validator("name", mode="before")(_clean)

    @model_validator(mode="after")
    def _value(self):
        _check_discount_value(self.kind, self.value)
        return self


class DiscountPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    kind: DiscountKind | None = None
    value: PositiveMoney | None = None
    fee_item_id: UUID | None = None
    academic_year_id: UUID | None = None
    is_active: bool | None = None

    _clean_name = field_validator("name", mode="before")(_clean)


# ── Billing a term ────────────────────────────────────────────────────────────


class BillingRunIn(BaseModel):
    term_id: UUID
    #: Only these grade levels / classes (blank: every class of the year).
    grade_level_ids: list[UUID] = Field(default_factory=list, max_length=200)
    class_ids: list[UUID] = Field(default_factory=list, max_length=500)
    #: Default: the term's first day plus the settings' days, not before today.
    due_date: dt.date | None = None
    leave_as_drafts: bool = False
    #: On confirm: only these students (the ones the preview listed).
    student_ids: list[UUID] | None = Field(None, max_length=5000)


class PreviewLine(BaseModel):
    fee_item: Ref
    description: str
    #: The structure's amount.
    amount: float
    #: After fixed discounts: the invoice line's unit price.
    price_unit: float
    #: The invoice line's discount (percent).
    discount_percent: float
    fixed_discount: float
    net: float


class PreviewStudent(BaseModel):
    student: StudentRef
    school_class: Ref
    guardian: Ref
    new_student: bool
    lines: list[PreviewLine]
    total: float


class PreviewSkipped(BaseModel):
    student: StudentRef
    school_class: Ref | None = None
    #: no_guardian, guardian_archived, already_billed, no_structure,
    #: nothing_to_bill, not_selected
    reason: str
    message: str


class BillingPreview(BaseModel):
    term: Ref
    academic_year: Ref
    bill_date: dt.date
    due_date: dt.date
    currency: str
    students: list[PreviewStudent]
    skipped: list[PreviewSkipped]
    total: float


class BillingFailure(BaseModel):
    student: StudentRef
    message: str


class BillingResult(BaseModel):
    created: int
    posted: int
    total: float
    bill_ids: list[UUID]
    skipped: list[PreviewSkipped]
    failed: list[BillingFailure]


# ── Bills ─────────────────────────────────────────────────────────────────────


class BillListItem(BaseModel):
    id: UUID
    #: The invoice number, or "Draft" before posting.
    number: str
    kind: BillKind
    #: draft, unpaid, partly_paid, paid, cancelled
    state: str
    student: StudentRef
    school_class: Ref | None
    term: Ref | None
    academic_year: Ref | None
    guardian: Ref
    invoice_id: UUID
    date: dt.date
    due_date: dt.date | None
    currency: str
    total: float
    paid: float
    balance: float
    overdue: bool
    emailed_at: dt.datetime | None


class BillLineOut(BaseModel):
    id: UUID
    #: The fee item the line is for, as far as can be told (fees edits keep
    #: it; a line edited in accounting may have none).
    fee_item_id: UUID | None
    description: str
    account: AccountOption | None
    price_unit: float
    discount: float
    subtotal: float


class BillPaymentOut(BaseModel):
    payment_id: UUID
    number: str | None
    receipt_id: UUID | None
    receipt_number: str | None
    date: dt.date
    amount: float
    journal: str | None
    state: str


class BillOut(BillListItem):
    lines: list[BillLineOut]
    payments: list[BillPaymentOut]
    cancel_reason: str | None
    cancelled_at: dt.datetime | None
    created_by: str | None
    created_at: dt.datetime | None


class ExtraBillLineIn(BaseModel):
    fee_item_id: UUID
    #: Blank: the item's name.
    description: str | None = Field(None, max_length=255)
    amount: PositiveMoney

    _clean_description = field_validator("description", mode="before")(_clean)


class ExtraBillIn(BaseModel):
    student_id: UUID
    #: Optional: the term the charge belongs to.
    term_id: UUID | None = None
    #: Default: today.
    date: dt.date | None = None
    due_date: dt.date | None = None
    lines: list[ExtraBillLineIn] = Field(min_length=1, max_length=50)
    leave_as_draft: bool = False


class BillLineIn(BaseModel):
    fee_item_id: UUID
    description: str | None = Field(None, max_length=255)
    price_unit: Money
    discount: Percent = Decimal("0")

    _clean_description = field_validator("description", mode="before")(_clean)


class BillLinesIn(BaseModel):
    lines: list[BillLineIn] = Field(min_length=1, max_length=50)
    due_date: dt.date | None = None


# ── Payments and receipts ─────────────────────────────────────────────────────


class PaymentIn(BaseModel):
    student_id: UUID
    date: dt.date
    journal_id: UUID
    amount: PositiveMoney
    reference: str | None = Field(None, max_length=100)
    payer_name: str | None = Field(None, max_length=120)
    #: Pay these bills (oldest due first); blank: the student's open bills,
    #: oldest due first.
    bill_ids: list[UUID] = Field(default_factory=list, max_length=100)

    _clean_text = field_validator("reference", "payer_name", mode="before")(_clean)


class AllocationOut(BaseModel):
    id: UUID
    bill_id: UUID
    bill_number: str
    term: Ref | None
    amount: float
    payment_id: UUID
    payment_number: str | None
    #: posted, or cancelled (voided, or cancelled in accounting).
    payment_state: str


class ReceiptListItem(BaseModel):
    id: UUID
    number: str
    date: dt.date
    student: StudentRef
    journal: Ref
    amount: float
    currency: str
    reference: str | None
    payer_name: str | None
    status: ReceiptStatus
    emailed_at: dt.datetime | None
    #: Paid online: the gateway payment it came from.
    online_transaction_id: UUID | None = None


class ReceiptOut(ReceiptListItem):
    allocations: list[AllocationOut]
    void_reason: str | None
    voided_at: dt.datetime | None
    voided_by: str | None
    created_by: str | None
    created_at: dt.datetime | None
    #: What the student owes now, after every receipt.
    student_balance: float


# ── A student's fees ──────────────────────────────────────────────────────────


class GuardianRef(BaseModel):
    id: UUID
    name: str
    email: str | None
    is_primary: bool


class StudentFeesListItem(BaseModel):
    id: UUID
    student_number: str
    full_name: str
    status: str
    school_class: Ref | None
    guardian: Ref | None
    billed: float
    paid: float
    balance: float
    overdue: float


class StudentFeesOut(BaseModel):
    student: StudentRef
    status: str
    school_class: Ref | None
    academic_year: Ref | None
    guardians: list[GuardianRef]
    currency: str
    billed: float
    paid: float
    balance: float
    overdue: float
    bills: list[BillListItem]
    receipts: list[ReceiptListItem]
    discounts: list[DiscountOut]
    #: Money paid online that went to no bill, held to apply or refund.
    credit_held: float = 0


# ── Reports ───────────────────────────────────────────────────────────────────


class DashboardClassRow(BaseModel):
    school_class: Ref | None
    students: int
    billed: float
    collected: float
    outstanding: float
    collection_rate: float | None


class Dashboard(BaseModel):
    term: Ref | None
    academic_year: Ref | None
    currency: str
    bills: int
    billed: float
    collected: float
    outstanding: float
    collection_rate: float | None
    draft_bills: int
    by_class: list[DashboardClassRow]
    recent_receipts: list[ReceiptListItem]
    overdue_bills: int
    overdue_students: int
    overdue_amount: float


class OutstandingRow(BaseModel):
    student: StudentRef
    guardian: Ref | None
    bills: int
    billed: float
    paid: float
    outstanding: float
    overdue: float
    oldest_due: dt.date | None
    reminders: int
    last_reminded_at: dt.datetime | None


class OutstandingGroup(BaseModel):
    school_class: Ref | None
    rows: list[OutstandingRow]
    billed: float
    paid: float
    outstanding: float
    overdue: float


class OutstandingReport(BaseModel):
    as_of: dt.date
    currency: str
    groups: list[OutstandingGroup]
    students: int
    billed: float
    paid: float
    outstanding: float
    overdue: float


class CollectionRow(BaseModel):
    id: UUID
    number: str
    date: dt.date
    student: StudentRef
    amount: float
    reference: str | None
    payer_name: str | None


class CollectionJournal(BaseModel):
    journal: Ref
    count: int
    total: float
    rows: list[CollectionRow]


class CollectionsReport(BaseModel):
    date_from: dt.date
    date_to: dt.date
    currency: str
    journals: list[CollectionJournal]
    count: int
    total: float


# ── Reminders ─────────────────────────────────────────────────────────────────


class ReminderSendIn(BaseModel):
    student_ids: list[UUID] = Field(min_length=1, max_length=500)


class ReminderSkipped(BaseModel):
    student: StudentRef
    reason: str


class ReminderSendResult(BaseModel):
    queued: int
    skipped: list[ReminderSkipped]


class ReminderOut(BaseModel):
    id: UUID
    student: StudentRef
    amount: float
    sent_to: str
    sent_at: dt.datetime
    kind: ReminderKind
    bills: list[str]
    sent_by: str | None
