import enum
from datetime import date as date_type
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .models import ItemRequestState

_QTY_HELP = "How many. Must be greater than zero."
_PRICE_HELP = (
    "Estimated price per unit. Omit it to take the cheapest supplier's price for "
    "the product; if no supplier is on file the request is refused rather than "
    "saved at an invented price. Zero may be sent explicitly to mean 'unknown'."
)
_VENDOR_HELP = (
    "Who to buy from. Omit it to take the cheapest supplier on file for the "
    "product; refused if there is none."
)


class ItemRequestCreate(BaseModel):
    product_id: UUID
    quantity: Decimal = Field(gt=0, decimal_places=6, description=_QTY_HELP)
    date_needed: date_type
    vendor_id: UUID | None = Field(default=None, description=_VENDOR_HELP)
    unit_price: Decimal | None = Field(
        default=None, ge=0, decimal_places=6, description=_PRICE_HELP
    )
    product_code: str | None = Field(default=None, max_length=64)
    study_id: UUID | None = None
    auto_create_po: bool = False
    comments: str | None = None


class ItemRequestUpdate(BaseModel):
    product_id: UUID | None = None
    quantity: Decimal | None = Field(
        default=None, gt=0, decimal_places=6, description=_QTY_HELP
    )
    date_needed: date_type | None = None
    vendor_id: UUID | None = None
    unit_price: Decimal | None = Field(default=None, ge=0, decimal_places=6)
    product_code: str | None = Field(default=None, max_length=64)
    study_id: UUID | None = None
    auto_create_po: bool | None = None
    comments: str | None = None


class RejectRequest(BaseModel):
    # Optional: Odoo had no reason field, the staff used the comments. A reason
    # given here is posted to the thread so the requester reads it where they
    # already look.
    reason: str | None = Field(default=None, max_length=2000)


class PrefillResponse(BaseModel):
    """What the form fills in when a product is picked — Odoo's
    `_compute_vendor` onchange, as an endpoint."""

    product_id: UUID
    product_name: str
    vendor_id: UUID | None
    vendor_name: str | None
    unit_price: Decimal | None
    product_code: str | None
    currency: str | None
    # False when the product has no supplier on file: the form must ask for
    # a vendor and a price rather than show empty fields that look filled.
    has_supplier: bool


class ItemRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    state: ItemRequestState
    state_label: str
    requester_id: UUID | None
    requester_name: str | None
    product_id: UUID
    product_name: str
    product_code: str | None
    quantity: Decimal
    unit_price: Decimal
    # Derived on read (Odoo stored it as a compute): quantity × unit price.
    calculated_total: Decimal
    vendor_id: UUID
    vendor_name: str | None
    date_needed: date_type
    study_id: UUID | None
    study_number: str | None
    study_title: str | None
    auto_create_po: bool
    comments: str | None
    approved_by_id: UUID | None
    approved_by_name: str | None
    approved_at: datetime | None
    rejected_by_id: UUID | None
    rejected_by_name: str | None
    rejected_at: datetime | None
    is_active: bool
    created_at: datetime | None
    updated_at: datetime | None
    # The purchase link (step 3). All null until the request is on an RFQ.
    purchase_order_line_id: UUID | None = None
    purchase_order_id: UUID | None = None
    purchase_order_name: str | None = None
    purchase_order_state: str | None = None
    qty_received: Decimal | None = None
    # Stock first (stock_link.py). `qty_from_stock` is what the shelves cover,
    # `qty_to_order` the rest. The issue fields are null until the request has
    # an issue in Inventory; they describe its open part, else its latest.
    qty_from_stock: Decimal = Decimal("0")
    qty_to_order: Decimal = Decimal("0")
    issue_picking_id: UUID | None = None
    issue_picking_name: str | None = None
    issue_state: str | None = None
    qty_held: Decimal | None = None
    qty_issued: Decimal | None = None
    # What an issue could hold right now, for a request not yet approved and
    # only on the detail page; null when the product is not stocked.
    qty_in_stock: Decimal | None = None
    # Why nobody may edit it any more (on an order, held in stock, closed);
    # null while it is open. The edit page shows it as it stands.
    lock_reason: str | None = None
    # Approved for what was in stock only; the rest is not bought.
    stock_only: bool = False
    # What the acting user may do to this request, so a screen draws only the
    # buttons that will succeed. Each is the same rule the service enforces.
    can_edit: bool
    can_approve: bool
    can_reject: bool
    can_archive: bool
    can_delete: bool
    # Put it on an RFQ (approved, priced, not yet on one) / take it off an
    # RFQ that is not confirmed yet.
    can_order: bool = False
    can_detach: bool = False


