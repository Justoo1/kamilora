from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .models import SaleInvoiceStatus, SaleOrderState


class TaxSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    amount: Decimal


# ── Configuration: lost reasons and tags ──────────────────────────────────────

_HEX_COLOR = r"^#[0-9a-fA-F]{6}$"


class SaleLostReasonCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    is_active: bool = True


class SaleLostReasonUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    is_active: bool | None = None


class SaleLostReasonResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    is_active: bool
    #: Quotations carrying this reason — shown beside it in Configuration so a
    #: manager knows what retiring it leaves behind.
    usage_count: int = 0


class SaleTagSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    color: str | None = None


class SaleTagCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    color: str | None = Field(default=None, pattern=_HEX_COLOR)


class SaleTagUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    color: str | None = Field(default=None, pattern=_HEX_COLOR)


class SaleTagResponse(SaleTagSummary):
    usage_count: int = 0


# ── Sale Order Line ───────────────────────────────────────────────────────────


# A line that works out to nothing contributes no value to the order and blocks
# confirmation downstream, so each ingredient of the subtotal is bounded here and
# the rounded product itself is checked in the service layer.
_PRICE_UNIT_HELP = "Unit price must be greater than zero."
_QTY_HELP = "Quantity must be greater than zero."
_DISCOUNT_HELP = "Discount must be between 0 and 100 percent."


class SaleOrderLineCreate(BaseModel):
    product_id: UUID | None = None
    # Rich-text (HTML) — same allowance as accounting's invoice line description.
    description: str = Field(default="", max_length=50_000)
    qty: Decimal = Field(default=Decimal("1"), gt=0, description=_QTY_HELP)
    price_unit: Decimal = Field(..., gt=0, description=_PRICE_UNIT_HELP)
    discount: Decimal = Field(
        default=Decimal("0"), ge=0, le=100, description=_DISCOUNT_HELP
    )
    product_uom_id: UUID | None = None
    tax_ids: list[UUID] = []
    sequence: int = 0
    changes_note: str | None = Field(default=None, max_length=2000)


class SaleOrderLineUpdate(BaseModel):
    product_id: UUID | None = None
    description: str | None = Field(default=None, max_length=50_000)
    qty: Decimal | None = Field(default=None, gt=0, description=_QTY_HELP)
    price_unit: Decimal | None = Field(default=None, gt=0, description=_PRICE_UNIT_HELP)
    discount: Decimal | None = Field(
        default=None, ge=0, le=100, description=_DISCOUNT_HELP
    )
    product_uom_id: UUID | None = None
    tax_ids: list[UUID] | None = None
    sequence: int | None = None
    changes_note: str | None = Field(default=None, max_length=2000)


class SaleOrderLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    order_id: UUID
    sequence: int
    product_id: UUID | None
    description: str
    qty: Decimal
    price_unit: Decimal
    discount: Decimal
    price_subtotal: Decimal
    price_tax: Decimal
    price_total: Decimal
    changes_note: str | None = None
    taxes: list[TaxSummary] = []


# ── Invoice Schedule Line (Study Sale only) ─────────────────────────────────────

_PERCENTAGE_HELP = "Percentage must be greater than 0 and no more than 100."


class SaleOrderInvoiceScheduleLineCreate(BaseModel):
    #: The chosen Study Radar Invoice Schedule Config row. Validated by the
    #: frontend picker, not here — see the model's own docstring for why.
    stage_id: UUID
    stage_name: str
    percentage: Decimal = Field(..., gt=0, le=100, description=_PERCENTAGE_HELP)
    sequence: int = 0


class SaleOrderInvoiceScheduleLineUpdate(BaseModel):
    stage_id: UUID | None = None
    stage_name: str | None = None
    percentage: Decimal | None = Field(
        default=None, gt=0, le=100, description=_PERCENTAGE_HELP
    )
    sequence: int | None = None


class SaleOrderInvoiceScheduleLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    order_id: UUID
    sequence: int
    stage_id: UUID
    stage_name: str
    percentage: Decimal


# ── Sale Order ────────────────────────────────────────────────────────────────


_PROBABILITY_HELP = "Probability must be between 0 and 100 percent."
_PAYMENT_TERMS_HELP = "Payment terms are a number of days, zero or more."


