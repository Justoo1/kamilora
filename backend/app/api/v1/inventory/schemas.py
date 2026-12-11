from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .models import (
    LocationUsage,
    MoveOriginKind,
    PickingState,
    PickingTypeCode,
    StockCountState,
    TransitLeg,
)

# ── Locations ─────────────────────────────────────────────────────────────────


class StockLocationCreate(BaseModel):
    """A shelf, bay or room: always an internal location.

    View and transit locations are the system's own — the warehouse root that
    groups the tree, and the "In transit" hop of a two-step transfer — and are
    seeded, never made by hand. Offering them on the form gave people a choice
    with no use, so the only type accepted here is internal.
    """

    name: str
    usage: LocationUsage = LocationUsage.internal
    location_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _trim_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name is required.")
        return v

    @field_validator("usage")
    @classmethod
    def _internal_only(cls, v: LocationUsage) -> LocationUsage:
        if v != LocationUsage.internal:
            raise ValueError("Only shelves can be created here.")
        return v


class StockLocationUpdate(BaseModel):
    # No `usage`: a location keeps the type it was made with. Turning the
    # warehouse root or the transit hop into a shelf would break the tree.
    name: str | None = None
    location_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _trim_name(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("Name is required.")
        return v


class StockLocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    complete_name: str | None
    usage: LocationUsage
    location_id: UUID | None
    company_id: UUID | None
    is_seed: bool = False
    # True for the shared virtual endpoints (company_id IS NULL) — every tenant
    # reads them, none may write them. Drives the read-only state in the UI.
    is_shared: bool = False


# ── Warehouse (read-only in this cut — created by the seed) ───────────────────


class StockWarehouseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    code: str
    is_default: bool
    view_location_id: UUID | None
    lot_stock_id: UUID | None
    wh_input_stock_loc_id: UUID | None
    in_type_id: UUID | None
    out_type_id: UUID | None


class StockWarehouseCreate(BaseModel):
    """Creating one of these scaffolds its locations and operation types.

    Only a name and a code are asked for, because everything else follows from
    them — the code names the location tree and prefixes every reference.
    """

    name: str
    code: str

    @field_validator("code")
    @classmethod
    def _clean_code(cls, v: str) -> str:
        v = (v or "").strip().upper()
        if not v:
            raise ValueError("A warehouse needs a code.")
        return v


class StockWarehouseUpdate(BaseModel):
    name: str | None = None
    code: str | None = None
    # Setting this true demotes whichever warehouse was default before — there
    # is only ever one.
    is_default: bool | None = None


# ── Picking types (read-only in this cut — created by the seed) ───────────────


class StockPickingTypeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    code: PickingTypeCode
    sequence: int
    # The middle segment of a reference: "WH/IN/00001".
    sequence_code: str = "IN"
    # How many references this type has already issued. Read-only — editing it
    # would renumber documents that already exist.
    sequence_number: int = 0
    # Does a transfer of this type travel in two steps (NAP-188)? Internal
    # types only — a receipt already has a virtual counterparty at one end.
    two_step: bool = False
    warehouse_id: UUID | None
    warehouse_name: str | None = None
    default_location_src_id: UUID | None
    default_location_dest_id: UUID | None


class OperationTypeOverview(BaseModel):
    """One Overview card (NAP-157).

    Three counts per operation type, all restricted to transfers that are still
    open. The three definitions, since the UI is read against them:

    * ``process_count``   — ``state IN (draft, confirmed)``. Draft counts: an
      unconfirmed transfer is still work sitting on someone's desk, and the
      landing page is where it should be visible.
    * ``late_count``      — open, and scheduled before **today**, by calendar
      day rather than by clock. ``scheduled_date`` defaults to ``now()``, so a
      to-the-second comparison would mark a receipt late the instant it was
      created.
    * ``backorder_count`` — open, and ``backorder_id IS NOT NULL``. Restricted
      to open ones deliberately: counting every backorder ever created gives a
      number that only ever grows, which is a statistic, not a workload.
    """

    picking_type_id: UUID
    name: str
    code: PickingTypeCode
    warehouse_name: str | None = None
    process_count: int
    late_count: int
    backorder_count: int


class StockPickingTypeCreate(BaseModel):
    name: str
    code: PickingTypeCode
    warehouse_id: UUID
    sequence: int = 0
    # Null means "unstated", which is not the same as False. An internal type
    # left unstated travels in two steps, because that is what the operation
    # actually is — goods leave one shelf, and some time later arrive at
    # another. Saying `false` outright still gets a one-step type.
    two_step: bool | None = None
    sequence_code: str = "IN"
    default_location_src_id: UUID | None = None
    default_location_dest_id: UUID | None = None


class StockPickingTypeUpdate(BaseModel):
    """``sequence_number`` can be moved forward, never backward.

    Forward is the migration case: references already ran to 4500 in the old
    system, so the next one here should be 4501 rather than 1. Nothing already
    issued is affected — a transfer's name is a stored string, fixed when it
    was created.

    Backward is the one genuinely dangerous direction. It re-issues a number
    that exists, and the collision surfaces as a failed transfer rather than a
    rejected edit, which is far too late to be useful.
    """

    name: str | None = None
    code: PickingTypeCode | None = None
    sequence: int | None = None
    two_step: bool | None = None
    sequence_code: str | None = None
    sequence_number: int | None = None
    default_location_src_id: UUID | None = None
    default_location_dest_id: UUID | None = None


# ── Stock quants (on-hand) ────────────────────────────────────────────────────


class StockQuantResponse(BaseModel):
    """One Physical Inventory row: this much of this product, at this location."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    product_id: UUID
    # Resolved for display so the list doesn't need a second round-trip.
    product_name: str
    product_default_code: str | None = None
    product_tmpl_id: UUID
    location_id: UUID
    location_name: str | None = None
    lot_id: UUID | None = None
    # The batch this row is, by name — Physical Inventory holds one row per
    # batch, and without the name two rows of the same product on the same
    # shelf are indistinguishable.
    lot_name: str | None = None
    lot_expiration_date: date | None = None
    quantity: Decimal
    reserved_quantity: Decimal
    # quantity - reserved. Equal to quantity in this cut (nothing reserves yet),
    # but exposed now so the column doesn't move when reservations land.
    available_quantity: Decimal
    # "9 batches + 497", or null when this product does not come in batches
    # (NAP-211). A reading of `quantity`, computed on the way out — units are
    # stored and batches are derived, always.
    quantity_packs: str | None = None
    in_date: datetime | None = None


class StockQuantSummary(BaseModel):
    """The header of Physical Inventory: every row the filter matches, summed.

    Separate from the page, because the page is fifty rows and the header
    speaks for all of them.
    """

    rows: int
    quantity: Decimal
    reserved_quantity: Decimal
    available_quantity: Decimal


class StockQuantGroup(BaseModel):
    """One product, or one location, with every row under it.

    Grouping is paged by group rather than by row, so a subtotal is always the
    whole group's — a group cut across two pages would otherwise show two
    different partial totals under the same heading.
    """

    key: UUID
    label: str
    quantity: Decimal
    reserved_quantity: Decimal
    available_quantity: Decimal
    rows: list[StockQuantResponse]


class ReservationHolder(BaseModel):
    """One document holding part of a quant's reserved quantity."""

    picking_id: UUID
    picking_name: str
    picking_type_code: PickingTypeCode
    state: PickingState
    partner_name: str | None = None
    # What the hold is FOR, when it is not a customer (NAP-219).
    #
    # A confirmed issue to a study IS a reservation for that study — confirm
    # reserves, validate consumes — so the stock is spoken for while the
    # document sits unvalidated. Naming the study or the room is what turns
    # "140 held by WH/OUT/00007" into an answer somebody can act on.
    study_id: UUID | None = None
    study_label: str | None = None
    room_id: UUID | None = None
    room_label: str | None = None
    quantity: Decimal


# ── Adjust & relocate (NAP-134) ───────────────────────────────────────────────


class QuantAdjustRequest(BaseModel):
    """What was actually counted on the shelf — a total, not a delta."""

    counted_quantity: Decimal

    @field_validator("counted_quantity")
    @classmethod
    def _non_negative(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError("Counted quantity cannot be negative.")
        return v


class QuantAdjustResponse(BaseModel):
    # None when the count was zero and the row was pruned.
    quant: StockQuantResponse | None = None
    # Signed: positive means stock was found, negative means it was written off.
    delta: Decimal


class QuantCountRequest(BaseModel):
    """Count a product in at a shelf, addressed by position not by row (NAP-182).

    Deliberately not keyed on a quant id: the whole point is that the row may
    not exist yet, because on-hand reaching zero deletes it.
    """

    product_id: UUID
    location_id: UUID
    lot_id: UUID | None = None
    counted_quantity: Decimal

    @field_validator("counted_quantity")
    @classmethod
    def _non_negative(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError("Counted quantity cannot be negative.")
        return v


class QuantRelocateRequest(BaseModel):
    location_dest_id: UUID
    # Omit to move the whole quant.
    quantity: Decimal | None = None


class QuantRelocateResponse(BaseModel):
    # None when the source emptied and was pruned.
    source_quant: StockQuantResponse | None = None
    destination_quant: StockQuantResponse | None = None
    quantity: Decimal


# ── Receipts: pickings, moves, move lines ─────────────────────────────────────


class StockMoveLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    move_id: UUID
    product_id: UUID
    product_name: str
    # What actually arrived. This is the number Validate acts on.
    qty_done: Decimal
    # The same figure in batches, null when the product does not come in them
    # (NAP-211). Derived on the way out; units remain the stored truth.
    qty_done_packs: str | None = None
    # What this line is holding right now (NAP-189). Lives on the line, not the
    # move, because a move split across batches holds a different amount against
    # each — and because releasing is driven by this stored figure rather than
    # by recomputing what the line "should" hold.
    #
    # The move carries a total of the same thing. Both are needed: the total is
    # what a shortfall is measured against, the per-line figure is what the
    # Operations tab shows and what a release gives back.
    reserved_qty: Decimal = Decimal("0")
    location_id: UUID
    # Both ends are named so the Operations tab can show whichever is ours:
    # the destination on a receipt, the source on a delivery.
    location_name: str | None = None
    location_dest_id: UUID
    location_dest_name: str | None = None
    lot_id: UUID | None = None
    # Resolved so the Operations tab reads "A-100" rather than a UUID (NAP-186).
    lot_name: str | None = None
    lot_expiration_date: date | None = None
    lot_expired: bool = False


class StockMoveLineUpdate(BaseModel):
    """Only the fields an operator edits on the Operations tab.

    Which location matters depends on direction — a receipt sets where goods
    land, a delivery sets which shelf they're picked from. Either field is
    accepted and applied to whichever end is genuinely ours.

    ``unit_cost`` is a property of the move rather than the line — one product,
    one price — but it is edited from the same row, so it is accepted here and
    applied to the parent move (NAP-140).
    """

    qty_done: Decimal | None = None
    unit_cost: Decimal | None = None
    # Set the batch on this line (NAP-186). `lot_name` creates it if new, which
    # is how a batch first enters on a receipt; `lot_id` picks an existing one.
    # Sending an explicit null on `lot_id` clears it.
    lot_id: UUID | None = None
    lot_name: str | None = None
    # The date on the carton, typed on the same row as the batch number
    # (NAP-209). The whole point of holding expiry per batch is that a second
    # delivery of the same product with a different date is just another batch —
    # and that only works if the date can be entered where the batch is, rather
    # than on a second screen afterwards.
    lot_expiration_date: date | None = None
    location_id: UUID | None = None
    location_dest_id: UUID | None = None

    @field_validator("qty_done")
    @classmethod
    def _non_negative(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < 0:
            raise ValueError("Quantity cannot be negative.")
        return v

    @field_validator("unit_cost")
    @classmethod
    def _cost_non_negative(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < 0:
            raise ValueError("Unit cost cannot be negative.")
        return v


class StockMoveUpdate(BaseModel):
    """Demand — what was asked for, as opposed to what turned up.

    Separate from ``StockMoveLineUpdate`` because the two belong to different
    rows: demand is the move's, the done figure is its lines'. One product may
    arrive as three batches, and those three lines share one demand.
    """

    product_uom_qty: Decimal | None = None

    @field_validator("product_uom_qty")
    @classmethod
    def _non_negative(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < 0:
            raise ValueError("Demand cannot be negative.")
        return v


class StockMoveCreate(BaseModel):
    product_id: UUID
    product_uom_qty: Decimal
    # The batch, when the whole line is one (NAP-186). `lot_name` creates it if
    # new — receiving is where batches enter, and sending someone to another
    # screen first would be two screens for one action. Split across several
    # batches by adding lines afterwards.
    lot_id: UUID | None = None
    lot_name: str | None = None
    # The date on the carton, typed on the same row as the batch number
    # (NAP-209). The whole point of holding expiry per batch is that a second
    # delivery of the same product with a different date is just another batch —
    # and that only works if the date can be entered where the batch is, rather
    # than on a second screen afterwards.
    lot_expiration_date: date | None = None
    # What a unit is worth on this movement (NAP-140). Omit to take the
    # product's current cost, which is the usual case.
    unit_cost: Decimal | None = None
    # Our shelf for this line. Falls back to the picking's own internal end
    # when omitted — destination for a receipt, source for a delivery.
    location_id: UUID | None = None
    location_dest_id: UUID | None = None
    # What this stock is being used for (NAP-213). Both may be set — reagent
    # drawn for study NAP-8841 in Room 204 answers two different questions, and
    # a report on either one wants the row. Neither is a location; the goods go
    # to the Consumption virtual endpoint and these say why.
    study_id: UUID | None = None
    room_id: UUID | None = None
    # What unit `product_uom_qty` is expressed in (NAP-211).
    #
    # "units" is the default and the only thing stored. "batches" means the
    # figure above is a batch count and the server multiplies it by the
    # product's batch size before anything else sees it — the conversion
    # happens once, at this boundary, and the stock engine is never told a
    # batch existed. A product with no batch size is a 422 rather than a
    # guess.
    qty_unit: Literal["units", "batches"] = "units"

    @field_validator("product_uom_qty")
    @classmethod
    def _non_negative(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError("Demand cannot be negative.")
        return v

    @field_validator("unit_cost")
    @classmethod
    def _cost_non_negative(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < 0:
            raise ValueError("Unit cost cannot be negative.")
        return v


class StockMoveResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    product_id: UUID
    product_name: str
    product_default_code: str | None = None
    product_tmpl_id: UUID
    # Demand — what was ordered. Never changed by validation.
    product_uom_qty: Decimal
    # Derived from the move's lines.
    quantity_done: Decimal
    # What a unit is worth on this movement (NAP-140). Null on moves that
    # predate valuation.
    unit_cost: Decimal | None = None
    # The same two figures read back in batches, null when the product does
    # not come in them (NAP-211). Separate readings because "5 batches
    # ordered, 4 batches + 200 shipped" is what a shortfall needs to say.
    demand_packs: str | None = None
    done_packs: str | None = None
    location_id: UUID
    location_dest_id: UUID
    # What this stock was used for, and the label to show for it (NAP-213).
    # The names are carried on the response so a list does not fetch a study
    # per row; both are null on the great majority of movements.
    study_id: UUID | None = None
    study_label: str | None = None
    room_id: UUID | None = None
    room_label: str | None = None
    state: PickingState
    # True when this product is counted; an untracked one completes its move
    # without ever producing a quant.
    is_tracked: bool = True
    # none / lot / serial, from the product (NAP-186). The UI needs the mode,
    # not just a boolean: a serial line is held to 1 and a lot line is not.
    tracking: str = "none"
    # How much of the shelf this move is holding while the delivery is open
    # (NAP-189). Zero on everything that does not reserve.
    reserved_qty: Decimal = Decimal("0")
    # Which half of a two-step journey this move is, or null on a one-step
    # transfer (NAP-188). A two-step transfer holds a `send` and a `receive`
    # move per product, plus a reversal move for every undo, and the screen
    # showed all of them at once — the same product three or four times over,
    # with no way to tell which row was the one to act on.
    transit_leg: TransitLeg | None = None
    move_lines: list[StockMoveLineResponse] = []


class StockPickingCreate(BaseModel):
    origin: str | None = Field(None, max_length=128)
    partner_id: UUID | None = None
    # Which warehouse this belongs to, via its operation type (NAP-142). Omit
    # and the default warehouse's type is used, which is what a single-warehouse
    # tenant always wants.
    picking_type_id: UUID | None = None
    scheduled_date: datetime | None = None
    # Who is answerable for the transfer. Omitted means whoever is creating it,
    # which is Odoo's default and right nearly always; naming someone else is
    # the case where a supervisor opens the document on an operator's behalf.
    user_id: UUID | None = None
    # Our shelf. Defaults to the operation type's own internal end: WH/Stock as
    # a receipt's destination, or as a delivery's source. An internal transfer
    # has two of ours, so there both fields are read.
    location_id: UUID | None = None
    location_dest_id: UUID | None = None
    moves: list[StockMoveCreate] = []


class StockPickingUpdate(BaseModel):
    origin: str | None = Field(None, max_length=128)
    partner_id: UUID | None = None
    user_id: UUID | None = None
    scheduled_date: datetime | None = None
    location_id: UUID | None = None
    location_dest_id: UUID | None = None


class StockPickingListItem(BaseModel):
    """Lean row for the Receipts / Deliveries board."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    origin: str | None = None
    partner_id: UUID | None = None
    partner_name: str | None = None
    # Who is answerable for this transfer — Odoo's "Responsible".
    user_id: UUID | None = None
    user_name: str | None = None
    picking_type_code: PickingTypeCode
    state: PickingState
    scheduled_date: datetime | None = None
    date_done: datetime | None = None
    # Both ends, so each board can show whichever is ours: the destination on
    # the receipts board, the source on deliveries.
    location_id: UUID
    location_name: str | None = None
    location_dest_id: UUID
    location_dest_name: str | None = None
    backorder_id: UUID | None = None
    move_count: int = 0
    # The study or room an issue is for (NAP-213), when there is one: an
    # issue has no partner, so this is who the board names on its row instead.
    issued_for: str | None = None
    # The purchase order a receipt was raised from, through the link rather
    # than the free-text `origin`, so a screen can open it.
    purchase_order_id: UUID | None = None
    purchase_order_name: str | None = None


class StockPickingResponse(StockPickingListItem):
    picking_type_id: UUID
    backorder_name: str | None = None
    # The validated transfer this one sends back, and anything sent back from
    # it (NAP-184). Both directions, so the chain is walkable from either end.
    return_of_id: UUID | None = None
    return_of_name: str | None = None
    returned_by: list[str] = []
    # Whether a return could still send anything back. When it could not and an
    # unvalidated return is what holds the rest, that return — so the screen can
    # grey the action out with the reason instead of failing after the click.
    returnable: bool = False
    pending_return_id: UUID | None = None
    pending_return_name: str | None = None
    # Two-step transfers only (NAP-188). Net figures derived from the moves —
    # sent minus un-sent — never stored, because an undo is a second movement
    # rather than an edit of the first.
    two_step: bool = False
    qty_sent: Decimal = Decimal("0")
    qty_received: Decimal = Decimal("0")
    qty_in_transit: Decimal = Decimal("0")
    # Who actually validated this transfer (NAP-180), as distinct from
    # `user_id`/`user_name` above, which are Responsible — who is *answerable*
    # for it. Derived from the moves rather than stored: they are all stamped
    # in one Validate call, so any done move answers for the document.
    #
    # Read-only by construction. There is no field to edit, because the value
    # is a record of something that happened, not a choice anyone makes.
    validated_by_id: UUID | None = None
    validated_by_name: str | None = None
    # The journal entry this transfer posted, if any (NAP-140). Every move on
    # the transfer shares one entry, so this is a single value rather than a
    # list — and it's what makes an entry navigable from the document.
    account_move_id: UUID | None = None
    account_move_name: str | None = None
    # The source document as a file, when it was given that way rather than as
    # a reference typed into `origin`. Both may be set; neither is required.
    origin_document: str | None = None
    origin_document_name: str | None = None
    moves: list[StockMoveResponse] = []


# ── Validate ──────────────────────────────────────────────────────────────────


class ValidateRequest(BaseModel):
    """``create_backorder`` is a three-state answer, and that's deliberate.

    None  — "I haven't been asked yet". If anything is short the server stops
            and reports what's missing so the UI can raise the prompt.
    True  — complete what arrived and open a new draft for the shortfall.
    False — complete what arrived and write the rest off.
    """

    create_backorder: bool | None = None


class BackorderShortfall(BaseModel):
    product_id: UUID
    product_name: str
    demand: Decimal
    done: Decimal
    missing: Decimal


class ValidateResponse(BaseModel):
    # "done" — the picking completed. "backorder_required" — nothing was
    # committed; the caller must re-send with an explicit create_backorder.
    status: str
    picking: StockPickingResponse | None = None
    backorder: StockPickingListItem | None = None
    shortfall: list[BackorderShortfall] = []


# ── Settings (per-tenant singleton) ───────────────────────────────────────────


class InventorySettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    storage_locations: bool
    # The tenant-wide expiry warning window (NAP-208). None means nobody has
    # decided, and the built-in 30 days applies.
    expiry_horizon_days: int | None = None


class InventorySettingsUpdate(BaseModel):
    storage_locations: bool | None = None
    # Explicit null clears it back to the built-in default, which is a
    # different request from not sending the field at all.
    expiry_horizon_days: int | None = Field(default=None, ge=0, le=3650)


# ── Stock valuation config (NAP-139) ──────────────────────────────────────────
# Configuration only. Nothing here posts anything — NAP-140 is what reads these
# columns and writes journal entries. A tenant that leaves valuation off is
# unaffected by every line of it.


class ValuationAccountOption(BaseModel):
    """One row for the account pickers.

    Served from inventory rather than accounting deliberately: this screen is
    gated on inventory `configure`, and an Inventory Manager without accounting
    rights must still be able to populate its own dropdowns. Same `accounts`
    table, same rows — just not a second gate to trip over.
    """

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    code: str
    name: str
    # Shown in the picker so "which account is the asset one" is answerable
    # without leaving the screen.
    type: str


class CategoryValuationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    complete_name: str | None = None
    stock_valuation: bool = False
    stock_valuation_account_id: UUID | None = None
    stock_input_account_id: UUID | None = None
    stock_output_account_id: UUID | None = None
    stock_expense_account_id: UUID | None = None
    # NAP-141 — where a bill's price variance goes. Optional: a seeded
    # company-wide account is used when a category doesn't name its own.
    stock_price_difference_account_id: UUID | None = None


class ValuationReportLine(BaseModel):
    """One product's on-hand position, in quantity and in money."""

    product_id: UUID
    product_name: str
    category_id: UUID | None = None
    category_name: str | None = None
    quantity: Decimal
    unit_cost: Decimal
    value: Decimal


class ValuationReportCategory(BaseModel):
    category_id: UUID | None = None
    category_name: str
    value: Decimal


class ValuationReport(BaseModel):
    """On-hand value, and whether it agrees with the ledger.

    ``difference`` is the number worth looking at: stock value and the Stock
    Valuation account should be the same figure arrived at two different ways,
    so any gap means something posted that shouldn't have, or didn't that
    should have. It's surfaced rather than hidden for exactly that reason.
    """

    lines: list[ValuationReportLine] = []
    by_category: list[ValuationReportCategory] = []
    # The company's whole valued position — what the reconciliation below is
    # about. Unaffected by any category filter, deliberately: Stock Valuation
    # is one account balance for the company and cannot be sliced, so a
    # filtered total compared against it would show a difference that is pure
    # arithmetic (NAP-214).
    total_value: Decimal
    # What the lines actually on screen add up to. Equal to `total_value` when
    # nothing is filtered, so the UI shows it only when a filter is on.
    selection_value: Decimal = Decimal("0")
    # Balance of the Stock Valuation account(s) the valued categories point at.
    account_balance: Decimal
    difference: Decimal
    # False when categories disagree about which account they value into, in
    # which case a single balance can't be compared against a single total.
    reconcilable: bool = True
    # The reconciliation for the filtered categories only — null when nothing
    # is filtered. The account side is the sum of what each of those products'
    # movements posted to the valuation account (StockMove.valuation_amount),
    # which is the only per-category reading the ledger allows: a journal entry
    # sums a transfer's products together.
    selection_account_balance: Decimal | None = None
    selection_difference: Decimal | None = None
    # Posted movements in the selection with no share recorded: older ones on
    # transfers that mixed categories, which the backfill cannot divide from
    # the ledger. Non-zero means the filtered account figure is short by
    # whatever they posted — said, not hidden.
    selection_unsplit_moves: int = 0


class ReconciliationLine(BaseModel):
    """One movement that hasn't been fully billed or invoiced yet."""

    stock_move_id: UUID
    picking_id: UUID
    picking_name: str
    # "input" — goods received, not yet billed. "output" — goods delivered,
    # not yet invoiced.
    kind: str
    # A return reverses a receipt or delivery: what it leaves outstanding is
    # owed back to us, so its quantity and value are negative and net against
    # its side, and a credit note — not a bill or invoice — settles it.
    is_return: bool = False
    partner_id: UUID | None = None
    partner_name: str | None = None
    product_id: UUID
    product_name: str
    quantity_moved: Decimal
    quantity_settled: Decimal
    quantity_outstanding: Decimal
    unit_cost: Decimal
    value_outstanding: Decimal
    date_done: datetime | None = None
    # From the date the goods moved, not the document date.
    age_days: int | None = None


class ReconciliationPartner(BaseModel):
    partner_id: UUID | None = None
    partner_name: str
    input_value: Decimal
    output_value: Decimal


class ReconciliationPartnerRow(ReconciliationPartner):
    """One partner in the summary view, with enough to decide who to chase."""

    input_lines: int = 0
    output_lines: int = 0
    # The oldest outstanding line's age — how long this partner has been
    # waiting on paperwork, not how much.
    oldest_age_days: int | None = None


class ReconciliationSummary(BaseModel):
    """Both sides' totals under the current filters — the page's header."""

    input_total: Decimal
    output_total: Decimal
    input_lines: int
    output_lines: int


class ReconciliationReport(BaseModel):
    """What's still sitting in Stock Input and Stock Output.

    Empty when everything that moved has been billed or invoiced — which is
    also when both accounts should read zero. That is the check this report
    exists to make possible.
    """

    lines: list[ReconciliationLine] = []
    by_partner: list[ReconciliationPartner] = []
    input_total: Decimal
    output_total: Decimal


class CategoryValuationUpdate(BaseModel):
    """Every field optional, and ``None`` genuinely means "clear it".

    Read with ``exclude_unset``, so omitting a field leaves it alone while
    sending ``null`` unsets the account — the two have to stay distinguishable
    or the screen could never remove an account it once set.
    """

    stock_valuation: bool | None = None
    stock_valuation_account_id: UUID | None = None
    stock_input_account_id: UUID | None = None
    stock_output_account_id: UUID | None = None
    stock_expense_account_id: UUID | None = None
    stock_price_difference_account_id: UUID | None = None


# ── Product Moves report (NAP-171) ────────────────────────────────────────────


class StockMoveHistoryItem(BaseModel):
    """One row of the Product Moves history — Odoo's `stock.move.line` tree.

    A line, not a move: ``quantity`` is ``qty_done``, what actually moved, not
    what was asked for. See ``moves.py`` for where Date and Reference come from
    on a movement that has no transfer document.
    """

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    move_id: UUID
    # Validated-on date when there is one, recorded-on date otherwise.
    date: datetime | None = None
    # The transfer's reference, or why the movement happened when there is no
    # transfer ("Adjustment", "Relocation").
    reference: str | None = None
    # Null for adjustments and relocations — nothing to navigate to.
    picking_id: UUID | None = None
    picking_type_id: UUID | None = None
    picking_type_name: str | None = None
    picking_type_code: PickingTypeCode | None = None
    origin_kind: MoveOriginKind | None = None
    product_id: UUID
    product_name: str
    product_default_code: str | None = None
    quantity: Decimal
    location_id: UUID
    location_name: str | None = None
    location_dest_id: UUID
    location_dest_name: str | None = None
    # Who each side actually is when it is not one of our shelves: the vendor
    # or customer off the transfer, or the study or room stock was issued to.
    # Null on our own locations and when the transfer named nobody.
    location_party: str | None = None
    location_dest_party: str | None = None
    state: PickingState
    # Who caused the movement (NAP-180). Null on anything that hasn't moved
    # stock yet, and on every row recorded before the column existed — a blank
    # is the honest answer there, not a placeholder.
    user_id: UUID | None = None
    user_name: str | None = None
    # Who is ANSWERABLE for the transfer this line belongs to — Odoo's
    # Responsible, and a different question from who acted. The pair exists
    # because `user_id` above is null until something actually moves, which
    # left every draft and cancelled row naming nobody at exactly the point
    # somebody needs chasing.
    #
    # Null on an adjustment or a relocation: those have no transfer, so there
    # is nobody answerable for them — they happened or they did not.
    responsible_id: UUID | None = None
    responsible_name: str | None = None
    lot_id: UUID | None = None


class ExpiringBatchRow(BaseModel):
    """One batch worth chasing — expiring soon, or already gone, with stock
    still on it."""

    lot_id: UUID
    lot_name: str
    product_name: str
    expires_on: date
    quantity: Decimal
    # Negative once it has passed. Sent rather than left to the client so every
    # surface counts the same day the digest email did.
    days_left: int
    expired: bool
    # Which warning window put this row on the list (NAP-208). Sent so a screen
    # can explain why a batch 84 days out is being flagged — without it, a
    # six-month category looks like a bug to anyone who remembers 30.
    horizon_days: int


class ExpiringBatchSummary(BaseModel):
    """What the overview card needs, without listing every row twice.

    There is deliberately no single ``within_days`` any more: with a horizon
    per category there is no one number the card could honestly print, and a
    header that said "within 30 days" over a row flagged at 180 would be a lie
    the UI told on the API's behalf.
    """

    total: int
    expired: int
    rows: list[ExpiringBatchRow] = []
    # Set only when the caller forced one window across every batch, so the
    # screen can say "showing everything inside 90 days" rather than guessing.
    forced_within_days: int | None = None


# ── Stock counts (NAP-181) ────────────────────────────────────────────────────


class StockCountLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    product_id: UUID
    product_name: str
    product_default_code: str | None = None
    lot_id: UUID | None = None
    # Named, not just referenced — a lot-tracked product has one line per batch
    # and without this they are indistinguishable on screen (NAP-186).
    lot_name: str | None = None
    lot_expiration_date: date | None = None
    lot_expired: bool = False
    # What the system claimed when the line was added — a snapshot, so the
    # discrepancy means "against what I was told", not "against now".
    system_quantity: Decimal
    # None means not counted yet, which is NOT the same as counting zero.
    counted_quantity: Decimal | None = None
    # counted - system. None while the line is uncounted, because there is no
    # difference to state yet.
    discrepancy: Decimal | None = None


class StockCountListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    location_id: UUID
    location_name: str | None = None
    state: StockCountState
    user_id: UUID | None = None
    user_name: str | None = None
    applied_by_id: UUID | None = None
    applied_by_name: str | None = None
    date_done: datetime | None = None
    line_count: int = 0
    # How many lines still have no figure entered. What the board shows as
    # progress, and what makes "is this sheet finished" answerable at a glance.
    uncounted_count: int = 0


class StockCountResponse(StockCountListItem):
    lines: list[StockCountLineResponse] = []


class StockCountCreate(BaseModel):
    """Open a sheet for one location.

    ``add_all_products`` fills it with everything currently on hand there, which
    is the ordinary way to start. Products holding none of it can still be added
    line by line afterwards — that is exactly what NAP-182 made possible, and a
    count that could not record "we found some" would not be a count.
    """

    location_id: UUID
    add_all_products: bool = True
    # Explicit lines, whether or not the location holds any of them today.
    product_ids: list[UUID] = []


class StockCountLineCreate(BaseModel):
    product_id: UUID
    lot_id: UUID | None = None
    counted_quantity: Decimal | None = None

    @field_validator("counted_quantity")
    @classmethod
    def _non_negative(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < 0:
            raise ValueError("Counted quantity cannot be negative.")
        return v


class StockCountLineUpdate(BaseModel):
    """``counted_quantity`` is explicitly nullable — clearing it un-counts the
    line, which is how a counter undoes a figure typed on the wrong row."""

    counted_quantity: Decimal | None = None

    @field_validator("counted_quantity")
    @classmethod
    def _non_negative(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < 0:
            raise ValueError("Counted quantity cannot be negative.")
        return v


class StockCountApplyResponse(BaseModel):
    count: StockCountResponse
    # How many lines actually moved stock. Lines counted at the figure the
    # system already held change nothing, and lines never counted are skipped.
    adjusted_count: int
    skipped_count: int


# ── Reordering rules (NAP-158) ────────────────────────────────────────────────


class ReorderRuleCreate(BaseModel):
    product_id: UUID
    location_id: UUID
    min_qty: Decimal = Decimal("0")
    # Optional "top back up to". Suggests how much to order; orders nothing.
    max_qty: Decimal | None = None


class ReorderRuleUpdate(BaseModel):
    """Thresholds only.

    Product and location are deliberately not editable: changing either would
    make it a different rule while keeping its id. Delete and set the right one.
    """

    min_qty: Decimal | None = None
    max_qty: Decimal | None = None


class ReorderRuleSummary(BaseModel):
    """The rules screen's header: every matching rule, not one page."""

    rows: int
    below: int


class StockAlert(BaseModel):
    """A product a stock movement has left short (Nii, 2026-10-20): below a
    reordering rule's minimum, or with nothing left on any shelf."""

    kind: Literal["below_minimum", "out_of_stock"]
    product_id: UUID
    product_name: str
    # The rule's shelf, for a minimum; none when the product is out everywhere.
    location_name: str | None = None
    on_hand: Decimal
    min_qty: Decimal | None = None


class ReorderRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    product_id: UUID
    product_name: str
    product_default_code: str | None = None
    location_id: UUID
    location_name: str | None = None
    min_qty: Decimal
    max_qty: Decimal | None = None
    # Read at request time, never stored — on-hand changes on every movement,
    # so a cached figure would be wrong more often than right. Counts this
    # location and everything beneath it.
    on_hand: Decimal
    below_minimum: bool
    # What to order to clear the shortfall: up to max_qty when one is set,
    # otherwise just back to the minimum. Zero when the rule is met.
    suggested_order_qty: Decimal
    # Outstanding demand on open receipts heading for THIS rule's location
    # (NAP-192), so the row can read "45 to order, 20 already coming" rather
    # than sending someone to order stock that is on a van.
    #
    # Rolls up the tree exactly as `on_hand` does, and for the same reason: a
    # receipt for a bay is stock arriving at WH/Stock too, and stock heading for
    # some other bay is not arriving here at all. Counting per product alone
    # lets a rule sit quiet waiting for goods that are going elsewhere.
    inbound_qty: Decimal = Decimal("0")


# ── Replenishment (NAP-192) ───────────────────────────────────────────────────


class ReplenishmentSkip(BaseModel):
    """A rule that was passed over, and why.

    Reported rather than dropped. "Nothing happened" with no reason is the
    failure mode of every automatic ordering screen anyone has ever used.
    """

    rule_id: UUID
    product_id: UUID
    product_name: str
    location_name: str | None = None
    needed: Decimal
    already_inbound: Decimal
    reason: str


class ReplenishmentOrder(BaseModel):
    """One RFQ that was raised in Purchase. Named so the screen can show it."""

    id: UUID
    name: str
    vendor_id: UUID
    vendor_name: str | None = None
    line_count: int
    total_qty: Decimal


class ReplenishmentResult(BaseModel):
    orders: list[ReplenishmentOrder] = []
    skipped: list[ReplenishmentSkip] = []


# ── Lots & serials (NAP-186) ──────────────────────────────────────────────────


class LotCreate(BaseModel):
    product_id: UUID
    name: str
    expiration_date: date | None = None
    ref: str | None = None


class LotUpdate(BaseModel):
    """Expiry and reference only.

    The number and the product are fixed once set — renaming a lot that stock
    points at would rewrite history that says batch A-100 arrived.
    """

    expiration_date: date | None = None
    ref: str | None = None


class LotSummary(BaseModel):
    """The register's header: every batch the filter matches, not one page."""

    rows: int
    expired: int


class LotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    product_id: UUID
    product_name: str
    product_default_code: str | None = None
    # none / lot / serial, from the product. Tells the UI whether to show a
    # quantity box or hold the line to 1.
    tracking: str
    expiration_date: date | None = None
    ref: str | None = None
    # Read at request time across internal locations, never stored.
    on_hand: Decimal
    # A flag, never a block — expired stock can still be moved.
    expired: bool = False
    days_to_expiry: int | None = None
    # How many units are in one batch of this product (NAP-211), copied onto
    # the row so a screen does not have to fetch the product to show it. Null
    # when nobody said, which is most products.
    units_per_batch: Decimal | None = None
    # `on_hand` read back in batches: "9 batches + 497". Computed at request
    # time, never stored — a batch count goes stale the first time somebody
    # takes three tips out of an open box. Null when the product has no size,
    # or when less than one full batch is left; "0 batches + 300" says less
    # than the number already did.
    on_hand_packs: str | None = None


class LotTraceabilityRow(BaseModel):
    """One movement this lot appeared in. Oldest first, unlike Product Moves."""

    model_config = ConfigDict(from_attributes=True)
    id: UUID
    date: datetime | None = None
    reference: str | None = None
    picking_id: UUID | None = None
    # Who it came from or went to — the answer to "which customers got this?"
    partner_name: str | None = None
    quantity: Decimal
    location_name: str | None = None
    location_dest_name: str | None = None
    state: PickingState | None = None
    user_name: str | None = None


class StockMoveLineCreate(BaseModel):
    """Add a line to an existing move — how a delivery is split across batches.

    The product is the move's; only how much, from where, and which lot vary.
    """

    qty_done: Decimal
    lot_id: UUID | None = None
    lot_name: str | None = None
    # The date on the carton, so a second batch arrives dated in the same
    # request that creates it (NAP-209).
    lot_expiration_date: date | None = None
    location_id: UUID | None = None
    location_dest_id: UUID | None = None
    # The line this batch was counted inside. A receipt starts with everything
    # on one line, so "20 arrived, 8 of them are batch B" has to take the 8 off
    # that line rather than report 28. Only what would push the move past its
    # demand comes off; a short delivery keeps the figure already typed.
    split_from_line_id: UUID | None = None

    @field_validator("qty_done")
    @classmethod
    def _positive(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("A line must move more than zero.")
        return v


# ── Scanning (NAP-187) ────────────────────────────────────────────────────────


class ScanResult(BaseModel):
    """What one scanned code turned out to be.

    Exact match only. A scan is not a search — a fuzzy hit would put the wrong
    product on a document at exactly the moment nobody re-reads the screen.
    """

    # Echoed back so an operator can see what the gun actually read. Half of
    # all failures are a mis-scan rather than a missing record.
    code: str
    kind: Literal["product", "lot", "location"]
    id: UUID
    label: str

    # Product and lot both name a product; a location names none.
    product_id: UUID | None = None
    # The TEMPLATE, because that is what the product page is routed by
    # (NAP-190). A scan that cannot open the product it just named would be a
    # strange thing to ship.
    product_tmpl_id: UUID | None = None
    product_name: str | None = None
    tracking: str | None = None
    default_code: str | None = None
    barcode: str | None = None
    # Archived products still resolve — the label is physically on the box —
    # but the caller should say so.
    archived: bool = False

    # Lot only.
    expiration_date: date | None = None
    expired: bool = False


# ── Reservations (NAP-189) ────────────────────────────────────────────────────


class ReservationShortfall(BaseModel):
    """One line that could not be filled from what is on the shelf.

    Partial is an ordinary answer — six of the ten are here. The delivery is
    confirmed holding six, and this says what is missing so someone can chase it.
    """

    product_id: UUID
    product_name: str
    wanted: Decimal
    reserved: Decimal
    short_by: Decimal
    location_name: str | None = None


class ReservationResponse(BaseModel):
    picking: StockPickingResponse
    shortfall: list[ReservationShortfall] = []
    # True when every line got everything it asked for.
    fully_reserved: bool = True
