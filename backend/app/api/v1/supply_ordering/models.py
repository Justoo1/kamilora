"""Supply Ordering — internal item requests, ahead of the purchase order.

Ported from the Odoo addon `supply_ordering` (models/supply_ordering.py). The
staff raise ~110 of these a month (ATTSMAIN, 2020–2026): someone asks for a
purchasable product, a quantity and a date; the vendor and price are filled
from the cheapest supplier on file; an Approver approves or rejects, and
turns approved requests into an RFQ. The request's state then follows the
purchase order line it landed on.

What was deliberately NOT carried over from the addon, and why:

1. **State is a column, not a compute over a one2many.** Odoo recomputed
   `state` from `purchase_order_line_id` (a one2many) plus three flags, missed
   PO confirmation entirely, and needed a manual `is_updated` toggle to force
   a refresh; more than one line per request crashed it. Here the purchase
   module tells the request what happened (step 3 of the rebuild) and the
   column changes once, under one transaction.
2. **No status catalogue.** `supply_ordering.item_request.status` was a
   second table whose six rows mirrored the six states so a kanban could
   rename its columns. Nobody ever did (decision 4). The states are an enum
   with fixed labels.
3. **Approval is a server-side rule, not button visibility.** Odoo gave every
   internal user full CRUD on every model; "Approver" only decided who saw the
   button. The verbs live in permissions.py and services.py refuses without
   them.
4. **Approver and requester are NOT separated.** The export showed one of the
   two approvers is also a top requester (3,670 approvals, thousands of
   requests). A rule Odoo never had and the staff do not keep would be
   overruled on day one.
5. **Dropped as dead:** `date_submitted`, `order_id`, `seller_id`,
   `is_updated`, `color_number`, `calculated_total` (derived on read), the
   product `catalog_number`/`price` overrides and the `unique(name)` on
   product.product.

`purchase_order_line_id` arrives with step 3 (the purchase link). Animal
orders (`so_animal_orders`) are raised and worked here, as in Odoo.
"""

import enum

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
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel


class ItemRequestState(str, enum.Enum):
    """Odoo's six `STATES`, same keys so the import maps one to one, plus
    `to_issue`.

    submitted → approved → on_po → ordered → delivered, with rejected as the
    other exit. The purchase link (step 3) sets on_po, ordered and delivered.
    `to_issue` is stock first (2026-10-19, stock_link.py): every unit the
    request asks for is held on its issue in Inventory — taken off the shelf at
    approval, or bought and received — and waits for the warehouse to hand it
    over. Odoo had no such step; it bought everything. All four lock the
    request against edits here.
    """

    submitted = "submitted"
    approved = "approved"
    on_po = "on_po"
    ordered = "ordered"
    to_issue = "to_issue"
    delivered = "delivered"
    rejected = "rejected"


# A request on a purchase order belongs to the buyer now, and one held in stock
# to the warehouse. Changing its product or quantity here would silently
# disagree with the PO line or the issue.
LOCKED_STATES = frozenset(
    {
        ItemRequestState.on_po,
        ItemRequestState.ordered,
        ItemRequestState.to_issue,
        ItemRequestState.delivered,
    }
)

STATE_LABELS = {
    ItemRequestState.submitted: "Submitted",
    ItemRequestState.approved: "Approved",
    ItemRequestState.on_po: "On Purchase Order",
    ItemRequestState.ordered: "Ordered",
    ItemRequestState.to_issue: "Ready to Issue",
    ItemRequestState.delivered: "Delivered / Closed",
    ItemRequestState.rejected: "Rejected / Closed",
}


