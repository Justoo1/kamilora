"""Inventory foundations — locations, warehouse, picking types, settings (S1).

Ported from Odoo `stock/models/stock_location.py` and `stock_warehouse.py` in the
simplified model. Stock has to live somewhere: every later story (quants,
receipts, adjustments, deliveries) hangs off a location tree and an operation
type, so those land first.

Tenancy note — locations are the one place the platform's usual "company_id is
NOT NULL" rule bends. Odoo's supplier/customer/inventory endpoints are shared
across companies, and a move needs a counterpart location to balance against.
Those virtual rows carry ``company_id IS NULL`` and are readable by every
tenant but writable by none; everything a tenant actually owns is scoped hard.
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
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from core.model import BaseModel


class LocationUsage(str, enum.Enum):
    """The six Odoo location types (stock_location.py `usage`).

    Only ``internal`` (and later ``transit``) holds countable on-hand stock;
    ``view`` is structure-only and the rest are the virtual counterparts that
    make a move balance — goods come *from* a supplier location and go *to* a
    customer location rather than appearing from nowhere.
    """

    internal = "internal"
    view = "view"
    supplier = "supplier"
    customer = "customer"
    inventory = "inventory"
    transit = "transit"
    # Odoo's `production` counterpart, renamed: Kamilora manufactures nothing, and a
    # "Production" shelf would mislead every operator who saw it. Stock issued
    # to a study or a room lands here and is gone — it is not awaiting an
    # invoice, which is why settlement excludes it (NAP-213).
    #
    # Its own value rather than reusing `customer`: _seed_shared_locations keys
    # the global virtuals on usage, so sharing one would collide with Customers.
    consumption = "consumption"


class PickingTypeCode(str, enum.Enum):
    """Operation type — which direction goods travel (stock_picking.py)."""

    incoming = "incoming"
    outgoing = "outgoing"
    internal = "internal"


class MoveOriginKind(str, enum.Enum):
    """Why a move exists, when it isn't part of a transfer document (NAP-134).

    Receipts and deliveries hang off a picking and leave this null. Stock
    corrections have no document, so this is what tells them apart in history:
    an ``adjustment`` reconciles a count against reality, a ``relocation``
    carries stock from one internal location to another.
    """

    adjustment = "adjustment"
    relocation = "relocation"


class PickingState(str, enum.Enum):
    """Simplified picking/move lifecycle (NAP-133).

    Odoo's full machine adds waiting / partially_available / assigned around
    reservation. This cut keeps one reserving state rather than three:
    ``confirmed`` means the stock is held, whether all of it or only what was
    available (NAP-189). Partial availability is reported as a shortfall on the
    response instead of as its own state, because the operator needs the
    missing figures either way and a second state name does not supply them.

    Receipts and internal transfers never reserve, so for them this stays
    draft -> done, plus cancel.

    A picking's state is always DERIVED from its moves and never written
    directly; see ``services.recompute_picking_state``.
    """

    draft = "draft"
    confirmed = "confirmed"
    # Sent but not yet arrived (NAP-188). Only ever reached by a two-step
    # internal transfer; every other document goes draft -> done.
    in_transit = "in_transit"
    done = "done"
    cancel = "cancel"


class TransitLeg(str, enum.Enum):
    """Which half of a two-step transfer a move represents (NAP-188).

    NULL on every ordinary move, which is almost all of them.

    ``send`` and ``receive`` are the two legs. ``undo_send`` and
    ``undo_receive`` are their reversals — recorded as their own movements
    rather than by rewriting or deleting the originals, so the history reads
    "sent, un-sent, sent again" instead of quietly pretending the first attempt
    never happened. An undo that erases evidence is how stock records stop
    being trustworthy.

    Because reversals are additive, "has this been sent?" is a NET figure
    derived from the moves, never a stored flag.
    """

    send = "send"
    receive = "receive"
    undo_send = "undo_send"
    undo_receive = "undo_receive"


class StockCountState(str, enum.Enum):
    """A count sheet's lifecycle (NAP-181).

    Three reachable states and no more. inFlow has an "in review" step and Odoo
    has several; both were left out because a state nothing transitions through
    is dead code that reads as a feature — the lesson `cancel` taught on the
    picking, where the enum member, the derivation and even the UI chip existed
    for months with nothing able to set it.
    """

    draft = "draft"
    done = "done"
    cancel = "cancel"


class StockLocation(BaseModel):
    __tablename__ = "stock_locations"

    # company_id stays nullable (BaseModel default): NULL marks a shared virtual
    # location visible to every tenant. Tenant-owned rows always set it.
    name = Column(String(128), nullable=False, index=True)
    # Stored path, recomputed on name/parent write — "WH/Stock/Shelf 3".
    complete_name = Column(String(512), nullable=True)
    usage = Column(
        Enum(LocationUsage, name="stock_location_usage", native_enum=True),
        nullable=False,
        default=LocationUsage.internal,
    )
    # Self-referential parent. RESTRICT because a location with children is
    # never deleted out from under them (the service blocks it first with a
    # clearer message; this is the backstop).
    location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    # Seeded rows (warehouse skeleton + shared virtuals) are undeletable, the
    # same guard the product category "All" root uses.
    is_seed = Column(Boolean, nullable=False, default=False)

    parent = relationship(
        "StockLocation", remote_side="StockLocation.id", back_populates="children"
    )
    children = relationship(
        "StockLocation",
        back_populates="parent",
        foreign_keys=[location_id],
        passive_deletes=True,
    )

    __table_args__ = (
        # Backstop only — Postgres treats NULLs as distinct, so this misses
        # top-level and shared rows. The service does the real duplicate check.
        UniqueConstraint(
            "company_id",
            "location_id",
            "name",
            name="uq_stock_location_name_per_parent",
        ),
        Index("ix_stock_locations_company_usage", "company_id", "usage"),
    )


class StockWarehouse(BaseModel):
    __tablename__ = "stock_warehouses"

    # A warehouse is always tenant-owned — there is no shared-warehouse case.
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(128), nullable=False)
    # Short prefix that names the location tree ("WH" → WH/Stock/…).
    code = Column(String(8), nullable=False)
    is_default = Column(Boolean, nullable=False, default=True)

    # The warehouse's own slice of the location tree.
    view_location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="SET NULL"),
        nullable=True,
    )
    lot_stock_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="SET NULL"),
        nullable=True,
    )
    wh_input_stock_loc_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Warehouse ⇄ picking type is a genuine FK cycle (a type belongs to a
    # warehouse; a warehouse points at its default in/out types). use_alter
    # defers these two constraints to an ALTER so table creation can order
    # itself; the migration adds them the same way.
    in_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "stock_picking_types.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_stock_warehouses_in_type_id",
        ),
        nullable=True,
    )
    out_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "stock_picking_types.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_stock_warehouses_out_type_id",
        ),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "code", name="uq_stock_warehouse_code_per_company"
        ),
    )


class StockPickingType(BaseModel):
    __tablename__ = "stock_picking_types"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(128), nullable=False)
    code = Column(
        Enum(PickingTypeCode, name="stock_picking_type_code", native_enum=True),
        nullable=False,
    )
    # Display order in the operations board.
    sequence = Column(Integer, nullable=False, default=0)

    # Does a transfer of this type travel in two steps — sent, then received
    # (NAP-188)? Off by default and opted into per type, because shelf-to-shelf
    # moves inside one building are the common case and forcing them through
    # two actions to serve the site-to-site case would make the common case
    # worse.
    two_step = Column(Boolean, nullable=False, default=False)

    # Reference numbering (NAP-133). Names read "WH/IN/00001": warehouse code,
    # then this prefix, then the counter. The counter lives here rather than in
    # a Postgres SEQUENCE so it stays per-tenant and per-operation-type, and so
    # a rollback doesn't burn a number.
    sequence_code = Column(String(8), nullable=False, default="IN")
    sequence_number = Column(Integer, nullable=False, default=0)

    # The Sequence rows are numbered from (migration 4c5d6e7f8a9b). Supersedes
    # the ``sequence_number`` counter above, which that migration backfilled
    # from but no longer drives numbering — ``next_picking_name`` draws here.
    sequence_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sequences.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # NOT named `sequence` — that is already the display-order column above,
    # and shadowing it assigns an int to a relationship.
    # Read as well as written: renaming the sequence code rewrites this
    # sequence's prefix, and moving the counter sets its number_next.
    number_sequence = relationship("Sequence", foreign_keys=[sequence_id])

    warehouse_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_warehouses.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # Prefilled endpoints for pickings of this type (S4/S6 read these).
    default_location_src_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="SET NULL"),
        nullable=True,
    )
    default_location_dest_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Needed to build picking references — "WH/IN/00001" starts with the
    # warehouse's code (NAP-133).
    warehouse = relationship("StockWarehouse", foreign_keys=[warehouse_id])

    __table_args__ = (
        # Odoo lets a warehouse hold several types in the same direction —
        # "Receipts" and "Returns" are both incoming, each with its own counter.
        # So direction is not what has to be unique (NAP-142).
        #
        # The sequence code is. Two incoming types both coded IN in the same
        # warehouse each keep their own counter, and both would eventually issue
        # WH/IN/00001 — colliding on uq_stock_picking_name_per_company at the
        # worst possible moment, halfway through creating a transfer.
        UniqueConstraint(
            "company_id",
            "warehouse_id",
            "sequence_code",
            name="uq_stock_picking_type_sequence_per_wh",
        ),
    )


class StockQuant(BaseModel):
    """How much of one product sits at one location — the on-hand ledger.

    Ported from `stock/models/stock_quant.py`. This is the single source of
    truth for "how much is where": receipts (S4) increment it, deliveries (S6)
    decrement it, adjustments (S5) correct it, and the Physical Inventory
    screen reads it. Nothing writes `quantity` directly — everything goes
    through ``services.update_available_quantity`` so the create/increment/
    prune-at-zero rules and row locking stay in one place.

    A row exists only while it carries a non-zero quantity; hitting zero
    deletes it rather than leaving a tombstone.
    """

    __tablename__ = "stock_quants"

    # Always tenant-owned, even when the location is a shared virtual one —
    # the quant belongs to whoever's move created it, which is what keeps
    # tenants isolated across the company-shared endpoints.
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    # Quants hang off the VARIANT (Odoo's product.product), not the template —
    # two sizes of the same product are counted separately.
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # RESTRICT: stock must never be orphaned by deleting the shelf it sits on.
    # The location service checks this first and returns a clearer 409.
    location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # Which batch or serial this row holds (NAP-186). NULL for a by-quantity
    # product, which is why the uniqueness key below is NULLS NOT DISTINCT.
    #
    # RESTRICT: stock must never be orphaned by deleting the lot that names it.
    lot_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_lots.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    quantity = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    # Held for a confirmed delivery and not yet gone (NAP-189). The column sat
    # here at 0 from the start; this is what makes it move.
    #
    # Written only by `services.update_reserved_quantity`, under the same row
    # lock as `quantity`, and bounded by the two CHECK constraints below — the
    # invariant this whole feature exists to protect is that a shelf can never
    # promise more than it holds.
    reserved_quantity = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    in_date = Column(DateTime(timezone=True), server_default=func.now())

    product = relationship("ProductVariant", foreign_keys=[product_id])
    location = relationship("StockLocation", foreign_keys=[location_id])
    lot = relationship("StockLot", foreign_keys=[lot_id])

    __table_args__ = (
        # One row per (product, location, lot). NULLS NOT DISTINCT is load
        # bearing: lot_id is NULL for every by-quantity product, and under the
        # default NULLS DISTINCT rule Postgres would happily allow unlimited
        # duplicate rows for exactly the case we always hit.
        UniqueConstraint(
            "product_id",
            "location_id",
            "lot_id",
            name="uq_stock_quant_product_location_lot",
            postgresql_nulls_not_distinct=True,
        ),
        # On-hand is never negative, and this is the layer that makes that a
        # fact rather than a convention (NAP-178). The services guard first,
        # with messages that name the shelf and the shortfall; those are the
        # useful errors. This is what holds when a future caller forgets to.
        #
        # Nothing legitimate trips it: quants only ever exist at internal
        # locations, every decrement is guarded, and a row that reaches exactly
        # zero is deleted rather than kept.
        CheckConstraint("quantity >= 0", name="ck_stock_quant_quantity_non_negative"),
        # Reserved is bounded on both sides (NAP-189). The upper bound is the
        # one that actually protects the feature: promising more than exists is
        # exactly the failure reservations are for, so the database refuses it
        # rather than trusting every caller to have got the arithmetic right.
        CheckConstraint(
            "reserved_quantity >= 0", name="ck_stock_quant_reserved_non_negative"
        ),
        CheckConstraint(
            "reserved_quantity <= quantity",
            name="ck_stock_quant_reserved_within_quantity",
        ),
        Index("ix_stock_quants_company_location", "company_id", "location_id"),
    )


class StockPicking(BaseModel):
    """A transfer document — one trip of goods, grouping its moves (NAP-133).

    Ported from `stock/models/stock_picking.py`. A receipt is a picking whose
    type code is `incoming`: goods travel from the shared Vendors location to
    one of our internal locations. Deliveries (NAP-135) reuse this table with
    `outgoing`.

    purchase_order_id is set when a receipt is created from a PurchaseOrder.
    `origin` is still free text for non-PO receipts.
    """

    __tablename__ = "stock_pickings"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    # Sequenced reference, e.g. "WH/IN/00001". Unique per tenant.
    name = Column(String(64), nullable=False, index=True)
    # Free text — the link to a purchase order is `purchase_order_id` below. A
    # receipt raised from an order carries the order's number here too, and it
    # cannot be changed while the link stands (pickings.update_picking).
    origin = Column(String(128), nullable=True)

    # The same answer, given as a file instead of a reference. A vendor who
    # emails a PDF order rather than quoting a number leaves the operator
    # typing something approximate into `origin` and filing the real thing
    # somewhere else; this keeps the two together on the document they belong
    # to. Either may be set, both may be set, neither is required.
    #
    # A URL and the name it was uploaded under, matching how the company logo
    # and support attachments are already stored — `core.storage` hands back a
    # public URL for R2 or a path under the API for local disk. The original
    # filename is kept because the stored one is a UUID, and "PO-1188.pdf" is
    # the only part of it worth showing anybody.
    origin_document = Column(String(2048), nullable=True)
    origin_document_name = Column(String(255), nullable=True)

    picking_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_picking_types.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # Denormalised from the type so the board can filter incoming vs outgoing
    # without a join on every row.
    picking_type_code = Column(
        Enum(PickingTypeCode, name="stock_picking_type_code", native_enum=True),
        nullable=False,
    )

    # DERIVED from the moves — see services.recompute_picking_state. Stored so
    # the board can filter and sort on it, never accepted from a request.
    state = Column(
        Enum(PickingState, name="stock_picking_state", native_enum=True),
        nullable=False,
        default=PickingState.draft,
        index=True,
    )

    location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    location_dest_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Who we're receiving from / delivering to.
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Who is answerable for getting this transfer done — Odoo's `user_id`,
    # labelled "Responsible" (`stock_picking.py:341`). Defaults to whoever
    # created it, which is right almost always and editable when it isn't.
    #
    # SET NULL rather than RESTRICT: someone leaving must not pin every transfer
    # they ever touched, and an unassigned transfer is a real state the board can
    # show. Nullable for the same reason, plus every row that predates this.
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    scheduled_date = Column(DateTime(timezone=True), server_default=func.now())
    date_done = Column(DateTime(timezone=True), nullable=True)

    # Set on the picking created for a shortfall, pointing at the one that was
    # short. Chains, so a backorder of a backorder walks back to the original.
    backorder_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_pickings.id", ondelete="SET NULL"),
        nullable=True,
    )

    # The validated transfer this one sends back (NAP-184). A DISTINCT column
    # from backorder_id, not a reuse of it: a return is not a shortfall, and the
    # Overview counts backorders with `backorder_id IS NOT NULL` — folding
    # returns into that would make the card lie.
    #
    # Chains, so a return of a return walks back to the original.
    return_of_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_pickings.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Purchase order this receipt was created from (step 3 integration).
    purchase_order_id = Column(
        UUID(as_uuid=True),
        ForeignKey("purchase_orders.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    picking_type = relationship("StockPickingType", foreign_keys=[picking_type_id])
    location = relationship("StockLocation", foreign_keys=[location_id])
    location_dest = relationship("StockLocation", foreign_keys=[location_dest_id])
    partner = relationship("Partner", foreign_keys=[partner_id])
    responsible = relationship("User", foreign_keys=[user_id])
    backorder_of = relationship(
        "StockPicking", remote_side="StockPicking.id", foreign_keys=[backorder_id]
    )
    return_of = relationship(
        "StockPicking", remote_side="StockPicking.id", foreign_keys=[return_of_id]
    )
    purchase_order = relationship("PurchaseOrder", foreign_keys=[purchase_order_id])
    moves = relationship(
        "StockMove",
        back_populates="picking",
        cascade="all, delete-orphan",
        foreign_keys="StockMove.picking_id",
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_stock_picking_name_per_company"
        ),
        Index("ix_stock_pickings_company_state", "company_id", "state"),
        # A purchase order has at most one receipt still open. Done receipts are
        # left out so a part delivery's backorder can carry the order too; a
        # cancelled one frees the order to be received again. Purchase's own
        # rule (one non-cancelled receipt raised from the order, see
        # purchase.services._live_receipt) is checked in the service.
        Index(
            "uq_stock_pickings_one_open_per_po",
            "purchase_order_id",
            unique=True,
            postgresql_where=text(
                "purchase_order_id IS NOT NULL AND state NOT IN ('done', 'cancel')"
            ),
        ),
        Index("ix_stock_pickings_company_type", "company_id", "picking_type_code"),
    )


class StockMove(BaseModel):
    """Demand for one product on one picking — "5 of these, from here to there".

    ``product_uom_qty`` is what was asked for and never changes on validation;
    what actually arrived lives on the move's lines. Keeping the two apart is
    what makes backorders possible.
    """

    __tablename__ = "stock_moves"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    # Nullable: an adjustment or relocation is a real, auditable movement with
    # no transfer document behind it (NAP-134). Odoo models these the same way.
    picking_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_pickings.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # Which half of a two-step journey this is, and whether it is a reversal
    # (NAP-188). NULL on every ordinary move.
    transit_leg = Column(
        Enum(TransitLeg, name="stock_move_transit_leg", native_enum=True),
        nullable=True,
    )

    # Why this movement happened. Receipts and deliveries leave it null; stock
    # corrections stamp it so Physical Inventory history reads honestly.
    origin_kind = Column(
        Enum(MoveOriginKind, name="stock_move_origin_kind", native_enum=True),
        nullable=True,
    )

    # Demand — what was ordered. Untouched by validation.
    product_uom_qty = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))

    # ── Valuation (NAP-140) ───────────────────────────────────────────────────
    # What a unit of this product is worth *on this movement*. Prefilled from
    # the product's current cost and editable on a receipt, because a receipt
    # is the one place a genuinely new price enters the system — there is no PO
    # and no bill yet (NAP-141 brings those). Without it, "recalculate the
    # moving average on receipt" would re-average the same number forever and
    # `average` costing would silently do nothing.
    #
    # Nullable: moves created before this landed have no cost, and a move on a
    # category that never enabled valuation never needs one.
    unit_cost = Column(Numeric(18, 6), nullable=True)

    # The journal entry this movement was posted in. Several moves on one
    # transfer share a single entry — that's the "one entry with several lines,
    # not one entry per line" rule — so this is many-to-one on purpose.
    #
    # The link lives here rather than on AccountMove so the dependency runs
    # inventory → accounting, the same direction as the category's account FKs.
    # SET NULL: deleting an entry must not delete the stock history that
    # explains it.
    account_move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # What this movement did to the Stock Valuation account, signed: + a
    # receipt or stock found, − a delivery or stock written off. Stamped when
    # the entry above is posted, at the cost it was posted at.
    #
    # The entry itself cannot answer this: it sums every product on the
    # transfer into one line per account, so a category's share of the account
    # is only recoverable here. That is what lets the valuation report filter
    # its ledger side by category honestly. Older moves were backfilled from
    # the ledger where their entry held one category (migration i9k1m3h5j7f8);
    # null on the rest of those, and on anything that posted nothing.
    valuation_amount = Column(Numeric(18, 6), nullable=True)

    # Purchase order line this move was created from (step 3 integration).
    purchase_order_line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("purchase_order_lines.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # ── What this stock was used for (NAP-213) ────────────────────────────────
    # A study is a test process and a room is a place, but for stock they are
    # the same question: what consumed it. Both are attributions, not
    # destinations — the goods physically go to the Consumption virtual
    # location, and these say why.
    #
    # Deliberately NOT stock locations. Making a room a location would mean two
    # hierarchies to keep in step (facility's floor→room and the location tree)
    # and would put a room cupboard in front of FEFO and the reorder roll-up. A
    # study is not a place at all, so it could never have been one.
    #
    # On the move rather than the picking, because quantity and cost live here:
    # a backorder copies the move and the attribution rides along, an
    # adjustment has no picking to carry it, and the consumption report reads
    # moves. The UI asks once on the header and stamps every line.
    #
    # SET NULL, copying st_substance_usage.study_id: a movement is history and
    # must outlive the study or room it was for. Nullable because most stock
    # movements are for neither.
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    location_dest_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="RESTRICT"),
        nullable=False,
    )

    state = Column(
        Enum(PickingState, name="stock_picking_state", native_enum=True),
        nullable=False,
        default=PickingState.draft,
        index=True,
    )

    # Who caused this movement to affect on-hand (NAP-180). NOT the picking's
    # Responsible, which says who is *answerable* for the transfer — a document
    # raised by one person is routinely validated by another, and an adjustment
    # has no picking at all, so it carried no name whatsoever.
    #
    # Stamped at the moment stock actually moves, never at draft: a receipt and
    # a delivery take it on validate, an adjustment and a relocation on creation
    # because for those the two instants are the same. A draft move has changed
    # nothing, so a name against it would claim something untrue — and a
    # cancelled move never moved stock, so it keeps NULL forever.
    #
    # SET NULL rather than RESTRICT: someone leaving must not pin every
    # movement they ever touched, and history outliving the person is the
    # point. Nullable for the same reason, plus every row that predates this.
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    picking = relationship(
        "StockPicking", back_populates="moves", foreign_keys=[picking_id]
    )
    user = relationship("User", foreign_keys=[user_id])
    product = relationship("ProductVariant", foreign_keys=[product_id])
    account_move = relationship("AccountMove", foreign_keys=[account_move_id])
    purchase_order_line = relationship(
        "PurchaseOrderLine", foreign_keys=[purchase_order_line_id]
    )
    # Read-only, for naming the attribution on a response without a second
    # query per row. Inventory owns neither table and never writes through
    # these — validation goes through a company-scoped get_or_404 first.
    study = relationship("Study", foreign_keys=[study_id])
    room = relationship("Room", foreign_keys=[room_id])
    location = relationship("StockLocation", foreign_keys=[location_id])
    location_dest = relationship("StockLocation", foreign_keys=[location_dest_id])
    move_lines = relationship(
        "StockMoveLine",
        back_populates="move",
        cascade="all, delete-orphan",
        foreign_keys="StockMoveLine.move_id",
    )

    @property
    def quantity_done(self) -> Decimal:
        """What actually moved — the sum of this move's lines.

        Derived rather than stored so it can never drift from the lines the
        operator edited.
        """
        return sum(
            (line.qty_done or Decimal("0") for line in self.move_lines),
            Decimal("0"),
        )


class StockMoveLine(BaseModel):
    """The concrete operation: this much, to exactly here.

    A move says "5 of these"; its lines say where they actually went and how
    many turned up. One line per move covers the by-quantity case we build;
    the shape allows several once lots and serials arrive.
    """

    __tablename__ = "stock_move_lines"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_moves.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Denormalised so the Operations tab can load a picking's lines directly.
    # Null for adjustment/relocation lines, which have no transfer document.
    picking_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_pickings.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="RESTRICT"),
        nullable=False,
    )

    # What actually arrived / left. This is the number Validate acts on.
    qty_done = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))

    # How much of this line's quant is being held for it (NAP-189). Stored,
    # unusually for this module — and deliberately so.
    #
    # Everything else here is derived because it can be: a state follows from
    # its moves, an on-hand figure follows from its movements. How much of a
    # shelf one particular document has spoken for is not derivable from
    # anything — it is an allocation decision, and the only record of it is
    # this number. Without it, releasing could only guess.
    #
    # On the *line*, not the move, because a reservation is against one shelf
    # and one batch — which is exactly what a line names. A move-level figure
    # cannot be given back correctly once the line it came from has been
    # edited: the release would clamp to the new quantity and strand the
    # difference on the quant forever.
    reserved_qty = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))

    location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Editable per line — this is how an operator sends stock to a shelf.
    location_dest_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Which batch or serial actually moved (NAP-186). A move carries ONE line
    # per lot, which is what makes "100 arrived as three batches" expressible —
    # `StockMove.quantity_done` already sums its lines, so the arithmetic did
    # not have to change.
    lot_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_lots.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    move = relationship(
        "StockMove", back_populates="move_lines", foreign_keys=[move_id]
    )
    lot = relationship("StockLot", foreign_keys=[lot_id])
    product = relationship("ProductVariant", foreign_keys=[product_id])
    location = relationship("StockLocation", foreign_keys=[location_id])
    location_dest = relationship("StockLocation", foreign_keys=[location_dest_id])


class InventorySettings(BaseModel):
    """Per-tenant singleton, mirroring ProductSettings (§7)."""

    __tablename__ = "inventory_settings"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    # Odoo's group_stock_multi_locations. Defaults ON here (Odoo ships it off)
    # because the seed lays down real shelves under WH/Stock — hiding location
    # management by default would hide the tree we just created.
    storage_locations = Column(Boolean, nullable=False, default=True)

    # Counter behind count-sheet references, "CNT/00001" (NAP-181). It lives
    # here rather than on the warehouse because a count is scoped to a location
    # and locations do not carry a warehouse link — resolving one would mean
    # walking the tree to find whose view location is an ancestor, for no gain.
    # One counter per tenant, one row to lock, same shape as the picking type's.
    #
    # Not a Postgres SEQUENCE, for the same reason the picking types aren't:
    # a sequence is global rather than per-tenant, and a rollback burns a number.
    count_sequence_number = Column(Integer, nullable=False, default=0)

    # The Sequence count sheets are numbered from (migration 4c5d6e7f8a9b).
    # Supersedes ``count_sequence_number`` above, which that migration
    # backfilled from — ``next_count_name`` draws here.
    sequence_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sequences.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # The tenant-wide fallback for the expiry warning horizon (NAP-208). A
    # category that names its own number wins; this is what the ones that
    # don't fall back to. NULL means "I have not decided either", and the
    # built-in 30 applies — so a tenant that never opens this screen is
    # unaffected by every line of the feature.
    expiry_horizon_days = Column(Integer, nullable=True)

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_inventory_settings_per_company"),
    )


class StockCount(BaseModel):
    """A count of one location, applied in one action (NAP-181).

    Counting used to be one product at a time, through
    ``POST /quants/{id}/adjust``. That is not how a warehouse is counted, so
    counts did not get done, so on-hand drifted from the shelves — and the
    engine's accuracy is only ever as good as its last count.

    **This is a document, not a second way to change stock.** Applying it calls
    the same ``services._apply_count`` an individual adjustment does, once per
    line, inside one transaction. Every line therefore produces an ordinary
    auditable move against the virtual Inventory-adjustment location and posts
    the ordinary journal entry. Nothing here writes a quantity.
    """

    __tablename__ = "stock_counts"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    # Sequenced reference, "CNT/00001". Unique per tenant.
    name = Column(String(64), nullable=False, index=True)

    # RESTRICT: a location that has been counted is part of the record, and
    # deleting it would strand the sheet that explains a set of movements.
    location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    state = Column(
        Enum(StockCountState, name="stock_count_state", native_enum=True),
        nullable=False,
        default=StockCountState.draft,
        index=True,
    )

    # Who opened the sheet, and who applied it — routinely different people,
    # and the second is the one whose name lands on the resulting movements
    # (NAP-180). SET NULL on both: history outlives the person.
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    applied_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    date_done = Column(DateTime(timezone=True), nullable=True)

    location = relationship("StockLocation", foreign_keys=[location_id])
    created_by = relationship("User", foreign_keys=[user_id])
    applied_by = relationship("User", foreign_keys=[applied_by_id])
    lines = relationship(
        "StockCountLine",
        back_populates="count",
        cascade="all, delete-orphan",
        foreign_keys="StockCountLine.count_id",
    )

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_stock_count_name_per_company"),
        Index("ix_stock_counts_company_state", "company_id", "state"),
    )


class StockCountLine(BaseModel):
    """One product on a count sheet: what the system said, and what was found.

    ``system_quantity`` is a SNAPSHOT, taken when the line is added rather than
    read live when the count is applied. That is what makes the discrepancy
    column mean anything: it has to be the difference against what the system
    claimed *at the moment of counting*. Reading it live at apply time would
    quietly absorb any movement that happened during the count and report a
    difference of zero for stock that genuinely did not match.

    The figure actually applied is still computed against reality — the delta
    ``_apply_count`` uses comes from the locked quant, not from this column. So
    a shelf that moved mid-count lands on the counted figure, and the sheet
    still shows the discrepancy the counter saw.
    """

    __tablename__ = "stock_count_lines"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    count_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_counts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # One count line per lot (NAP-186) — counting a lot-tracked product means
    # counting each batch, not one total. Part of the uniqueness key from the
    # start, so this needed no backfill.
    lot_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_lots.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    system_quantity = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))

    # NULL means "not counted yet", which is not the same as counting zero.
    # Apply skips a NULL and acts on a 0, and conflating them would write off
    # every product a counter simply did not reach.
    counted_quantity = Column(Numeric(18, 6), nullable=True)

    count = relationship("StockCount", back_populates="lines", foreign_keys=[count_id])
    product = relationship("ProductVariant", foreign_keys=[product_id])
    lot = relationship("StockLot", foreign_keys=[lot_id])

    __table_args__ = (
        # One line per product per sheet. NULLS NOT DISTINCT for the same reason
        # the quant's key needs it: lot_id is NULL for every by-quantity
        # product, and the default rule would allow unlimited duplicates for
        # exactly the case we always hit.
        UniqueConstraint(
            "count_id",
            "product_id",
            "lot_id",
            name="uq_stock_count_line_product",
            postgresql_nulls_not_distinct=True,
        ),
    )


class StockReorderRule(BaseModel):
    """A minimum stock level for one product at one location (NAP-158).

    Odoo's ``stock.warehouse.orderpoint``, cut down to what is useful without a
    purchasing module. Odoo's version triggers a procurement that becomes a
    purchase or a manufacturing order; there is nothing here for that to create
    a purchase *into*, so this **flags and nothing else**. A rule that raised a
    document with nowhere to go would be worse than a list someone reads.

    When Purchasing lands this is what it reads from — the rule does not change,
    only what acts on it.

    **Per location, not per warehouse**, following Odoo, because that is the
    granularity stock is actually held at once storage locations are on.

    Nothing is stored about whether the rule is currently met: on-hand is read
    when the list is asked for. A cached flag is a second copy of a number that
    changes on every movement, and it would be wrong more often than right.
    """

    __tablename__ = "stock_reorder_rules"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    # The variant, like every other quantity in this module — two sizes of one
    # product run out independently.
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # RESTRICT: a rule must not be orphaned by deleting the shelf it watches.
    # The location service already refuses to delete a location holding stock;
    # this is the same protection for the rule that watches it.
    location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    min_qty = Column(Numeric(18, 6), nullable=False, default=Decimal("0"))
    # Optional "top back up to". Only ever used to suggest how much to order —
    # it orders nothing. Null means the suggestion is just the shortfall.
    max_qty = Column(Numeric(18, 6), nullable=True)

    product = relationship("ProductVariant", foreign_keys=[product_id])
    location = relationship("StockLocation", foreign_keys=[location_id])

    __table_args__ = (
        # One rule per product per location. Both columns are NOT NULL, so the
        # ordinary NULLS DISTINCT rule cannot bite here the way it does on the
        # quant's lot_id.
        UniqueConstraint(
            "company_id",
            "product_id",
            "location_id",
            name="uq_stock_reorder_rule_product_location",
        ),
    )


class StockLot(BaseModel):
    """A batch or a serial number (NAP-186).

    Odoo's ``stock.lot``. One table for both, because a serial *is* a lot the
    engine holds to a quantity of one — the product's ``tracking`` is what
    decides which rules apply, not which table the row lives in. Two tables
    would mean two of everything downstream: two FKs on the quant, two on the
    move line, two traceability queries.

    **What a lot is not.** It is not a place and not a quantity. On-hand still
    lives on ``StockQuant``, now keyed by (product, location, lot) — which the
    quant's unique constraint has allowed for since it was written. This row
    just names the batch and carries what is true of the batch as a whole: when
    it expires, and what the supplier called it.

    Valuation stays per product. A lot does not carry its own cost in this cut.
    """

    __tablename__ = "stock_lots"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    # What is printed on the box. Free text — suppliers number batches however
    # they like, and forcing a format here would mean retyping theirs.
    name = Column(String(128), nullable=False, index=True)

    # Lots belong to a VARIANT, like every other quantity in this module. The
    # same batch number against two different products is ordinary.
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Optional. A lot that never expires is normal, so this stays nullable
    # rather than being faked with a far-future date.
    #
    # An expired lot is FLAGGED, never blocked from moving. What to do with
    # expired stock — quarantine it, scrap it, ship it anyway under a
    # concession — is a human decision, and an engine that refused would just
    # be routed around.
    expiration_date = Column(Date, nullable=True)

    # The supplier's own reference, when it differs from the number on the box.
    ref = Column(String(128), nullable=True)

    # How many units are in one batch is a fact about the PRODUCT, not about
    # one delivery of it — see ProductTemplate.units_per_batch. A link here
    # would let two deliveries of the same thing describe themselves
    # differently, which is the disagreement the single number avoids.

    product = relationship("ProductVariant", foreign_keys=[product_id])

    __table_args__ = (
        # Odoo's rule: unique per product, not globally. Two suppliers using
        # batch "A-100" for two different products is normal and must not clash.
        UniqueConstraint(
            "company_id",
            "product_id",
            "name",
            name="uq_stock_lot_name_per_product",
        ),
        Index("ix_stock_lots_company_expiry", "company_id", "expiration_date"),
    )
