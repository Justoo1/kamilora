from datetime import date as date_type
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .models import PurchaseOrderState


class TaxSummary(BaseModel):
    """Lightweight tax read model — duplicated per module to avoid circular imports."""

    id: UUID
    name: str
    amount: Decimal

    model_config = ConfigDict(from_attributes=True)


_QTY_HELP = "Ordered quantity. Must be greater than zero."
_PRICE_UNIT_HELP = (
    "Price per unit, before tax. Must be greater than zero. Omit it to take the "
    "vendor's price for the product from ProductSupplier; if the vendor has no "
    "price on file the order is rejected rather than saved at zero."
)


class PurchaseOrderLineCreate(BaseModel):
    product_id: UUID | None = None
    description: str = ""
    # The vendor's code for the product. Normally left out: it is taken from
    # the product's vendor line for the order's vendor. Supply ordering sends
    # the code a requester typed for a product with none saved.
    vendor_code: str | None = Field(default=None, max_length=64)
    product_qty: Decimal = Field(
        default=Decimal("1"), gt=0, decimal_places=6, description=_QTY_HELP
    )
    # Optional rather than defaulting to 0: None means "look up the vendor's
    # price". A supplied value must be positive.
    price_unit: Decimal | None = Field(
        default=None, gt=0, decimal_places=6, description=_PRICE_UNIT_HELP
    )
    product_uom_id: UUID | None = None
    tax_ids: list[UUID] = Field(default_factory=list)
    # The shelf the goods go to (Replenish, for a rule on a sub-shelf). The form
    # sends back what it loaded, so editing an RFQ keeps it.
    location_dest_id: UUID | None = None


class PurchaseOrderLineUpdate(BaseModel):
    product_id: UUID | None = None
    description: str | None = None
    product_qty: Decimal | None = Field(
        default=None, gt=0, decimal_places=6, description=_QTY_HELP
    )
    price_unit: Decimal | None = Field(
        default=None, gt=0, decimal_places=6, description=_PRICE_UNIT_HELP
    )
    product_uom_id: UUID | None = None


class PurchaseOrderLineResponse(BaseModel):
    id: UUID
    sequence: int
    product_id: UUID | None
    product_name: str | None = None
    description: str
    vendor_code: str | None = None
    product_qty: Decimal
    price_unit: Decimal
    price_subtotal: Decimal
    price_tax: Decimal
    price_total: Decimal
    taxes: list[TaxSummary] = Field(default_factory=list)
    qty_received: Decimal = Decimal("0")
    qty_billed: Decimal = Decimal("0")
    location_dest_id: UUID | None = None

    model_config = ConfigDict(from_attributes=True)


class PurchaseOrderCreate(BaseModel):
    vendor_id: UUID
    date_order: str
    date_planned: str | None = None
    currency: str = Field(default="USD", max_length=3)
    note: str | None = None
    lines: list[PurchaseOrderLineCreate] = Field(default_factory=list)


class PurchaseOrderUpdate(BaseModel):
    vendor_id: UUID | None = None
    date_order: str | None = None
    date_planned: str | None = None
    currency: str | None = None
    note: str | None = None
    # Omit to leave lines untouched; supply to replace the full set.
    lines: list[PurchaseOrderLineCreate] | None = None


class BulkDeleteRequest(BaseModel):
    ids: list[UUID]


class PurchaseOrderListItem(BaseModel):
    id: UUID
    name: str | None
    state: PurchaseOrderState
    vendor_id: UUID
    vendor_name: str | None
    date_order: str
    currency: str
    amount_total: Decimal

    model_config = ConfigDict(from_attributes=True)


class RelatedReceipt(BaseModel):
    """An incoming picking raised from this order, or the return of one to the
    vendor (`is_return`: an outgoing picking, opened on the Deliveries board)."""

    id: UUID
    name: str
    state: str
    scheduled_date: str | None = None
    is_return: bool = False

    model_config = ConfigDict(from_attributes=True)


class RelatedBill(BaseModel):
    """A vendor bill raised from this order."""

    id: UUID
    number: str
    status: str
    date: str | None = None
    amount_total: Decimal

    model_config = ConfigDict(from_attributes=True)


class PurchaseOrderResponse(BaseModel):
    id: UUID
    name: str | None
    state: PurchaseOrderState
    vendor_id: UUID
    vendor_name: str | None
    buyer_id: UUID | None
    buyer_name: str | None
    date_order: str
    date_planned: str | None
    currency: str
    amount_untaxed: Decimal
    amount_tax: Decimal
    amount_total: Decimal
    note: str | None
    lines: list[PurchaseOrderLineResponse]
    receipts: list[RelatedReceipt] = Field(default_factory=list)
    bills: list[RelatedBill] = Field(default_factory=list)
    # False once every line is fully received / billed, so the UI can drop the
    # button rather than offer an action the API would reject with a 422.
    can_receive: bool = False
    can_bill: bool = False
    # False while a live receipt or bill exists — reverting or cancelling then
    # would strand those documents (see _assert_no_live_documents).
    can_reset: bool = False
    can_cancel: bool = False

    model_config = ConfigDict(from_attributes=True)


class PurchaseReceiptCreate(BaseModel):
    # datetime (not str) so a malformed value is a 422 at the API boundary
    # rather than a ValidationError deeper in, when it reaches StockPickingCreate.
    scheduled_date: datetime | None = None
    line_ids: list[UUID] | None = None


class PurchaseReceiptResponse(BaseModel):
    """The incoming picking created from a purchase order."""

    id: UUID
    name: str
    state: str
    line_count: int
    total_qty: Decimal

    model_config = ConfigDict(from_attributes=True)


class PurchaseBillCreate(BaseModel):
    journal_id: UUID
    # Expense account for the generated bill lines. A PO line carries no
    # account of its own, so the caller names one.
    account_id: UUID
    date: date_type
    due_date: date_type | None = None
    line_ids: list[UUID] | None = None


class PurchaseBillResponse(BaseModel):
    """The vendor bill created from a purchase order."""

    id: UUID
    number: str
    status: str
    line_count: int
    amount_total: Decimal

    model_config = ConfigDict(from_attributes=True)