class ItemRequest(Chattered, BaseModel):
    """One request for one product. Mirrors `supply_ordering.item_request`."""

    __tablename__ = "so_item_requests"
    __chatter_model__ = "so.item_request"
    # Empty on purpose: chatter's generic tracker would print "4.000000",
    # "on_po" and raw vendor/product IDs. thread_tracking.py tracks the same
    # six fields with readable values (registered from services.py).
    __chatter_track__: dict[str, str] = {}

    # IR00001 from the tenant's `item_request` sequence. Odoo named a request
    # after its product, so a list of forty "Nitrile gloves" rows had nothing
    # to tell them apart by; a number does, and it is what people will quote.
    name = Column(String(32), nullable=False)

    # Odoo's `user_id` ("Owner", default: the creator).
    requester_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Numeric rather than Odoo's Integer: the purchase line it becomes is
    # Numeric, and a request for 2.5 kg of a bulk reagent is a real request.
    quantity = Column(Numeric(20, 6), nullable=False)
    date_needed = Column(Date, nullable=False)
    vendor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # An estimate at request time, prefilled from the supplier price list.
    # Zero is allowed and means "unknown" — 138 of the 10,739 Odoo rows carry
    # it — but the purchase link refuses to put a zero-priced line on an RFQ.
    unit_price = Column(Numeric(20, 6), nullable=False, default=0)
    product_code = Column(String(64), nullable=True)
    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Odoo's "Auto Create PO upon Approval" (Manager-only field). Stored now;
    # the behaviour lands with the purchase link.
    auto_create_po = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # HTML. 82% of Odoo requests carry one — it is where the requester says
    # which size, which catalogue page, why. Kept prominent, not an afterthought.
    comments = Column(Text, nullable=True)

    state = Column(
        Enum(ItemRequestState, name="so_item_request_state_enum", native_enum=True),
        nullable=False,
        default=ItemRequestState.submitted,
    )
    approved_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at = Column(DateTime(timezone=True), nullable=True)
    rejected_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    rejected_at = Column(DateTime(timezone=True), nullable=True)

    # The purchase link (step 3). On the request, not on the PO line, so the
    # purchase module keeps no knowledge of this one; unique, so a request is
    # one line. SET NULL: a buyer deleting the line in Purchase puts the
    # request back to approved (see purchase_link.sync_from_purchase).
    purchase_order_line_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "purchase_order_lines.id",
            ondelete="SET NULL",
            name="fk_so_item_requests_purchase_order_line",
        ),
        nullable=True,
    )

    # Stock first (2026-10-19, stock_link.py). A request for a product Inventory
    # tracks is issued from the warehouse; only what the shelves cannot cover
    # is bought. The issue is an ordinary Inventory delivery to the Consumption
    # location, carrying the request's study, for the whole quantity: what is
    # free is held at approval, and what is bought is held for it when the
    # receipt lands, so goods bought for one request never read as free stock
    # for the next. The link lives here, like the purchase link, so Inventory
    # keeps no knowledge of this module. SET NULL: a deleted issue is treated
    # like a cancelled one.
    issue_picking_id = Column(
        UUID(as_uuid=True),
        ForeignKey(
            "stock_pickings.id",
            ondelete="SET NULL",
            name="fk_so_item_requests_issue_picking",
        ),
        nullable=True,
    )
    # How much of `quantity` comes off the shelf. Measured when the request is
    # approved and again when it is put on an RFQ (stock may have arrived in
    # between); the purchase line is for the rest. Once the issue is finished
    # it reads what was actually issued.
    qty_from_stock = Column(
        Numeric(20, 6), nullable=False, default=0, server_default=text("0")
    )
    # Set when the warehouse cancels the request's issue: the shelf did not
    # hold what the figures said, so the request is bought from then on rather
    # than held against the same stock again. Cleared by a rejection.
    skip_stock = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # The approver chose "issue only what is in stock" (Nii, 2026-10-20): the
    # shelf was short and the rest is not bought. The request is approved for
    # `qty_from_stock`, never offered for an RFQ, and closes once that much is
    # issued. Cleared by a rejection, or if the warehouse cancels the issue.
    stock_only = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    # Odoo's `active`. Archiving hides a request from every list without
    # losing it; the users asked for this right by name (the users' UPDATES list,
    # 2026-09-14), so it is a verb of its own in permissions.py.
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    requester = relationship("User", foreign_keys=[requester_id], lazy="joined")
    product = relationship("ProductVariant", foreign_keys=[product_id], lazy="joined")
    vendor = relationship("Partner", foreign_keys=[vendor_id], lazy="joined")
    study = relationship("Study", foreign_keys=[study_id], lazy="joined")
    approved_by = relationship("User", foreign_keys=[approved_by_id], lazy="joined")
    rejected_by = relationship("User", foreign_keys=[rejected_by_id], lazy="joined")

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_so_item_requests_name"),
        CheckConstraint("quantity > 0", name="ck_so_item_requests_qty_positive"),
        CheckConstraint(
            "unit_price >= 0", name="ck_so_item_requests_price_non_negative"
        ),
        CheckConstraint(
            "qty_from_stock >= 0 AND qty_from_stock <= quantity",
            name="ck_so_item_requests_qty_from_stock",
        ),
        Index("ix_so_item_requests_company_state", "company_id", "state"),
        Index("ix_so_item_requests_company_active", "company_id", "is_active"),
        Index("ix_so_item_requests_requester_id", "requester_id"),
        Index("ix_so_item_requests_vendor_id", "vendor_id"),
        Index("ix_so_item_requests_study_id", "study_id"),
        Index("ix_so_item_requests_product_id", "product_id"),
        Index(
            "uq_so_item_requests_purchase_order_line",
            "purchase_order_line_id",
            unique=True,
        ),
        Index(
            "uq_so_item_requests_issue_picking",
            "issue_picking_id",
            unique=True,
        ),
    )


