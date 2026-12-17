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
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import Base, BaseModel


class SaleOrderState(str, enum.Enum):
    """A quotation's lifecycle, after the Odoo rebuild of 2026-10 (CRM layer A).

    ``lost`` is an *outcome* beside ``sale`` (won), not a kind of cancellation:
    the sales team marks a quotation lost with a reason so the pipeline can be
    reported on, and a manager can restore it. ``cancel`` stays what it was —
    an order withdrawn by us. Odoo's in-house addon spelled this state
    ``zlost`` so it sorted last; the name is plain here.
    """

    draft = "draft"
    sent = "sent"
    sale = "sale"
    cancel = "cancel"
    lost = "lost"


#: Probability a quotation carries when it enters each state. Derived on
#: every state change, as Odoo's addon did (``compute_probability``), and
#: hand-editable in between while the quotation is still open — the sales
#: team's "≥ 70 %" working filter relies on both halves.
PROBABILITY_BY_STATE: dict[SaleOrderState, int] = {
    SaleOrderState.draft: 50,
    SaleOrderState.sent: 70,
    SaleOrderState.sale: 100,
    SaleOrderState.cancel: 0,
    SaleOrderState.lost: 0,
}


class SaleInvoiceStatus(str, enum.Enum):
    nothing = "nothing"
    to_invoice = "to_invoice"
    invoiced = "invoiced"


# ── Association table ─────────────────────────────────────────────────────────

sale_order_line_taxes = Table(
    "sale_order_line_taxes",
    Base.metadata,
    Column(
        "line_id",
        UUID(as_uuid=True),
        ForeignKey("sale_order_lines.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tax_id",
        UUID(as_uuid=True),
        ForeignKey("taxes.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


sale_order_tag_links = Table(
    "sale_order_tag_links",
    Base.metadata,
    Column(
        "order_id",
        UUID(as_uuid=True),
        ForeignKey("sale_orders.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        UUID(as_uuid=True),
        ForeignKey("sale_tags.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


# ── Configuration ─────────────────────────────────────────────────────────────


class SaleLostReason(BaseModel):
    """Why a quotation was lost — Odoo's ``quotation.lost.reason``.

    Seeded per company with the seven reasons the live Odoo carries
    (``seed.py``); managers add, rename and retire them under Sales →
    Configuration. Retiring (``is_active = False``) hides a reason from the
    Mark Lost dialog without touching the quotations that already carry it.
    """

    __tablename__ = "sale_lost_reasons"

    name = Column(String(255), nullable=False)
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_sale_lost_reason_name_per_company"
        ),
    )


class SaleTag(BaseModel):
    """A label on a quotation (Odoo's ``crm.tag``, which Odoo also hangs on
    sale orders through ``sale_crm``). The one tag the sales team actually
    used is "GRANT", behind their "Not A Grant" list filter, so the seed
    creates that one. Owned by ``sales`` so the CRM module can reuse the same
    table for opportunities without ``sales`` ever importing ``crm``.
    """

    __tablename__ = "sale_tags"

    name = Column(String(64), nullable=False)
    color = Column(String(20), nullable=True)

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_sale_tag_name_per_company"),
    )


# ── Models ────────────────────────────────────────────────────────────────────


class SaleOrder(Chattered, BaseModel):
    __tablename__ = "sale_orders"
    __chatter_model__ = "sale_orders"
    __chatter_track__ = {
        "state": "Status",
        "probability": "Probability",
        "date_order": "Order Date",
        "validity_date": "Validity Date",
        "partner_id": "Customer",
        "salesperson_id": "Salesperson",
    }
    __chatter_labels__ = {
        "state": {
            "draft": "Quotation",
            "sent": "Quotation Sent",
            "sale": "Sales Order",
            "cancel": "Cancelled",
            "lost": "Lost",
        }
    }

    name = Column(String(64), nullable=True)
    state = Column(
        Enum(SaleOrderState, name="sale_order_state_enum", native_enum=True),
        nullable=False,
        default=SaleOrderState.draft,
    )
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="RESTRICT"),
        nullable=False,
    )
    date_order = Column(Date, nullable=False)
    validity_date = Column(Date, nullable=True)
    is_locked = Column(Boolean, nullable=False, default=False)
    note = Column(Text, nullable=True)
    amount_untaxed = Column(Numeric(20, 6), nullable=False, default=0)
    amount_tax = Column(Numeric(20, 6), nullable=False, default=0)
    amount_total = Column(Numeric(20, 6), nullable=False, default=0)
    invoice_status = Column(
        Enum(SaleInvoiceStatus, name="sale_invoice_status_enum", native_enum=True),
        nullable=False,
        default=SaleInvoiceStatus.nothing,
    )
    currency = Column(String(3), nullable=False, default="USD")
    salesperson_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    invoice_id = Column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: Flags an order as originating a Study Radar study rather than an
    #: ordinary sale. Only orders flagged here carry an Invoice Schedule, and
    #: only they are offered by a study's own sale-order picker (spec: "Study
    #: Sale"/"Invoice Schedule").
    study_sale = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    # ── Outcome (CRM layer A, 2026-10) ────────────────────────────────────
    #: See PROBABILITY_BY_STATE. Stored, not computed, because the sales team
    #: overtypes it while a quotation is open and the list filters on it.
    probability = Column(
        Numeric(5, 2), nullable=False, default=50, server_default=text("50")
    )
    #: Set when the quotation is confirmed — "won" and "confirmed" are one
    #: path here (decision N1), unlike Odoo, whose Mark Won bypassed confirm
    #: and whose Confirm never stamped a date.
    won_at = Column(DateTime(timezone=True), nullable=True)
    lost_at = Column(DateTime(timezone=True), nullable=True)
    lost_reason_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sale_lost_reasons.id", ondelete="RESTRICT"),
        nullable=True,
    )
    #: The state the quotation was in when it was marked lost (draft or sent),
    #: so Restore puts it back where it was rather than claiming a quotation
    #: that was never sent had been.
    lost_from_state = Column(String(16), nullable=True)
    #: Odoo's "Additional Quote Info If Applicable" — free text the sales
    #: team keeps on the quotation beside the formal notes.
    additional_info = Column(Text, nullable=True)
    #: The customer's own reference / PO number (Odoo ``client_order_ref``).
    client_reference = Column(String(64), nullable=True)
    #: Payment terms in days, snapshotted from the customer when the quotation
    #: is raised (``Partner.payment_terms``) so a later change to the customer
    #: does not rewrite the terms a sent quotation promised.
    payment_terms = Column(Integer, nullable=True)

    partner = relationship("Partner", foreign_keys=[partner_id], lazy="joined")
    salesperson = relationship("User", foreign_keys=[salesperson_id], lazy="joined")
    invoice = relationship("Invoice", foreign_keys=[invoice_id], lazy="joined")
    lost_reason = relationship(
        "SaleLostReason", foreign_keys=[lost_reason_id], lazy="joined"
    )
    tags = relationship("SaleTag", secondary=sale_order_tag_links, lazy="selectin")
    lines = relationship(
        "SaleOrderLine",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="SaleOrderLine.sequence",
    )
    invoice_schedule_lines = relationship(
        "SaleOrderInvoiceScheduleLine",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="SaleOrderInvoiceScheduleLine.sequence",
    )

    __table_args__ = (
        Index("ix_sale_orders_state", "state"),
        Index("ix_sale_orders_partner_id", "partner_id"),
        Index("ix_sale_orders_study_sale", "study_sale"),
        Index("ix_sale_orders_salesperson_id", "salesperson_id"),
        CheckConstraint(
            "probability >= 0 AND probability <= 100",
            name="ck_sale_orders_probability_range",
        ),
    )


class SaleOrderLine(BaseModel):
    __tablename__ = "sale_order_lines"

    order_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sale_orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence = Column(Integer, nullable=False, default=0)
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="SET NULL"),
        nullable=True,
    )
    description = Column(Text, nullable=False, default="")
    qty = Column(Numeric(20, 6), nullable=False, default=1)
    price_unit = Column(Numeric(20, 6), nullable=False, default=0)
    discount = Column(Numeric(5, 2), nullable=False, default=0)
    product_uom_id = Column(
        UUID(as_uuid=True),
        ForeignKey("uoms.id", ondelete="SET NULL"),
        nullable=True,
    )
    price_subtotal = Column(Numeric(20, 6), nullable=False, default=0)
    price_tax = Column(Numeric(20, 6), nullable=False, default=0)
    price_total = Column(Numeric(20, 6), nullable=False, default=0)
    #: Odoo's line "Changes Note": what changed on this line against the
    #: previous version, printed under the line on the proposal.
    changes_note = Column(Text, nullable=True)

    order = relationship("SaleOrder", back_populates="lines")
    product = relationship("ProductVariant", foreign_keys=[product_id], lazy="joined")
    uom = relationship("UoM", foreign_keys=[product_uom_id], lazy="joined")
    taxes = relationship(
        "Tax",
        secondary=sale_order_line_taxes,
        lazy="selectin",
    )

    __table_args__ = (Index("ix_sale_order_lines_order_id", "order_id"),)


