import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import Base, BaseModel


class PurchaseOrderState(str, enum.Enum):
    draft = "draft"
    sent = "sent"
    purchase = "purchase"
    done = "done"
    cancel = "cancel"


# ── Association table ─────────────────────────────────────────────────────────

purchase_order_line_taxes = Table(
    "purchase_order_line_taxes",
    Base.metadata,
    Column(
        "line_id",
        UUID(as_uuid=True),
        ForeignKey("purchase_order_lines.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tax_id",
        UUID(as_uuid=True),
        ForeignKey("taxes.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class PurchaseOrder(Chattered, BaseModel):
    """Purchase Order header — mirrors Odoo's purchase.order."""

    __tablename__ = "purchase_orders"
    __chatter_model__ = "purchase.order"
    # Tracked by purchase/audit.py, in words, not by chatter's generic tracker
    # (which printed "Status: draft → purchase").
    __chatter_track__: dict[str, str] = {}

    name = Column(String(64), nullable=True)
    state = Column(
        Enum(PurchaseOrderState, name="purchase_order_state_enum", native_enum=True),
        nullable=False,
        default=PurchaseOrderState.draft,
    )
    vendor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="RESTRICT"),
        nullable=False,
    )
    date_order = Column(Date, nullable=False)
    date_planned = Column(Date, nullable=True)
    note = Column(Text, nullable=True)
    currency = Column(String(3), nullable=False, default="USD")
    amount_untaxed = Column(Numeric(20, 6), nullable=False, default=0)
    amount_tax = Column(Numeric(20, 6), nullable=False, default=0)
    amount_total = Column(Numeric(20, 6), nullable=False, default=0)
    buyer_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    vendor = relationship("Partner", foreign_keys=[vendor_id], lazy="joined")
    buyer = relationship("User", foreign_keys=[buyer_id], lazy="joined")
    lines = relationship(
        "PurchaseOrderLine",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="PurchaseOrderLine.sequence",
    )

    __table_args__ = (
        Index("ix_purchase_orders_state", "state"),
        Index("ix_purchase_orders_vendor_id", "vendor_id"),
    )


class PurchaseOrderLine(BaseModel):
    """Purchase Order line item — mirrors Odoo's purchase.order.line."""

    __tablename__ = "purchase_order_lines"

    order_id = Column(
        UUID(as_uuid=True),
        ForeignKey("purchase_orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence = Column(Integer, nullable=False, default=0)
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="SET NULL"),
        nullable=True,
    )
    description = Column(Text, nullable=False, default="")
    # What the vendor calls this product (their catalogue code), printed in its
    # own column on the RFQ/PO so they can fulfil it. While the RFQ is a draft
    # the screen and the print follow the product's vendor line for this
    # order's vendor (services._shown_vendor_code); Send and Confirm store it
    # here, and from then on it stays, so a reprint shows what was sent. NULL:
    # that vendor has no code for the product.
    vendor_code = Column(String(64), nullable=True)
    product_qty = Column(Numeric(20, 6), nullable=False, default=1)
    price_unit = Column(Numeric(20, 6), nullable=False, default=0)
    product_uom_id = Column(
        UUID(as_uuid=True),
        ForeignKey("uoms.id", ondelete="SET NULL"),
        nullable=True,
    )
    price_subtotal = Column(Numeric(20, 6), nullable=False, default=0)
    price_tax = Column(Numeric(20, 6), nullable=False, default=0)
    price_total = Column(Numeric(20, 6), nullable=False, default=0)
    # Where the goods go when received, if not the receipt's default shelf.
    # Inventory's Replenish sets it for a rule watching a sub-shelf (a bay), so
    # the receipt raised from this order lands where the rule looks.
    location_dest_id = Column(
        UUID(as_uuid=True),
        ForeignKey("stock_locations.id", ondelete="SET NULL"),
        nullable=True,
    )

    # ── Test system intake (Odoo test_management_system/models/purchase.py) ──
    # Owned by the `test_management` module. Set once the line's units have
    # been turned into colony records, so the action cannot run twice and mint
    # a second set. Odoo wrote its equivalent flag with no lock, so two clicks
    # produced 2N animals; the service here locks the line and re-reads this
    # column inside the lock.
    test_system_created = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    order = relationship("PurchaseOrder", back_populates="lines")
    product = relationship("ProductVariant", foreign_keys=[product_id], lazy="joined")
    uom = relationship("UoM", foreign_keys=[product_uom_id], lazy="joined")
    taxes = relationship(
        "Tax",
        secondary=purchase_order_line_taxes,
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_purchase_order_lines_order_id", "order_id"),
        CheckConstraint("product_qty > 0", name="ck_purchase_order_line_qty_positive"),
        # DELIBERATELY WEAKER THAN THE APP RULE. The service and schemas require
        # price_unit > 0 (see _resolve_price_unit); this stays >= 0 only because
        # one historical row (PO00005) is priced at zero and predates the rule,
        # so `> 0` would not validate. Nothing new can be saved at zero. Tighten
        # to `price_unit > 0` once that row is priced or removed.
        CheckConstraint(
            "price_unit >= 0", name="ck_purchase_order_line_price_non_negative"
        ),
    )


register_chatter_model(PurchaseOrder, app_name="purchase", title_field="name")