class AnimalOrder(BaseModel):
    """Odoo's `study.animal_order`, raised and worked in Kamilora (Nii, 2026-10-11:
    "i would want animal orders to be creatable in Kamilora, the way Odoo did it").

    Two people fill it, as in Odoo's form. Whoever raises it (Odoo: the study
    director, from the study) gives the study, species, strain, counts,
    characteristics and dates; picking the study fills species, strain,
    duration, director and study start from Study Radar, as Odoo's onchange
    did. The Animal Orderer then raises the item request behind it and fills
    the request number, room and scheduled arrival.

    What differs from the addon, and why:

    1. **Status is read, not stored.** Odoo stored a compute over the item
       request's state plus a status catalogue mirroring it. Here
       `animal_orders.status_of` maps the request's state on every read, so
       the two can never disagree.
    2. **Species, strain and duration are Study Radar's own lists**, the ones
       the study itself uses, so the prefill always finds its value.
    3. **No default product on a strain** (decision A2): Kamilora's strains carry
       none, so the Animal Orderer picks the product when raising the request
       and Kamilora suggests the one last used for that strain.
    4. **Room is a Facility room** (decision A3), not Odoo's own room list.
    5. **Characteristics are tags on the order** (weight bands, "JVC"), with
       earlier orders' tags offered as suggestions, instead of a catalogue
       table nobody maintains.
    """

    __tablename__ = "so_animal_orders"

    study_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="RESTRICT"),
        nullable=False,
    )
    study_director_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    species_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="RESTRICT"),
        nullable=False,
    )
    strain_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_species_strain.id", ondelete="RESTRICT"),
        nullable=False,
    )
    male_count = Column(Integer, nullable=False, default=0, server_default="0")
    female_count = Column(Integer, nullable=False, default=0, server_default="0")
    male_characteristics = Column(
        ARRAY(String(100)), nullable=False, default=list, server_default="{}"
    )
    female_characteristics = Column(
        ARRAY(String(100)), nullable=False, default=list, server_default="{}"
    )
    duration_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_reference_value.id", ondelete="SET NULL"),
        nullable=True,
    )
    date_needed = Column(Date, nullable=False)
    date_release = Column(Date, nullable=True)
    date_study_start = Column(Date, nullable=True)

    # The Animal Orderer's part.
    request_number = Column(String(64), nullable=True)
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
    )
    date_scheduled_arrival = Column(Date, nullable=True)
    # SET NULL: deleting the request (Manager, before it reaches an order)
    # puts the animal order back to "Submitted by Study Director".
    item_request_id = Column(
        UUID(as_uuid=True),
        ForeignKey("so_item_requests.id", ondelete="SET NULL"),
        nullable=True,
    )
    # "Above information entered by" on the printed form.
    created_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    study = relationship("Study", foreign_keys=[study_id], lazy="joined")
    study_director = relationship("User", foreign_keys=[study_director_id])
    created_by = relationship("User", foreign_keys=[created_by_id])
    species = relationship("ReferenceValue", foreign_keys=[species_id])
    duration = relationship("ReferenceValue", foreign_keys=[duration_id])
    strain = relationship("SpeciesStrain", foreign_keys=[strain_id])
    room = relationship("Room", foreign_keys=[room_id])
    item_request = relationship("ItemRequest", foreign_keys=[item_request_id])

    __table_args__ = (
        CheckConstraint(
            "male_count >= 0 AND female_count >= 0", name="ck_so_animal_orders_counts"
        ),
        CheckConstraint(
            "male_count + female_count > 0", name="ck_so_animal_orders_some_animals"
        ),
        Index("ix_so_animal_orders_company_needed", "company_id", "date_needed"),
        Index("ix_so_animal_orders_study_id", "study_id"),
        Index("ix_so_animal_orders_strain_id", "strain_id"),
        Index("uq_so_animal_orders_item_request", "item_request_id", unique=True),
    )


register_chatter_model(ItemRequest, app_name="supply_ordering", title_field="name")

# thread_tracking.py (the readable field-change listeners) is registered from
# services.py, NOT here. Alembic's env.py imports every models.py with no app
# secrets set, and thread_tracking reaches core.config through products'
# services, which refuses to load without SECRET_KEY: importing it here broke
# `alembic upgrade head` in CI (2026-10-10).
