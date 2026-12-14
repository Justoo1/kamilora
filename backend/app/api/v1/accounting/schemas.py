import re
from datetime import date, datetime
from datetime import date as Date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.validators import (
    MAX_MONEY,
    MAX_QUANTITY,
    FieldValueError,
    check_date_order,
    clean_code,
    clean_text,
    normalize_name,
)

from .models import (
    BUDGET_LINE_NOTE_MAX,
    BUDGET_NAME_MAX,
    AccountType,
    BankStatementState,
    BudgetState,
    CashFlowSection,
    InvoiceStatus,
    InvoiceType,
    JournalType,
    MoveState,
    MoveType,
    PaymentState,
    TaxAmountType,
    TaxType,
)

# ── Shared input rules (QA common bugs) ───────────────────────────────────────
#
# Amount columns are Numeric(18, 6); MAX_MONEY (9,999,999,999.99) sits well
# inside that, so an oversize number is a plain 422 rather than a Postgres
# overflow (CB-07). Money a person types is held to 2 decimals (CB-09); unit
# prices and quantities keep the 6 the column stores, because documents raised
# by Sales, Purchase and Facility carry that precision through.

MAX_AMOUNT = MAX_MONEY
MAX_SEQUENCE = 1_000_000

_ACCOUNT_CODE = re.compile(r"^[A-Z0-9._-]+$")


def required_name(value: str | None, label: str) -> str:
    """Trimmed, inner spaces collapsed; whitespace-only is "required" (CB-13)."""
    cleaned = normalize_name(value)
    if cleaned is None:
        raise ValueError(f"{label} is required.")
    return cleaned


def optional_name(value: str | None, label: str) -> str | None:
    """For PATCH: absent stays absent, but a blank value is still refused."""
    if value is None:
        return None
    return required_name(value, label)


def clean_account_code(value: str | None) -> str:
    """Account codes: trimmed, upper-cased; letters, digits, ``.``, ``_``, ``-``.

    Dots are allowed (unlike ``core.validators.clean_code``) because charts of
    accounts commonly number sub-accounts ``1100.01``.
    """
    cleaned = clean_text(value)
    if cleaned is None:
        raise ValueError("Code is required.")
    upper = cleaned.upper()
    if not _ACCOUNT_CODE.match(upper):
        raise ValueError(
            "Code can only contain letters, digits, dots, underscores and hyphens."
        )
    return upper


def plain_text(html: str | None) -> str:
    """Rich-text line descriptions are HTML; this is what a reader sees."""
    text = re.sub(r"<[^>]+>", " ", html or "")
    text = text.replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", text).strip()


# ── Tax Group ────────────────────────────────────────────────────────────────


class TaxGroupCreate(BaseModel):
    name: str = Field(max_length=128)
    sequence: int = Field(default=10, ge=0, le=MAX_SEQUENCE)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return required_name(v, "Name")


class TaxGroupUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    sequence: int | None = Field(default=None, ge=0, le=MAX_SEQUENCE)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return optional_name(v, "Name")


class TaxGroupResponse(BaseModel):
    id: UUID
    company_id: UUID
    name: str
    sequence: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Tax ───────────────────────────────────────────────────────────────────────


def check_tax_amount(amount_type: TaxAmountType | None, amount: Decimal | None):
    """A percentage tax above 100 % (or a division tax at 100 %, which divides
    by zero) is a typo, not a rate."""
    if amount is None or amount_type is None:
        return
    if amount_type == TaxAmountType.percent and amount > 100:
        raise FieldValueError(
            "amount", "Amount must be 100 or less for a percentage tax."
        )
    if amount_type == TaxAmountType.division and amount >= 100:
        raise FieldValueError(
            "amount", "Amount must be less than 100 for a division tax."
        )


class TaxCreate(BaseModel):
    name: str = Field(max_length=128)
    description: str | None = Field(default=None, max_length=64)
    type_tax_use: TaxType = TaxType.sale
    amount_type: TaxAmountType = TaxAmountType.percent
    amount: Decimal = Field(default=Decimal("0"), ge=0, le=MAX_AMOUNT, decimal_places=4)
    price_include: bool = False
    include_base_amount: bool = False
    sequence: int = Field(default=1, ge=0, le=MAX_SEQUENCE)
    tax_group_id: UUID | None = None
    account_id: UUID | None = None
    refund_account_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return required_name(v, "Name")

    @field_validator("description")
    @classmethod
    def _description(cls, v: str | None) -> str | None:
        return clean_text(v)

    @model_validator(mode="after")
    def _amount(self) -> "TaxCreate":
        check_tax_amount(self.amount_type, self.amount)
        return self


class TaxUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    description: str | None = Field(default=None, max_length=64)
    type_tax_use: TaxType | None = None
    amount_type: TaxAmountType | None = None
    amount: Decimal | None = Field(default=None, ge=0, le=MAX_AMOUNT, decimal_places=4)
    price_include: bool | None = None
    include_base_amount: bool | None = None
    active: bool | None = None
    sequence: int | None = Field(default=None, ge=0, le=MAX_SEQUENCE)
    tax_group_id: UUID | None = None
    account_id: UUID | None = None
    refund_account_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return optional_name(v, "Name")

    @field_validator("description")
    @classmethod
    def _description(cls, v: str | None) -> str | None:
        return clean_text(v)

    @model_validator(mode="after")
    def _amount(self) -> "TaxUpdate":
        check_tax_amount(self.amount_type, self.amount)
        return self