class StateCounts(BaseModel):
    """One figure per state, for the board's column headers. Always every
    key, zero included, so a column never disappears."""

    counts: dict[ItemRequestState, int]
    total: int


class ApproveRest(str, enum.Enum):
    """What an approver chose when the shelf was short (Nii, 2026-10-20):
    issue what is there and order the rest, or issue only what is there."""

    order = "order"
    stock_only = "stock_only"


class ApproveRequest(BaseModel):
    # Omitted, an approval whose stock falls short is refused with
    # code "stock_short" and the figures, so the screen can ask.
    rest: ApproveRest | None = None


class BulkIdsRequest(BaseModel):
    ids: list[UUID] = Field(min_length=1)
    # Used by bulk reject only; ignored elsewhere.
    reason: str | None = Field(default=None, max_length=2000)
    # Used by bulk approve only: the choice for every request short of stock.
    rest: ApproveRest | None = None


class BulkSkipped(BaseModel):
    id: UUID
    name: str
    reason: str
    # "stock_short" when an approval needs the approver's choice, with what
    # the shelf holds against what was asked, and what and from whom.
    code: str | None = None
    held: Decimal | None = None
    quantity: Decimal | None = None
    product_name: str | None = None
    vendor_name: str | None = None


class BulkActionResponse(BaseModel):
    """Which rows the action took and which it left alone, by name, so the
    board can say "Approved 4, skipped 1 (IR00012 is already on a PO)"."""

    done: int
    skipped: list[BulkSkipped]


# ── The purchase link (step 3) ────────────────────────────────────────────────


class RfqOrder(BaseModel):
    id: UUID
    name: str | None
    vendor_name: str | None
    request_names: list[str]


class RfqFromStock(BaseModel):
    id: UUID
    name: str


class RfqResult(BaseModel):
    """Which RFQs were raised (one per vendor) and which requests were left
    out, by name, so the screen can say "RFQ PO00042 to VWR for IR00007,
    IR00009 · skipped IR00011 — no unit price". `from_stock` are the requests
    the shelves turned out to cover in full, so nothing was bought for them."""

    orders: list[RfqOrder]
    skipped: list[BulkSkipped]
    from_stock: list[RfqFromStock] = []


class AddToOrderRequest(BaseModel):
    order_id: UUID


class OpenOrder(BaseModel):
    """A draft or sent RFQ to the request's vendor that it could join."""

    id: UUID
    name: str | None
    state: str
    date_order: date_type
    line_count: int
    amount_total: Decimal


# ── Study expenses (step 5) ───────────────────────────────────────────────────


class StudyExpenseSummary(BaseModel):
    """One study's money through its item requests. `requested` is not yet
    on any order, `committed` is on an RFQ, `ordered` is on a confirmed order
    (the only figure that is spend), `invoiced` is posted vendor bills against
    those lines, `variance` is ordered minus invoiced. `from_stock` is what
    the study takes off the shelf instead of buying (stock first), at the
    request's unit price."""

    study_id: UUID
    study_number: str | None
    study_title: str
    study_state: str | None
    request_count: int
    requested: Decimal
    committed: Decimal
    ordered: Decimal
    invoiced: Decimal
    variance: Decimal
    from_stock: Decimal = Decimal("0")


class StudyExpenseCategory(BaseModel):
    category: str
    request_count: int
    requested: Decimal
    committed: Decimal
    ordered: Decimal
    invoiced: Decimal
    variance: Decimal
    from_stock: Decimal = Decimal("0")


class StudyExpenseLine(BaseModel):
    request_id: UUID
    name: str
    state: ItemRequestState
    state_label: str
    product_name: str
    category: str
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    from_stock: Decimal = Decimal("0")
    purchase_order_id: UUID | None
    purchase_order_name: str | None
    purchase_order_state: str | None
    invoiced: Decimal
    requester_name: str | None
    date_needed: date_type


class StudyExpenseDetail(StudyExpenseSummary):
    by_category: list[StudyExpenseCategory]
    lines: list[StudyExpenseLine]