class SaleOrderCreate(BaseModel):
    partner_id: UUID
    date_order: date
    validity_date: date | None = None
    note: str | None = None
    currency: str = "USD"
    salesperson_id: UUID | None = None
    study_sale: bool = False
    #: Left out, a new quotation starts at the probability its state implies
    #: (50 for a draft) — see ``PROBABILITY_BY_STATE``.
    probability: Decimal | None = Field(
        default=None, ge=0, le=100, description=_PROBABILITY_HELP
    )
    additional_info: str | None = None
    client_reference: str | None = Field(default=None, max_length=64)
    #: Left out, copied from the customer's own payment terms.
    payment_terms: int | None = Field(
        default=None, ge=0, description=_PAYMENT_TERMS_HELP
    )
    tag_ids: list[UUID] = []
    lines: list[SaleOrderLineCreate] = []
    invoice_schedule_lines: list[SaleOrderInvoiceScheduleLineCreate] = []


class SaleOrderUpdate(BaseModel):
    partner_id: UUID | None = None
    date_order: date | None = None
    validity_date: date | None = None
    note: str | None = None
    currency: str | None = None
    salesperson_id: UUID | None = None
    study_sale: bool | None = None
    probability: Decimal | None = Field(
        default=None, ge=0, le=100, description=_PROBABILITY_HELP
    )
    additional_info: str | None = None
    client_reference: str | None = Field(default=None, max_length=64)
    payment_terms: int | None = Field(
        default=None, ge=0, description=_PAYMENT_TERMS_HELP
    )
    tag_ids: list[UUID] | None = None


class SaleOrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str | None
    state: SaleOrderState
    partner_id: UUID
    partner_name: str = ""
    date_order: date
    validity_date: date | None
    is_locked: bool
    note: str | None
    amount_untaxed: Decimal
    amount_tax: Decimal
    amount_total: Decimal
    invoice_status: SaleInvoiceStatus
    currency: str
    salesperson_id: UUID | None = None
    salesperson_name: str | None = None
    invoice_id: UUID | None = None
    invoice_number: str | None = None
    study_sale: bool = False
    probability: Decimal = Decimal("50")
    won_at: datetime | None = None
    lost_at: datetime | None = None
    lost_reason_id: UUID | None = None
    lost_reason_name: str | None = None
    lost_from_state: SaleOrderState | None = None
    additional_info: str | None = None
    client_reference: str | None = None
    payment_terms: int | None = None
    tags: list[SaleTagSummary] = []
    lines: list[SaleOrderLineResponse] = []
    invoice_schedule_lines: list[SaleOrderInvoiceScheduleLineResponse] = []


# ── Outcomes ──────────────────────────────────────────────────────────────────


class SaleOrderMarkLost(BaseModel):
    lost_reason_id: UUID
    #: Free text logged on the quotation's thread beside the reason — "they
    #: went with KCAS directly", the kind of thing a reason list cannot hold.
    note: str | None = Field(default=None, max_length=2000)


class SaleOrderBulkMarkLost(SaleOrderMarkLost):
    ids: list[UUID] = Field(..., min_length=1)


class SaleOrderBulkMarkLostResponse(BaseModel):
    marked: int


class SaleOrderSendPreview(BaseModel):
    """Defaults for the Send by Email compose panel — nothing is sent yet."""

    to: str | None
    subject: str
    #: Rich-text (HTML) — same allowance as a line description.
    body: str


class SaleOrderSend(BaseModel):
    """What the compose panel actually sends — every field optional so the
    bare ``{}`` an older caller might still post keeps working, falling back
    to the same defaults ``SaleOrderSendPreview`` offered."""

    to: str | None = Field(default=None, max_length=255)
    subject: str | None = Field(default=None, max_length=255)
    body: str | None = Field(default=None, max_length=50_000)


class SaleOrderInvoiceCreate(BaseModel):
    journal_id: UUID
    account_id: UUID
    invoice_date: date
    due_date: date | None = None


class SaleOrderBulkDelete(BaseModel):
    ids: list[UUID] = Field(..., min_length=1)


class SaleOrderBulkDeleteResponse(BaseModel):
    deleted: int