class TaxResponse(BaseModel):
    id: UUID
    company_id: UUID
    name: str
    description: str | None
    type_tax_use: TaxType
    amount_type: TaxAmountType
    amount: Decimal
    price_include: bool
    include_base_amount: bool
    active: bool
    sequence: int
    tax_group_id: UUID | None
    account_id: UUID | None
    refund_account_id: UUID | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Account ───────────────────────────────────────────────────────────────────


class AccountCreate(BaseModel):
    code: str = Field(max_length=32)
    name: str = Field(max_length=255)
    type: AccountType
    is_reconcilable: bool = False
    notes: str | None = Field(default=None, max_length=5000)
    cash_flow_section: CashFlowSection | None = None

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        return clean_account_code(v)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return required_name(v, "Name")

    @field_validator("notes")
    @classmethod
    def _notes(cls, v: str | None) -> str | None:
        return clean_text(v)


class AccountResponse(BaseModel):
    id: UUID
    company_id: UUID
    code: str
    name: str
    type: AccountType
    is_reconcilable: bool
    is_active: bool
    notes: str | None
    # Net balance (SUM(debit) - SUM(credit)) over posted move lines. Computed in
    # list_accounts and attached as a transient attribute; defaults to 0.
    balance: Decimal = Decimal("0")
    cash_flow_section: CashFlowSection | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Journal ───────────────────────────────────────────────────────────────────


class JournalCreate(BaseModel):
    name: str = Field(max_length=255)
    code: str = Field(max_length=10)
    type: JournalType
    default_debit_account_id: UUID | None = None
    default_credit_account_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return required_name(v, "Name")

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        code = clean_code(v)
        if code is None:
            raise ValueError("Code is required.")
        return code


class JournalResponse(BaseModel):
    id: UUID
    company_id: UUID
    name: str
    code: str
    type: JournalType
    default_debit_account_id: UUID | None
    default_credit_account_id: UUID | None
    # Total turnover (SUM(debit), which equals SUM(credit) for balanced entries)
    # over posted move lines. Computed in list_journals; defaults to 0.
    balance: Decimal = Decimal("0")
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Journal Entry (Move) ──────────────────────────────────────────────────────


class AccountMoveLineResponse(BaseModel):
    id: UUID
    move_id: UUID
    account_id: UUID
    partner_id: UUID | None
    name: str
    debit: Decimal
    credit: Decimal
    reconciled: bool

    model_config = ConfigDict(from_attributes=True)


class AccountMoveResponse(BaseModel):
    id: UUID
    company_id: UUID
    name: str
    journal_id: UUID
    partner_id: UUID | None
    date: date
    state: MoveState
    move_type: MoveType
    ref: str | None
    # Counterparty (customer/vendor) name resolved from partner_id, for the
    # journal list. None for entries with no partner.
    partner_name: str | None = None
    # For refund moves (credit notes), the number of the original invoice/bill
    # this entry reverses, resolved via the credit note's source_invoice_id.
    source_number: str | None = None
    # The source document this entry was generated from, so the UI can deep-link
    # back to it. document_type ∈ {invoice, bill, credit_note, payment, receipt,
    # delivery} or None — receipt/delivery for a stock posting's transfer.
    document_type: str | None = None
    document_id: UUID | None = None
    lines: list[AccountMoveLineResponse] = []
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Invoice ───────────────────────────────────────────────────────────────────


def check_document_dates(doc_date: date | None, due_date: date | None, doc_label: str):
    """Due date on or after the document date (CB-01), filed under ``due_date``."""
    check_date_order(
        doc_date,
        due_date,
        start_label=doc_label,
        end_label="Due date",
        end_field="due_date",
    )


def clean_currency(value: str | None) -> str:
    cleaned = clean_text(value)
    if cleaned is None:
        raise ValueError("Currency is required.")
    if not re.fullmatch(r"[A-Za-z]{3}", cleaned):
        raise ValueError("Currency must be a 3-letter code such as USD.")
    return cleaned.upper()


def clean_optional_currency(value: str | None) -> str | None:
    return None if value is None else clean_currency(value)


class StockSettlementCreate(BaseModel):
    """How much of one stock move this line covers (NAP-141).

    A human picks the transfer — there is no purchase order module and a
    receipt's origin is free text, so there is nothing to match against
    automatically.
    """

    stock_move_id: UUID
    quantity: Decimal = Field(gt=0, decimal_places=6)


class StockSettlementResponse(BaseModel):
    id: UUID
    stock_move_id: UUID
    quantity: Decimal
    # Enough context to recognise the transfer without a second round trip.
    picking_name: str | None = None
    product_name: str | None = None
    unit_cost: Decimal | None = None

    model_config = ConfigDict(from_attributes=True)