# ── Animal orders ─────────────────────────────────────────────────────────────

_TAGS_HELP = (
    "Characteristics as tags: weight or age bands, 'JVC'. Blank tags and "
    "repeats are dropped."
)


class AnimalOrderCreate(BaseModel):
    """Odoo's one form: the study director's part, and the Animal Orderer's,
    which only an Animal Orderer may fill (Nii, 2026-10-22: "match odoo").
    Species, strain, duration, director and study start are filled from the
    study on the form; the server takes whatever is sent."""

    study_id: UUID
    study_director_id: UUID
    species_id: UUID
    strain_id: UUID
    male_count: int = Field(default=0, ge=0, le=100000)
    female_count: int = Field(default=0, ge=0, le=100000)
    male_characteristics: list[str] = Field(
        default_factory=list, description=_TAGS_HELP
    )
    female_characteristics: list[str] = Field(
        default_factory=list, description=_TAGS_HELP
    )
    duration_id: UUID | None = None
    date_needed: date_type
    date_release: date_type | None = None
    date_study_start: date_type | None = None
    # The Animal Orderer's part.
    request_number: str | None = Field(default=None, max_length=64)
    room_id: UUID | None = None
    date_scheduled_arrival: date_type | None = None


class AnimalOrderUpdate(BaseModel):
    """Either part. The study director's fields are refused once the item
    request exists; the Animal Orderer's need `animal_order`."""

    study_director_id: UUID | None = None
    species_id: UUID | None = None
    strain_id: UUID | None = None
    male_count: int | None = Field(default=None, ge=0, le=100000)
    female_count: int | None = Field(default=None, ge=0, le=100000)
    male_characteristics: list[str] | None = None
    female_characteristics: list[str] | None = None
    duration_id: UUID | None = None
    date_needed: date_type | None = None
    date_release: date_type | None = None
    date_study_start: date_type | None = None
    # The Animal Orderer's part.
    request_number: str | None = Field(default=None, max_length=64)
    room_id: UUID | None = None
    date_scheduled_arrival: date_type | None = None


class AnimalOrderItemRequestCreate(BaseModel):
    """Odoo's Animal Orderer created the request with the strain's default
    product; Kamilora's strains have none, so the product is picked (decision A2).
    Quantity, date needed, study and "create the PO on approval" come from the
    order, as Odoo's context passed them."""

    product_id: UUID
    vendor_id: UUID | None = Field(default=None, description=_VENDOR_HELP)
    unit_price: Decimal | None = Field(
        default=None, ge=0, decimal_places=6, description=_PRICE_HELP
    )


class AnimalOrderResponse(BaseModel):
    id: UUID
    study_id: UUID
    study_number: str | None
    study_title: str | None
    # Read from the study, as Odoo's related field ("GLP (Set by Study Details)").
    is_glp: bool
    study_director_id: UUID | None
    study_director_name: str | None
    species_id: UUID
    species_label: str | None
    strain_id: UUID
    strain_label: str | None
    male_count: int
    female_count: int
    male_characteristics: list[str]
    female_characteristics: list[str]
    duration_id: UUID | None
    duration_label: str | None
    date_needed: date_type
    date_release: date_type | None
    date_study_start: date_type | None
    request_number: str | None
    room_id: UUID | None
    room_name: str | None
    date_scheduled_arrival: date_type | None
    item_request_id: UUID | None
    item_request_name: str | None
    # From the request and its order: Odoo's "Source", "PO Number", "Animal
    # Orderer" (the request's creator) and "Date Item Request Created".
    vendor_name: str | None
    purchase_order_name: str | None
    animal_orderer_name: str | None
    item_request_created_at: datetime | None
    created_by_name: str | None
    created_at: datetime | None
    # Odoo's seven statuses, read from the item request every time.
    state: str
    status_label: str
    can_edit: bool
    can_edit_orderer: bool
    can_raise_request: bool
    can_delete: bool


class ProductSuggestion(BaseModel):
    """The product last used on an order of the same strain, if any."""

    product_id: UUID
    display_name: str


class AnimalOrderColumn(BaseModel):
    state: str
    label: str
    count: int


class AnimalOrderCounts(BaseModel):
    """The Animal Ordering board's column headers, in Odoo's order."""

    columns: list[AnimalOrderColumn]
    total: int