class SaleOrderInvoiceScheduleLine(BaseModel):
    """One billing stage on a Study Sale order: "30% at Protocol Issued".

    ``stage_id`` names a row of Study Radar's own ``InvoiceScheduleTemplate``
    ("Invoice Schedule Config") — the very config that module already
    generates a study's own billing schedule from. It is a plain UUID rather
    than a foreign key on purpose: ``study_radar`` already depends on
    ``sales`` (a study's ``sale_order_id`` points here — see that column's own
    comment), and a reverse foreign key would make the two modules depend on
    each other. The picker that offers real stages to choose from lives on the
    frontend, which carries no such constraint; ``stage_name`` is snapshotted
    at selection time for the same reason ``sales_bridge.py`` snapshots a
    study's agreed value rather than joining it live — a stage renamed or
    retired later must not make this order's own history unreadable.
    """

    __tablename__ = "sale_order_invoice_schedule_lines"

    order_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sale_orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence = Column(Integer, nullable=False, default=0)
    stage_id = Column(UUID(as_uuid=True), nullable=False)
    stage_name = Column(String(255), nullable=False)
    percentage = Column(Numeric(5, 2), nullable=False)

    order = relationship("SaleOrder", back_populates="invoice_schedule_lines")

    __table_args__ = (
        CheckConstraint(
            "percentage > 0 AND percentage <= 100",
            name="ck_sale_order_invoice_schedule_line_percentage_range",
        ),
        Index(
            "ix_sale_order_invoice_schedule_lines_order_id",
            "order_id",
        ),
    )


# Chatter on quotations (decision N6: the panel, and later the activities,
# are opt-in per model). Registered here, beside the model, the way
# ``purchase`` does it — the registry is an in-memory allow-list read at
# request time, so this has to run when the module is imported.
register_chatter_model(SaleOrder, app_name="sales", title_field="name")