class InvoiceLineCreate(BaseModel):
    account_id: UUID
    # NAP-141 — optional; services and one-off charges have no product.
    product_id: UUID | None = None
    # Set when a bill is raised from a purchase order (purchase step 4), so the
    # PO's qty_billed rollup can find this line.
    purchase_order_line_id: UUID | None = None
    # Receipts (on a bill) or deliveries (on an invoice) this line settles.
    settlements: list[StockSettlementCreate] = Field(default_factory=list)
    # Rich text (sanitized HTML). Bounded to keep payloads sane while allowing
    # tables/styling; the frontend sanitizes on input and on render.
    description: str = Field(max_length=50_000)
    # Negative quantities, prices and discounts are refused rather than
    # sign-flipped (BUG-42 / CB-06): a refund is a credit note, not a negative
    # invoice line. A 100 % discount is the most a line can take, so a line —
    # and therefore a document — total can never go below zero.
    quantity: Decimal = Field(gt=0, le=MAX_QUANTITY, decimal_places=6)
    price_unit: Decimal = Field(ge=0, le=MAX_AMOUNT, decimal_places=6)
    discount: Decimal = Field(default=Decimal("0"), ge=0, le=100, decimal_places=2)
    # Taxes applied to this line. The service (_build_invoice_lines) validates the
    # IDs, attaches them to the line, and computes price_tax / price_total.
    tax_ids: list[UUID] = Field(default_factory=list)


class InvoiceLineResponse(BaseModel):
    id: UUID
    invoice_id: UUID
    account_id: UUID
    product_id: UUID | None = None
    settlements: list[StockSettlementResponse] = []
    description: str
    quantity: Decimal
    price_unit: Decimal
    discount: Decimal
    subtotal: Decimal
    price_tax: Decimal
    price_total: Decimal
    tax_ids: list[UUID] = []

    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def model_validate(cls, obj, **kwargs):
        instance = super().model_validate(obj, **kwargs)
        if hasattr(obj, "taxes"):
            instance.tax_ids = [t.id for t in obj.taxes]
        return instance


class InvoiceCreate(BaseModel):
    partner_id: UUID
    journal_id: UUID
    date: date
    due_date: date | None = None
    invoice_type: InvoiceType = InvoiceType.out_invoice
    currency: str = Field(default="USD", max_length=3)
    ref: str | None = Field(default=None, max_length=255)
    po_number: str | None = Field(default=None, max_length=100)
    study_number: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=20_000)
    lines: list[InvoiceLineCreate] = Field(min_length=1)

    strip_text = field_validator("ref", "note")(lambda v: clean_text(v))
    check_currency = field_validator("currency")(lambda v: clean_currency(v))

    @model_validator(mode="after")
    def due_date_not_before_invoice_date(self) -> "InvoiceCreate":
        check_document_dates(self.date, self.due_date, "Invoice date")
        return self


class InvoiceResponse(BaseModel):
    id: UUID
    company_id: UUID
    number: str
    invoice_type: InvoiceType
    partner_id: UUID
    journal_id: UUID
    move_id: UUID | None
    source_invoice_id: UUID | None
    date: date
    due_date: date | None
    status: InvoiceStatus
    currency: str
    amount_untaxed: Decimal
    amount_tax: Decimal
    amount_total: Decimal
    amount_residual: Decimal
    ref: str | None
    po_number: str | None
    study_number: str | None
    note: str | None
    lines: list[InvoiceLineResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class InvoiceListItem(BaseModel):
    """Lightweight projection for paginated invoice/bill/credit note lists."""

    id: UUID
    number: str
    invoice_type: InvoiceType
    partner_id: UUID
    date: date
    due_date: date | None
    status: InvoiceStatus
    currency: str
    amount_total: Decimal
    amount_residual: Decimal
    ref: str | None = None
    # Resolved in the list query so the page needn't fetch each partner.
    partner_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


# ── Bill (Vendor Bill) ────────────────────────────────────────────────────────


class BillCreate(BaseModel):
    """Schema for creating a vendor bill (in_invoice)."""

    partner_id: UUID
    journal_id: UUID
    date: date
    due_date: date | None = None
    currency: str = Field(default="USD", max_length=3)
    ref: str | None = Field(default=None, max_length=255)
    po_number: str | None = Field(default=None, max_length=100)
    study_number: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=20_000)
    # Set when the bill is raised from a purchase order (purchase step 4).
    purchase_order_id: UUID | None = None
    lines: list[InvoiceLineCreate] = Field(min_length=1)

    strip_text = field_validator("ref", "note")(lambda v: clean_text(v))
    check_currency = field_validator("currency")(lambda v: clean_currency(v))

    @model_validator(mode="after")
    def due_date_not_before_bill_date(self) -> "BillCreate":
        check_document_dates(self.date, self.due_date, "Bill date")
        return self


# ── Credit Note ───────────────────────────────────────────────────────────────


class CreditNoteCreate(BaseModel):
    """Schema for creating a customer credit note (out_refund) or vendor credit note (in_refund)."""

    partner_id: UUID
    journal_id: UUID
    date: date
    due_date: date | None = None
    invoice_type: InvoiceType
    source_invoice_id: UUID | None = None
    currency: str = Field(default="USD", max_length=3)
    ref: str | None = Field(default=None, max_length=255)
    po_number: str | None = Field(default=None, max_length=100)
    study_number: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=20_000)
    lines: list[InvoiceLineCreate] = Field(min_length=1)

    strip_text = field_validator("ref", "note")(lambda v: clean_text(v))
    check_currency = field_validator("currency")(lambda v: clean_currency(v))

    @model_validator(mode="after")
    def validate_credit_note(self) -> "CreditNoteCreate":
        if self.invoice_type not in (InvoiceType.out_refund, InvoiceType.in_refund):
            raise FieldValueError(
                "invoice_type",
                "Type must be a customer or vendor credit note.",
            )
        check_document_dates(self.date, self.due_date, "Credit note date")
        return self


class AccountUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    is_reconcilable: bool | None = None
    is_active: bool | None = None
    notes: str | None = Field(default=None, max_length=5000)
    cash_flow_section: CashFlowSection | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return optional_name(v, "Name")

    @field_validator("notes")
    @classmethod
    def _notes(cls, v: str | None) -> str | None:
        return clean_text(v)


class JournalUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    default_debit_account_id: UUID | None = None
    default_credit_account_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return optional_name(v, "Name")


class InvoiceUpdate(BaseModel):
    """Partial update for a draft invoice, bill, or credit note."""

    partner_id: UUID | None = None
    journal_id: UUID | None = None
    date: Date | None = None
    due_date: Date | None = None
    currency: str | None = Field(default=None, max_length=3)
    ref: str | None = Field(default=None, max_length=255)
    po_number: str | None = Field(default=None, max_length=100)
    study_number: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=20_000)
    lines: list[InvoiceLineCreate] | None = Field(default=None, min_length=1)

    strip_text = field_validator("ref", "note")(lambda v: clean_text(v))
    check_currency = field_validator("currency")(lambda v: clean_optional_currency(v))

    # The service re-checks the merged values (payload over the stored row),
    # since a PATCH may carry only one side of the pair.
    @model_validator(mode="after")
    def due_date_not_before_invoice_date(self) -> "InvoiceUpdate":
        check_document_dates(self.date, self.due_date, "Date")
        return self


class ReverseInvoiceInput(BaseModel):
    """Input for creating a credit note from an existing invoice or bill."""

    date: date
    ref: str | None = Field(default=None, max_length=255)
    journal_id: UUID | None = None

    strip_text = field_validator("ref")(lambda v: clean_text(v))


class ResetOrCancelInput(BaseModel):
    """Input for Reset to Draft / Cancel on an invoice, bill or credit note —
    also reused for cancelling a payment, which has no reset-to-draft of its
    own.

    The reason is a recorded audit value (CLAUDE.md) — undoing a posted
    document's financial effect is consequential enough to need one, the same
    as an unreconcile.
    """

    reason: str = Field(min_length=1, max_length=2000)

    strip_text = field_validator("reason")(lambda v: clean_text(v))


class ReconcilePaymentInput(BaseModel):
    """Apply a free (unreconciled) payment to an invoice -- the reverse of
    unreconciling. No reason: this only ever moves money *toward* a match,
    the same as applying any other outstanding credit, which asks for none
    either."""

    invoice_id: UUID


# ── Payment ───────────────────────────────────────────────────────────────────


class PaymentCreate(BaseModel):
    partner_id: UUID
    # Cash or Bank journal — its default_debit_account is the Cash/Bank account.
    journal_id: UUID
    # Invoice/bill being settled (optional — standalone payments are also allowed).
    invoice_id: UUID | None = None
    # The AR/AP account to settle against. Derived from the linked invoice journal
    # if omitted.
    credit_account_id: UUID | None = None
    date: date
    # Money a person types: positive, 2 decimals, bounded (CB-06/07/09).
    amount: Decimal = Field(gt=0, le=MAX_AMOUNT, decimal_places=2)
    currency: str = Field(default="USD", max_length=3)
    ref: str | None = Field(default=None, max_length=255)

    strip_text = field_validator("ref")(lambda v: clean_text(v))
    check_currency = field_validator("currency")(lambda v: clean_currency(v))


class PaymentResponse(BaseModel):
    id: UUID
    company_id: UUID
    partner_id: UUID
    journal_id: UUID
    invoice_id: UUID | None
    move_id: UUID | None
    date: date
    amount: Decimal
    currency: str
    ref: str | None
    state: PaymentState
    payment_type: str | None
    move_name: str | None
    is_reconciled: bool
    partner_name: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ── Bank Reconciliation ───────────────────────────────────────────────────────


# Statement balances and lines are signed (money out is negative), so they are
# bounded both ways rather than floored at zero.
_SIGNED_MONEY = {"ge": -MAX_AMOUNT, "le": MAX_AMOUNT, "decimal_places": 2}


class BankStatementCreate(BaseModel):
    journal_id: UUID
    date: Date
    balance_start: Decimal = Field(default=Decimal("0"), **_SIGNED_MONEY)
    balance_end_statement: Decimal = Field(default=Decimal("0"), **_SIGNED_MONEY)
    name: str | None = Field(default=None, max_length=64)

    strip_text = field_validator("name")(lambda v: clean_text(v))


class BankStatementUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=64)
    date: Date | None = None
    balance_start: Decimal | None = Field(default=None, **_SIGNED_MONEY)
    balance_end_statement: Decimal | None = Field(default=None, **_SIGNED_MONEY)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return optional_name(v, "Name")


class BankStatementLineCreate(BaseModel):
    date: Date
    payment_ref: str | None = Field(default=None, max_length=255)
    partner_id: UUID | None = None
    amount: Decimal = Field(**_SIGNED_MONEY)
    running_balance: Decimal | None = Field(default=None, **_SIGNED_MONEY)
    narration: str | None = Field(default=None, max_length=5000)

    strip_text = field_validator("payment_ref", "narration")(lambda v: clean_text(v))


class BankStatementLineUpdate(BaseModel):
    date: Date | None = None
    payment_ref: str | None = Field(default=None, max_length=255)
    partner_id: UUID | None = None
    amount: Decimal | None = Field(default=None, **_SIGNED_MONEY)
    narration: str | None = Field(default=None, max_length=5000)

    strip_text = field_validator("payment_ref", "narration")(lambda v: clean_text(v))


class MatchedMoveLine(BaseModel):
    move_line_id: UUID
    move_id: UUID
    move_ref: str
    amount: Decimal
    partner_name: str | None = None

    model_config = ConfigDict(from_attributes=True)


class BankStatementLineResponse(BaseModel):
    id: UUID
    statement_id: UUID
    sequence: int
    date: Date
    payment_ref: str | None
    partner_id: UUID | None
    partner_name: str | None = None
    amount: Decimal
    running_balance: Decimal | None
    narration: str | None
    is_reconciled: bool
    matched_move_lines: list[MatchedMoveLine] = []

    model_config = ConfigDict(from_attributes=True)


class BankStatementResponse(BaseModel):
    id: UUID
    company_id: UUID
    journal_id: UUID
    name: str
    date: Date
    balance_start: Decimal
    balance_end_statement: Decimal
    state: BankStatementState
    line_count: int = 0
    reconciled_count: int = 0
    balance_end_real: Decimal = Decimal("0")
    lines: list[BankStatementLineResponse] = []
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BankStatementListItem(BaseModel):
    id: UUID
    company_id: UUID
    journal_id: UUID
    name: str
    date: Date
    balance_start: Decimal
    balance_end_statement: Decimal
    state: BankStatementState
    line_count: int = 0
    reconciled_count: int = 0
    balance_end_real: Decimal = Decimal("0")
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OutstandingEntryResponse(BaseModel):
    move_line_id: UUID
    move_id: UUID
    move_ref: str
    date: Date | None
    partner_id: UUID | None
    partner_name: str | None
    account_id: UUID
    account_name: str
    debit: Decimal
    credit: Decimal
    net_amount: Decimal


class WriteOffInput(BaseModel):
    account_id: UUID
    amount: Decimal = Field(**_SIGNED_MONEY)
    description: str = Field(max_length=255)

    @field_validator("description")
    @classmethod
    def _description(cls, v: str) -> str:
        return required_name(v, "Description")


class ReconcileInput(BaseModel):
    move_line_ids: list[UUID] = Field(min_length=1)
    writeoff: WriteOffInput | None = None


class CsvImportResponse(BaseModel):
    created: int
    skipped: int
    errors: list[str]


class AutoMatchResponse(BaseModel):
    matched: int
    skipped: int


class JournalEntryLineCreate(BaseModel):
    """One line of a balanced entry. Also built in code by Inventory and Study
    Radar postings, whose amounts can carry more than 2 decimals — so the
    2-decimal rule for typed amounts lives on ``JournalEntryLineInput``."""

    account_id: UUID
    name: str = Field(default="/", max_length=255)
    # A debit or credit is never negative — a reversal is the other column
    # (CB-06). The DB CHECK constraints are the backstop.
    debit: Decimal = Field(default=Decimal("0"), ge=0, le=MAX_AMOUNT)
    credit: Decimal = Field(default=Decimal("0"), ge=0, le=MAX_AMOUNT)
    partner_id: UUID | None = None


class JournalEntryCreate(BaseModel):
    journal_id: UUID
    date: Date
    ref: str | None = Field(default=None, max_length=255)
    lines: list[JournalEntryLineCreate]


class JournalEntryLineInput(JournalEntryLineCreate):
    """A manual journal-entry line as a person types it (the API endpoint)."""

    debit: Decimal = Field(default=Decimal("0"), ge=0, le=MAX_AMOUNT, decimal_places=2)
    credit: Decimal = Field(default=Decimal("0"), ge=0, le=MAX_AMOUNT, decimal_places=2)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return normalize_name(v) or "/"


class JournalEntryInput(JournalEntryCreate):
    """``POST /journal-entries`` body — the typed-input rules on top of the
    shape internal postings use."""

    lines: list[JournalEntryLineInput]  # pyright: ignore[reportIncompatibleVariableOverride]

    strip_text = field_validator("ref")(lambda v: clean_text(v))


# ── Global Search ──────────────────────────────────────────────────────────────


class AccountingSearchResult(BaseModel):
    """A single hit in the cross-entity accounting search."""

    category: str  # invoice | bill | credit_note | account | journal | partner
    id: UUID
    label: str
    sublabel: str | None = None


class AccountingSearchResponse(BaseModel):
    results: list[AccountingSearchResult]


# ── Reports ───────────────────────────────────────────────────────────────────


class GeneralLedgerLine(BaseModel):
    date: date
    move_name: str
    partner_name: str | None
    description: str | None
    debit: Decimal
    credit: Decimal
    balance: Decimal


class GeneralLedgerAccount(BaseModel):
    account_id: UUID
    account_code: str
    account_name: str
    account_type: str
    opening_balance: Decimal
    total_debit: Decimal
    total_credit: Decimal
    closing_balance: Decimal
    lines: list[GeneralLedgerLine]


class GeneralLedgerReport(BaseModel):
    date_from: date
    date_to: date
    accounts: list[GeneralLedgerAccount]


class TrialBalanceAccount(BaseModel):
    account_id: UUID
    account_code: str
    account_name: str
    account_type: str
    opening_debit: Decimal
    opening_credit: Decimal
    period_debit: Decimal
    period_credit: Decimal
    closing_debit: Decimal
    closing_credit: Decimal


class TrialBalanceTotals(BaseModel):
    opening_debit: Decimal
    opening_credit: Decimal
    period_debit: Decimal
    period_credit: Decimal
    closing_debit: Decimal
    closing_credit: Decimal


class TrialBalanceReport(BaseModel):
    date_from: date
    date_to: date
    accounts: list[TrialBalanceAccount]
    totals: TrialBalanceTotals


class BalanceSheetAccount(BaseModel):
    account_id: UUID
    account_code: str
    account_name: str
    balance: Decimal


class BalanceSheetSection(BaseModel):
    total: Decimal
    accounts: list[BalanceSheetAccount]


class BalanceSheetReport(BaseModel):
    """Classified balance sheet. current_year_earnings is the net P&L result up
    to as_of_date, folded into equity so Assets = Liabilities + Equity."""

    as_of_date: date
    current_assets: BalanceSheetSection
    non_current_assets: BalanceSheetSection
    total_assets: Decimal
    current_liabilities: BalanceSheetSection
    non_current_liabilities: BalanceSheetSection
    total_liabilities: Decimal
    equity: BalanceSheetSection
    current_year_earnings: Decimal
    total_equity: Decimal
    total_liabilities_and_equity: Decimal


class ProfitAndLossAccount(BaseModel):
    account_id: UUID
    account_code: str
    account_name: str
    balance: Decimal


class ProfitAndLossSection(BaseModel):
    total: Decimal
    accounts: list[ProfitAndLossAccount]


class ProfitAndLossReport(BaseModel):
    """Multi-step P&L. Sections in presentation order; subtotals between them:
    operating_revenue - cost_of_sales = gross_profit; - operating_expenses =
    operating_income; + other_income - other_expenses = income_before_tax;
    - income_tax = net_profit."""

    date_from: date
    date_to: date
    operating_revenue: ProfitAndLossSection
    cost_of_sales: ProfitAndLossSection
    gross_profit: Decimal
    operating_expenses: ProfitAndLossSection
    operating_income: Decimal
    other_income: ProfitAndLossSection
    other_expenses: ProfitAndLossSection
    income_before_tax: Decimal
    income_tax: ProfitAndLossSection
    net_profit: Decimal


class PartnerAgeingRow(BaseModel):
    partner_id: UUID
    partner_name: str
    current: Decimal
    bucket_1_30: Decimal
    bucket_31_60: Decimal
    bucket_61_90: Decimal
    bucket_91_plus: Decimal
    total: Decimal


class PartnerAgeingTotals(BaseModel):
    current: Decimal
    bucket_1_30: Decimal
    bucket_31_60: Decimal
    bucket_61_90: Decimal
    bucket_91_plus: Decimal
    total: Decimal


class PartnerAgeingReport(BaseModel):
    as_of_date: date
    date_from: date | None = None
    report_type: str
    partners: list[PartnerAgeingRow]
    totals: PartnerAgeingTotals


class CashFlowAccountLine(BaseModel):
    account_id: UUID
    account_code: str
    account_name: str
    amount: Decimal  # positive = net cash inflow; negative = net cash outflow


class CashFlowSectionResult(BaseModel):
    key: str  # "operating" | "investing" | "financing" | "unclassified"
    label: str
    lines: list[CashFlowAccountLine]
    total: Decimal


class CashFlowReport(BaseModel):
    date_from: date
    date_to: date
    sections: list[CashFlowSectionResult]
    opening_cash_balance: Decimal
    closing_cash_balance: Decimal
    net_cash_change: Decimal


class PartnerLedgerLine(BaseModel):
    date: date
    move_name: str
    journal_name: str
    account_code: str
    account_name: str
    description: str | None
    debit: Decimal
    credit: Decimal
    balance: Decimal


class PartnerLedgerPartner(BaseModel):
    partner_id: UUID
    partner_name: str
    opening_balance: Decimal
    total_debit: Decimal
    total_credit: Decimal
    closing_balance: Decimal
    lines: list[PartnerLedgerLine]


class PartnerLedgerReport(BaseModel):
    date_from: date
    date_to: date
    partners: list[PartnerLedgerPartner]


# ── Reconciliation: outstanding credits, matching codes ───────────────────────


class OutstandingCreditItem(BaseModel):
    line_id: UUID
    move_id: UUID
    move_name: str
    ref: str | None
    date: date
    due_date: date | None
    partner_id: UUID | None
    open_amount: Decimal
    source: str  # payment | credit_note | other
    currency: str
    suggested_amount: Decimal

    model_config = ConfigDict(from_attributes=True)


class ApplyOutstandingInput(BaseModel):
    line_ids: list[UUID] = Field(min_length=1)
    # The amount to apply when less than the pairing algorithm would offer
    # (spec 1.9.2) — omit to apply as much as the lines allow.
    amount: Decimal | None = Field(default=None, gt=0, le=MAX_AMOUNT, decimal_places=2)


class AppliedCreditItem(BaseModel):
    partial_id: UUID
    counterpart_line_id: UUID
    move_name: str | None
    ref: str | None
    date: date
    amount: Decimal
    matching_code: str | None
    source: str
    created_by: UUID | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class UnreconcileInput(BaseModel):
    partial_ids: list[UUID] | None = None
    line_ids: list[UUID] | None = None
    full_reconcile_id: UUID | None = None
    reason: str = Field(min_length=1, max_length=2000)

    strip_text = field_validator("reason")(lambda v: clean_text(v))

    @model_validator(mode="after")
    def exactly_one_selector(self) -> "UnreconcileInput":
        chosen = [self.partial_ids, self.line_ids, self.full_reconcile_id]
        if not any(chosen):
            raise ValueError(
                "Select partial_ids, line_ids, or full_reconcile_id to unreconcile."
            )
        return self


class JournalItemResponse(BaseModel):
    id: UUID
    move_id: UUID
    move_name: str
    move_state: MoveState
    journal_id: UUID
    journal_name: str
    account_id: UUID
    account_code: str
    account_name: str
    partner_id: UUID | None
    partner_name: str | None
    name: str
    ref: str | None
    date: date
    due_date: date | None
    debit: Decimal
    credit: Decimal
    balance: Decimal
    amount_residual: Decimal
    reconciled: bool
    matching_number: str | None

    model_config = ConfigDict(from_attributes=True)


class MatchingGroupLine(BaseModel):
    id: UUID
    move_id: UUID
    account_id: UUID
    partner_id: UUID | None
    debit: Decimal
    credit: Decimal
    amount_residual: Decimal
    reconciled: bool
    matching_number: str | None

    model_config = ConfigDict(from_attributes=True)


class ReconciliationLogEntry(BaseModel):
    id: UUID
    action: str
    line_ids: list[str]
    partial_ids: list[str]
    matching_code: str | None
    amount: Decimal
    reason: str | None
    user_id: UUID | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BankMatchSuggestion(BaseModel):
    """A likely outstanding entry for an open bank line (bank_suggestions.py)."""

    move_line_id: UUID
    move_id: UUID
    move_ref: str
    date: Date | None = None
    partner_name: str | None = None
    net_amount: Decimal
    score: int
    exact_amount: bool
    reasons: list[str]


class BankLineSuggestions(BaseModel):
    line_id: UUID
    date: Date | None = None
    amount: Decimal | None = None
    payment_ref: str | None = None
    suggestions: list[BankMatchSuggestion] = []


# ── Budgets ───────────────────────────────────────────────────────────────────

#: Lengths the budget form's inputs share with the API (CB-10).
BUDGET_NOTES_MAX = 2000
BUDGET_REASON_MAX = 500
#: The most lines one budget may carry (a chart of accounts is smaller).
BUDGET_MAX_LINES = 500

_BUDGET_DATE_LABELS = {"start_label": "Start date", "end_label": "End date"}


def _check_budget_dates(date_from: date | None, date_to: date | None) -> None:
    check_date_order(date_from, date_to, end_field="date_to", **_BUDGET_DATE_LABELS)


class BudgetLineIn(BaseModel):
    account_id: UUID
    # Money a person types: 2 decimals, never negative, never past the column
    # (Numeric(12, 2)) — CB-06/07/09.
    amount: Decimal = Field(ge=0, le=MAX_MONEY, decimal_places=2)
    note: str | None = Field(default=None, max_length=BUDGET_LINE_NOTE_MAX)

    @field_validator("note")
    @classmethod
    def _note(cls, v: str | None) -> str | None:
        return clean_text(v)


def _check_budget_lines(lines: list[BudgetLineIn] | None) -> None:
    """One line per account: the second use of an account is refused under
    its own row, naming the row that already has it."""
    if not lines:
        return
    seen: dict[UUID, int] = {}
    for index, line in enumerate(lines):
        if line.account_id in seen:
            raise FieldValueError(
                f"lines.{index}.account_id",
                f"Row {index + 1}: this account is already on row "
                f"{seen[line.account_id] + 1}.",
            )
        seen[line.account_id] = index


class BudgetCreate(BaseModel):
    name: str = Field(max_length=BUDGET_NAME_MAX)
    date_from: Date
    date_to: Date
    notes: str | None = Field(default=None, max_length=BUDGET_NOTES_MAX)
    lines: list[BudgetLineIn] = Field(default_factory=list, max_length=BUDGET_MAX_LINES)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return required_name(v, "Name") if isinstance(v, str) or v is None else v

    @field_validator("notes")
    @classmethod
    def _notes(cls, v: str | None) -> str | None:
        return clean_text(v)

    @model_validator(mode="after")
    def _rules(self):
        _check_budget_dates(self.date_from, self.date_to)
        _check_budget_lines(self.lines)
        return self


class BudgetUpdate(BaseModel):
    """Partial update of a draft budget. ``lines``, when sent, replaces them
    all. The date order is checked again by the service on the merged values."""

    name: str | None = Field(default=None, max_length=BUDGET_NAME_MAX)
    date_from: Date | None = None
    date_to: Date | None = None
    notes: str | None = Field(default=None, max_length=BUDGET_NOTES_MAX)
    lines: list[BudgetLineIn] | None = Field(default=None, max_length=BUDGET_MAX_LINES)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        return optional_name(v, "Name")

    @field_validator("notes")
    @classmethod
    def _notes(cls, v: str | None) -> str | None:
        return clean_text(v)

    @model_validator(mode="after")
    def _rules(self):
        _check_budget_dates(self.date_from, self.date_to)
        _check_budget_lines(self.lines)
        return self


class BudgetDuplicateIn(BaseModel):
    """A copy of a budget's lines as a new draft for another period."""

    name: str = Field(max_length=BUDGET_NAME_MAX)
    date_from: Date
    date_to: Date

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return required_name(v, "Name") if isinstance(v, str) or v is None else v

    @model_validator(mode="after")
    def _rules(self):
        _check_budget_dates(self.date_from, self.date_to)
        return self


class BudgetReasonIn(BaseModel):
    reason: str = Field(max_length=BUDGET_REASON_MAX)

    @field_validator("reason", mode="before")
    @classmethod
    def _reason(cls, v):
        if isinstance(v, str) or v is None:
            cleaned = clean_text(v)
            if cleaned is None:
                raise ValueError("Reason is required.")
            return cleaned
        return v


class BudgetBulkIds(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)


class BudgetBulkDeleteFailure(BaseModel):
    id: UUID
    label: str
    reason: str


class BudgetBulkDeleteResult(BaseModel):
    deleted: int
    failed: list[BudgetBulkDeleteFailure] = Field(default_factory=list)


class BudgetLineResponse(BaseModel):
    id: UUID
    account_id: UUID
    account_code: str
    account_name: str
    account_type: AccountType
    account_active: bool
    amount: Decimal
    note: str | None


class BudgetListItem(BaseModel):
    id: UUID
    name: str
    date_from: Date
    date_to: Date
    state: BudgetState
    line_count: int
    total_income: Decimal
    total_expense: Decimal
    updated_at: datetime | None = None


class BudgetOption(BaseModel):
    id: UUID
    name: str
    date_from: Date
    date_to: Date
    state: BudgetState

    model_config = ConfigDict(from_attributes=True)


class BudgetResponse(BudgetListItem):
    notes: str | None
    lines: list[BudgetLineResponse]
    created_at: datetime | None = None


class BudgetVsActualLine(BaseModel):
    line_id: UUID
    account_id: UUID
    account_code: str
    account_name: str
    note: str | None
    budget: Decimal
    actual: Decimal
    # actual - budget; ``favourable`` says which way is good for the section
    # (spending under an expense budget, earning over an income one).
    variance: Decimal
    # actual / budget x 100, one decimal; None when the budget is 0.
    pct_used: Decimal | None
    favourable: bool


class BudgetVsActualSection(BaseModel):
    lines: list[BudgetVsActualLine]
    budget: Decimal
    actual: Decimal
    variance: Decimal
    pct_used: Decimal | None
    favourable: bool


class BudgetVsActualReport(BaseModel):
    budget_id: UUID
    budget_name: str
    state: BudgetState
    date_from: Date
    date_to: Date
    # The last day counted: the as-of date asked for, or the budget's end.
    as_of_date: Date
    income: BudgetVsActualSection
    expense: BudgetVsActualSection
    # Income less expense, budgeted and actual.
    net_budget: Decimal
    net_actual: Decimal
    net_variance: Decimal
