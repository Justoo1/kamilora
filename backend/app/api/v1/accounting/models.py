import enum
import uuid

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
    Sequence,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.db import register_constraint_message
from core.model import Base, BaseModel

# ── Enumerations ──────────────────────────────────────────────────────────────


class AccountType(str, enum.Enum):
    asset = "asset"
    liability = "liability"
    equity = "equity"
    income = "income"
    expense = "expense"


class JournalType(str, enum.Enum):
    sales = "sales"
    purchase = "purchase"
    cash = "cash"
    bank = "bank"
    misc = "miscellaneous"  # e.g. for write-offs, adjustments, etc.
    credit_card = "credit card"  # for credit card payments (not a bank account)


class InvoiceStatus(str, enum.Enum):
    draft = "draft"
    posted = "posted"
    paid = "paid"
    # Fully reversed by a posted credit note. Distinct from ``paid`` so the UI
    # can show at a glance that the balance was cleared by a reversal, not cash.
    reversed = "reversed"
    # Voided (Odoo's account.move `cancel` state). Reachable from draft
    # directly, or from posted/paid/reversed via Reset to Draft's own
    # unreconcile-and-retire-the-move step, same as Odoo's button_cancel
    # shortcut-resets through draft first. The number is kept, not released.
    cancelled = "cancelled"


class MoveState(str, enum.Enum):
    draft = "draft"
    posted = "posted"


class InvoiceType(str, enum.Enum):
    out_invoice = "out_invoice"  # Customer Invoice
    in_invoice = "in_invoice"  # Vendor Bill
    out_refund = "out_refund"  # Customer Credit Note
    in_refund = "in_refund"  # Vendor Credit Note / Bill Refund


class MoveType(str, enum.Enum):
    out_invoice = "out_invoice"  # Customer invoice
    in_invoice = "in_invoice"  # Vendor bill
    out_refund = "out_refund"  # Customer credit note
    in_refund = "in_refund"  # Vendor credit note
    payment = "payment"
    misc = "misc"


class PaymentState(str, enum.Enum):
    draft = "draft"
    posted = "posted"
    cancelled = "cancelled"


class TaxType(str, enum.Enum):
    sale = "sale"
    purchase = "purchase"
    none = "none"


class TaxAmountType(str, enum.Enum):
    percent = "percent"
    fixed = "fixed"
    division = "division"
    posted = "posted"
    cancelled = "cancelled"


class CashFlowSection(str, enum.Enum):
    operating = "operating"
    investing = "investing"
    financing = "financing"
    unclassified = "unclassified"


# ── Chart of Accounts ─────────────────────────────────────────────────────────


class Account(BaseModel):
    """A ledger account in the chart of accounts."""

    __tablename__ = "accounts"

    code = Column(String(32), nullable=False)
    name = Column(String(255), nullable=False)
    type = Column(
        Enum(AccountType, name="account_type_enum", native_enum=True),
        nullable=False,
    )
    is_reconcilable = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    cash_flow_section = Column(
        Enum(CashFlowSection, name="cash_flow_section_enum", native_enum=True),
        nullable=True,
        default=None,
    )

    # Relationships
    invoice_lines = relationship(
        "InvoiceLine", back_populates="account", passive_deletes=True
    )
    move_lines = relationship(
        "AccountMoveLine", back_populates="account", passive_deletes=True
    )

    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_account_code_per_company"),
        Index("ix_accounts_company_type", "company_id", "type"),
    )

    def __repr__(self) -> str:
        return f"<Account({self.code} — {self.name})>"


# ── Journal ───────────────────────────────────────────────────────────────────


class Journal(BaseModel):
    """An accounting journal (Sales, Purchase, Cash, Bank)."""

    __tablename__ = "journals"

    name = Column(String(255), nullable=False)
    code = Column(String(10), nullable=False)
    type = Column(
        Enum(JournalType, name="journal_type_enum", native_enum=True),
        nullable=False,
    )
    # For a Sales journal: default_debit_account is the AR account.
    # For a Cash/Bank journal: default_debit_account is the Cash/Bank account.
    default_debit_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    default_credit_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Relationships
    default_debit_account = relationship(
        "Account", foreign_keys=[default_debit_account_id]
    )
    default_credit_account = relationship(
        "Account", foreign_keys=[default_credit_account_id]
    )
    invoices = relationship("Invoice", back_populates="journal", passive_deletes=True)
    moves = relationship("AccountMove", back_populates="journal", passive_deletes=True)
    payments = relationship("Payment", back_populates="journal", passive_deletes=True)

    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_journal_code_per_company"),
    )

    def __repr__(self) -> str:
        return f"<Journal({self.code} — {self.name})>"


# ── Journal Entry (Move) ──────────────────────────────────────────────────────


class AccountMove(BaseModel):
    """A double-entry accounting document (journal entry / move).

    One AccountMove groups the balanced debit/credit lines for a single
    financial event (invoice posting, payment, etc.).
    """

    __tablename__ = "account_moves"

    # "/" until the move is posted and gets a sequence number.
    name = Column(String(64), nullable=False, default="/")
    journal_id = Column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )
    date = Column(Date, nullable=False)
    state = Column(
        Enum(MoveState, name="move_state_enum", native_enum=True),
        nullable=False,
        default=MoveState.draft,
    )
    move_type = Column(
        Enum(MoveType, name="move_type_enum", native_enum=True),
        nullable=False,
    )
    ref = Column(String(255), nullable=True)

    # Relationships
    journal = relationship("Journal", back_populates="moves")
    lines = relationship(
        "AccountMoveLine",
        back_populates="move",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("ix_account_moves_company_date", "company_id", "date"),
        Index("ix_account_moves_company_state", "company_id", "state"),
        Index("ix_account_moves_company_type", "company_id", "move_type"),
    )

    def __repr__(self) -> str:
        return f"<AccountMove({self.name} [{self.state}])>"


# ── Journal Entry Lines ───────────────────────────────────────────────────────


class AccountMoveLine(BaseModel):
    """A single debit or credit line within a journal entry.

    Constraints enforced at DB level:
    - debit  >= 0
    - credit >= 0
    - A line cannot carry both a debit and a credit simultaneously.
    """

    __tablename__ = "account_move_lines"

    move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="CASCADE"),
        nullable=False,
    )
    account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )
    name = Column(String(255), nullable=False, default="/")
    debit = Column(Numeric(18, 6), nullable=False, default=0)
    credit = Column(Numeric(18, 6), nullable=False, default=0)
    # Tracks whether this AR/AP line has been reconciled by a payment.
    reconciled = Column(Boolean, nullable=False, default=False)
    # Tracks whether this bank/cash line has been matched to a bank statement line.
    bank_reconciled = Column(Boolean, nullable=False, default=False)

    # ── Reconciliation (outstanding credits / matching codes) ────────────────
    # Derived from acc_partial_reconciles, never decremented in place: this is
    # what makes unreconcile exact (spec 1.5). Maintained only by
    # accounting/reconciliation.py and the register_payment hook that keeps a
    # payment's own bookkeeping in step with it -- never set directly by a
    # client payload.
    amount_residual = Column(Numeric(18, 6), nullable=False, default=0)
    # Foreign-currency residual. Column kept for a future multi-currency
    # reconcile; the engine does not compute it today (single-currency data).
    amount_residual_currency = Column(Numeric(18, 6), nullable=True)
    full_reconcile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("acc_full_reconciles.id", ondelete="SET NULL"),
        nullable=True,
    )
    # "A123" once fully matched, the literal "P" while only partially matched,
    # NULL while open. Stored and indexed for the Journal Items "Matching"
    # filter; re-derived by the service on every reconcile/unreconcile.
    matching_number = Column(String(20), nullable=True)
    # The term's due date, when this line carries one. Falls back to the
    # move's own date for sorting when NULL (spec 1.4's pairing order).
    date_maturity = Column(Date, nullable=True)

    # Relationships
    move = relationship("AccountMove", back_populates="lines")
    account = relationship("Account", back_populates="move_lines")
    full_reconcile = relationship("AccFullReconcile", foreign_keys=[full_reconcile_id])

    __table_args__ = (
        CheckConstraint("debit >= 0", name="ck_move_line_debit_non_negative"),
        CheckConstraint("credit >= 0", name="ck_move_line_credit_non_negative"),
        CheckConstraint(
            "NOT (debit > 0 AND credit > 0)",
            name="ck_move_line_not_both_debit_and_credit",
        ),
        Index("ix_account_move_lines_move", "move_id"),
        Index("ix_account_move_lines_account", "account_id"),
        Index("ix_account_move_lines_reconciled", "reconciled"),
        Index("ix_account_move_lines_bank_reconciled", "bank_reconciled"),
        Index("ix_account_move_lines_matching_number", "matching_number"),
        Index(
            "ix_account_move_lines_account_reconciled_partner",
            "account_id",
            "reconciled",
            "partner_id",
        ),
        Index(
            "ix_account_move_lines_open_items",
            "account_id",
            "partner_id",
            postgresql_where=text("reconciled = false AND amount_residual <> 0"),
        ),
    )

    def __repr__(self) -> str:
        return f"<AccountMoveLine(D={self.debit} C={self.credit} @ {self.account_id})>"


# ── Reconciliation (outstanding credits / matching codes) ────────────────────

# A free-standing Postgres sequence (not a column default), so
# reconciliation.py can pull "A<n>" codes that never collide and never get
# reused, independent of any row's primary key. Attached to this metadata so
# `Base.metadata.create_all()` -- what the test suite builds its schema from
# -- creates it too; the Alembic migration creates the same physical sequence
# in every other environment.
acc_matching_code_seq = Sequence("acc_matching_code_seq", metadata=Base.metadata)


class AccFullReconcile(BaseModel):
    """A completed match: every line in its connected group nets to zero.

    ``name`` is the matching code shown to users (``A123``). Never reused
    after an unreconcile -- a later reconcile that completes the same group
    creates a new row with a new code, matching Odoo's own behaviour (spec
    6.1), so codes are stable history rather than a live pointer.
    """

    __tablename__ = "acc_full_reconciles"

    name = Column(String(20), nullable=False)
    # Unused today (single currency, no exchange journal activity) -- kept so
    # a foreign-currency exchange-difference entry has somewhere to be
    # recorded without a later migration.
    exchange_move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_acc_full_reconcile_name_per_company"
        ),
    )

    def __repr__(self) -> str:
        return f"<AccFullReconcile({self.name})>"


class AccPartialReconcile(BaseModel):
    """One pairing between a debit line and a credit line (spec 1.4/1.5).

    ``amount`` is always positive, in company currency. A full reconcile's
    lines are exactly the connected component reachable through these rows;
    deleting one is what "unreconcile" means.
    """

    __tablename__ = "acc_partial_reconciles"

    debit_line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_move_lines.id", ondelete="CASCADE"),
        nullable=False,
    )
    credit_line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_move_lines.id", ondelete="CASCADE"),
        nullable=False,
    )
    amount = Column(Numeric(18, 6), nullable=False)
    amount_currency = Column(Numeric(18, 6), nullable=True)
    max_date = Column(Date, nullable=False)
    full_reconcile_id = Column(
        UUID(as_uuid=True),
        ForeignKey("acc_full_reconciles.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    debit_line = relationship("AccountMoveLine", foreign_keys=[debit_line_id])
    credit_line = relationship("AccountMoveLine", foreign_keys=[credit_line_id])
    full_reconcile = relationship("AccFullReconcile", foreign_keys=[full_reconcile_id])

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_acc_partial_reconcile_amount_positive"),
        CheckConstraint(
            "debit_line_id <> credit_line_id",
            name="ck_acc_partial_reconcile_distinct_lines",
        ),
        Index("ix_acc_partial_reconciles_debit_line", "debit_line_id"),
        Index("ix_acc_partial_reconciles_credit_line", "credit_line_id"),
        Index("ix_acc_partial_reconciles_full_reconcile", "full_reconcile_id"),
    )

    def __repr__(self) -> str:
        return f"<AccPartialReconcile({self.amount})>"


class ReconciliationAction(str, enum.Enum):
    reconcile = "reconcile"
    unreconcile = "unreconcile"


class AccReconciliationLog(BaseModel):
    """Append-only audit trail for every reconcile/unreconcile (spec 3.1).

    Nothing else in the app tracks this: Chatter tracks column changes on one
    model, and a single reconcile touches several lines across potentially
    several moves at once, several of which may belong to no Chatter-enabled
    document at all. One row per action; never edited or deleted.
    """

    __tablename__ = "acc_reconciliation_log"

    action = Column(
        Enum(
            ReconciliationAction,
            name="acc_reconciliation_action_enum",
            native_enum=True,
        ),
        nullable=False,
    )
    line_ids = Column(JSONB, nullable=False, server_default="[]")
    partial_ids = Column(JSONB, nullable=False, server_default="[]")
    matching_code = Column(String(20), nullable=True)
    amount = Column(Numeric(18, 6), nullable=False)
    reason = Column(Text, nullable=True)
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        Index("ix_acc_reconciliation_log_company_at", "company_id", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<AccReconciliationLog({self.action} {self.amount})>"


# ── Taxes ─────────────────────────────────────────────────────────────────────

invoice_line_taxes = Table(
    "invoice_line_taxes",
    Base.metadata,
    Column(
        "invoice_line_id",
        UUID(as_uuid=True),
        ForeignKey("invoice_lines.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tax_id",
        UUID(as_uuid=True),
        ForeignKey("taxes.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class TaxGroup(BaseModel):
    """Logical grouping of taxes displayed together on invoices (e.g. 'VAT')."""

    __tablename__ = "tax_groups"

    name = Column(String(128), nullable=False)
    sequence = Column(Integer, nullable=False, default=10)

    taxes = relationship("Tax", back_populates="tax_group", passive_deletes=True)

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_tax_group_name_per_company"),
    )

    def __repr__(self) -> str:
        return f"<TaxGroup({self.name})>"


class Tax(BaseModel):
    """A tax definition — mirrors Odoo 14 account.tax.

    amount_type:
      percent  — tax = base × amount / 100
      fixed    — tax = amount × quantity
      division — tax = base × amount / (100 − amount)  (tax is a share of the gross)

    price_include: when True the amount in price_unit already contains this tax;
      the net base is back-calculated before posting.
    include_base_amount: when True this tax's amount is added to the running base
      so subsequent taxes (higher sequence) are computed on the augmented base.
    """

    __tablename__ = "taxes"

    name = Column(String(128), nullable=False)
    description = Column(String(64), nullable=True)
    type_tax_use = Column(
        Enum(TaxType, name="tax_type_enum", native_enum=True),
        nullable=False,
        default=TaxType.sale,
    )
    amount_type = Column(
        Enum(TaxAmountType, name="tax_amount_type_enum", native_enum=True),
        nullable=False,
        default=TaxAmountType.percent,
    )
    amount = Column(Numeric(16, 4), nullable=False, default=0)
    price_include = Column(Boolean, nullable=False, default=False)
    include_base_amount = Column(Boolean, nullable=False, default=False)
    active = Column(Boolean, nullable=False, default=True)
    sequence = Column(Integer, nullable=False, default=1)
    tax_group_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tax_groups.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Account used when posting the tax portion of a sales invoice / purchase bill.
    account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Account used when the tax appears on a credit note / refund.
    refund_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )

    tax_group = relationship("TaxGroup", back_populates="taxes")
    account = relationship("Account", foreign_keys=[account_id])
    refund_account = relationship("Account", foreign_keys=[refund_account_id])
    invoice_lines = relationship(
        "InvoiceLine",
        secondary="invoice_line_taxes",
        back_populates="taxes",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("ix_taxes_company_type", "company_id", "type_tax_use"),
        Index("ix_taxes_active", "company_id", "active"),
    )

    def __repr__(self) -> str:
        return f"<Tax({self.name} {self.amount}% [{self.amount_type}])>"


# ── Invoice ───────────────────────────────────────────────────────────────────


class Invoice(Chattered, BaseModel):
    """A customer invoice.

    Lifecycle:  draft → posted (generates AccountMove) → paid (reconciled).

    Chatter-enabled (CB-24): a change to any column below is logged old → new
    automatically; creation, line edits, payments and reversals are logged by
    ``audit.py``. One thread per document, whatever its type.
    """

    __tablename__ = "invoices"
    __chatter_model__ = "invoices"
    __chatter_track__ = {
        "status": "Status",
        "number": "Number",
        "partner_id": "Partner",
        "journal_id": "Journal",
        "date": "Date",
        "due_date": "Due date",
        "ref": "Reference",
        "currency": "Currency",
        "note": "Notes",
    }

    # "/" until posted; becomes e.g. "INV/2026/00001" on posting.
    number = Column(String(64), nullable=False, default="/")
    invoice_type = Column(
        Enum(InvoiceType, name="invoice_type_enum", native_enum=True),
        nullable=False,
        default=InvoiceType.out_invoice,
        server_default="out_invoice",
    )
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="RESTRICT"),
        nullable=False,
    )
    journal_id = Column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Set when the invoice is posted (journal entry generated).
    move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )
    date = Column(Date, nullable=False)
    due_date = Column(Date, nullable=True)
    status = Column(
        Enum(InvoiceStatus, name="invoice_status_enum", native_enum=True),
        nullable=False,
        default=InvoiceStatus.draft,
    )
    currency = Column(String(3), nullable=False, default="USD")
    amount_untaxed = Column(Numeric(18, 6), nullable=False, default=0)
    amount_tax = Column(Numeric(18, 6), nullable=False, default=0)
    amount_total = Column(Numeric(18, 6), nullable=False, default=0)
    # Outstanding balance — decreases as payments are reconciled.
    amount_residual = Column(Numeric(18, 6), nullable=False, default=0)
    ref = Column(String(255), nullable=True)
    # Sponsor-supplied purchase order number, shown on the printed invoice —
    # distinct from `ref` (an internal free-text note) and from
    # `purchase_order_id` (the FK linking a *bill* to the PO it was raised
    # from; this is the customer's own PO reference printed on an invoice).
    po_number = Column(String(100), nullable=True)
    study_number = Column(String(100), nullable=True)
    note = Column(Text, nullable=True)
    # For credit notes: the invoice/bill this note reverses.
    source_invoice_id = Column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Purchase order this bill was created from (step 4 integration).
    purchase_order_id = Column(
        UUID(as_uuid=True),
        ForeignKey("purchase_orders.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Relationships
    lines = relationship(
        "InvoiceLine",
        back_populates="invoice",
        cascade="all, delete-orphan",
        passive_deletes=True,
        # Lines come back in the order they were entered. Ids are random and
        # every line of one save shares created_at, so neither orders them.
        order_by=lambda: [InvoiceLine.sequence, InvoiceLine.id],
    )
    move = relationship("AccountMove", foreign_keys=[move_id])
    journal = relationship("Journal", back_populates="invoices")
    payments = relationship("Payment", back_populates="invoice", passive_deletes=True)
    purchase_order = relationship("PurchaseOrder", foreign_keys=[purchase_order_id])

    __table_args__ = (
        Index("ix_invoices_company_status", "company_id", "status"),
        Index("ix_invoices_company_partner", "company_id", "partner_id"),
        Index("ix_invoices_company_date", "company_id", "date"),
        Index("ix_invoices_company_type", "company_id", "invoice_type"),
        Index(
            "ix_invoices_company_purchase_order_id", "company_id", "purchase_order_id"
        ),
        # A purchase order carries at most one bill. Partial, so a reversed bill
        # frees the order to be billed again (migration 8a9b0c1d2e3f). A
        # cancelled bill frees it the same way (migration adding `cancelled`).
        Index(
            "uq_invoices_one_live_per_po",
            "purchase_order_id",
            unique=True,
            postgresql_where=text(
                "purchase_order_id IS NOT NULL AND status NOT IN ('reversed', 'cancelled')"
            ),
        ),
    )

    def __repr__(self) -> str:
        return f"<Invoice({self.number} [{self.status}])>"


register_chatter_model(
    Invoice, app_name="accounting", title_field="number", label="Invoice"
)


# ── Invoice Lines ─────────────────────────────────────────────────────────────


class InvoiceLine(BaseModel):
    """A single line on a customer invoice."""

    __tablename__ = "invoice_lines"

    invoice_id = Column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Should reference an income/revenue account.
    account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # NAP-141 — what this line is actually for. Points at the *variant* rather
    # than the template, because that is what quants and stock moves hang off,
    # so a line resolves to something countable. Nullable: plenty of lines are
    # services, freight or one-off charges with no product behind them.
    product_id = Column(
        UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Rich text (sanitized HTML) — supports tables/styling like Odoo.
    description = Column(Text, nullable=False)
    # Position on the document, from 0 in the order the lines were entered.
    sequence = Column(Integer, nullable=False, default=0, server_default="0")
    quantity = Column(Numeric(18, 6), nullable=False, default=1)
    price_unit = Column(Numeric(18, 6), nullable=False, default=0)
    discount = Column(Numeric(5, 2), nullable=False, default=0)
    # Tax-exclusive net base: quantity × discounted_price with inclusive taxes stripped out.
    subtotal = Column(Numeric(18, 6), nullable=False, default=0)
    # Total tax amount on this line (sum of all applied taxes).
    price_tax = Column(Numeric(18, 6), nullable=False, default=0)
    # subtotal + price_tax
    price_total = Column(Numeric(18, 6), nullable=False, default=0)

    # Purchase order line this bill line was created from (step 4 integration).
    purchase_order_line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("purchase_order_lines.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Relationships
    invoice = relationship("Invoice", back_populates="lines")
    account = relationship("Account", back_populates="invoice_lines")
    purchase_order_line = relationship(
        "PurchaseOrderLine", foreign_keys=[purchase_order_line_id]
    )
    settlements = relationship(
        "StockSettlement",
        back_populates="invoice_line",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    taxes = relationship(
        "Tax",
        secondary="invoice_line_taxes",
        back_populates="invoice_lines",
        lazy="joined",
    )

    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_invoice_line_qty_positive"),
        CheckConstraint("price_unit >= 0", name="ck_invoice_line_price_non_negative"),
        Index("ix_invoice_lines_invoice", "invoice_id"),
        Index("ix_invoice_lines_purchase_order_line_id", "purchase_order_line_id"),
    )

    def __repr__(self) -> str:
        return f"<InvoiceLine({self.description!r} × {self.quantity})>"


class StockSettlement(BaseModel):
    """How much of a stock move a document line settles (NAP-141).

    A row here says "this bill line covers 6 of the 10 units that receipt
    brought in". That is deliberately many-to-many with a quantity rather than
    a foreign key on the line, because both directions genuinely happen: one
    bill can cover several receipts, and one receipt can be billed across
    several bills as goods are invoiced piecemeal.

    The quantity is what makes partial settlement expressible at all — without
    it a link could only ever mean "all of it", and Stock Input would jump
    straight to zero the moment any bill referenced the receipt.
    """

    __tablename__ = "stock_settlements"

    invoice_line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("invoice_lines.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stock_move_id = Column(
        UUID(as_uuid=True),
        # RESTRICT, not CASCADE: a settled stock move is part of an audit
        # trail. Deleting it would silently unbalance a posted entry.
        ForeignKey("stock_moves.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    quantity = Column(Numeric(18, 6), nullable=False, default=0)

    invoice_line = relationship("InvoiceLine", back_populates="settlements")
    stock_move = relationship("StockMove", foreign_keys=[stock_move_id])

    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_stock_settlement_qty_positive"),
        UniqueConstraint(
            "invoice_line_id",
            "stock_move_id",
            name="uq_stock_settlement_line_move",
        ),
    )

    def __repr__(self) -> str:
        return f"<StockSettlement({self.quantity} of move {self.stock_move_id})>"


# ── Payment ───────────────────────────────────────────────────────────────────


class Payment(BaseModel):
    """A cash or bank payment that settles an invoice.

    Posting a Payment generates a journal entry:
    - Debit:  Cash / Bank  (payment journal's default_debit_account)
    - Credit: Accounts Receivable  (invoice journal's default_debit_account)
    """

    __tablename__ = "payments"

    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="RESTRICT"),
        nullable=False,
    )
    journal_id = Column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invoice_id = Column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Set when the payment is registered (journal entry generated).
    move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )
    date = Column(Date, nullable=False)
    amount = Column(Numeric(18, 6), nullable=False)
    currency = Column(String(3), nullable=False, default="USD")
    ref = Column(String(255), nullable=True)
    state = Column(
        Enum(PaymentState, name="payment_state_enum", native_enum=True),
        nullable=False,
        default=PaymentState.draft,
    )

    # Relationships
    journal = relationship("Journal", back_populates="payments")
    invoice = relationship("Invoice", back_populates="payments")
    move = relationship("AccountMove", foreign_keys=[move_id])

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_payment_amount_positive"),
        Index("ix_payments_company_date", "company_id", "date"),
        Index("ix_payments_company_partner", "company_id", "partner_id"),
    )

    @property
    def payment_type(self) -> str | None:
        if self.invoice is None:
            return None
        t = self.invoice.invoice_type
        if hasattr(t, "value"):
            t = t.value
        return "inbound" if t == "out_invoice" else "outbound"

    @property
    def move_name(self) -> str | None:
        return self.move.name if self.move else None

    @property
    def is_reconciled(self) -> bool:
        """Whether this payment's settlement line is currently matched to
        anything -- the same question Odoo's own ``is_reconciled`` on
        ``account.payment`` answers, computed the same way: off the move's
        own lines, not a column on the payment. A cancelled payment (no
        ``move_id``) is never reconciled."""
        if self.move is None:
            return False
        return any(line.reconciled for line in self.move.lines)

    def __repr__(self) -> str:
        return f"<Payment({self.amount} {self.currency} [{self.state}])>"


# ── Bank Reconciliation ───────────────────────────────────────────────────────


class BankStatementState(str, enum.Enum):
    draft = "draft"
    open = "open"
    reconciled = "reconciled"
    cancelled = "cancelled"


class BankStatement(BaseModel):
    """A bank account statement covering a specific period.

    Created manually or by importing a CSV/OFX file.  Each line represents
    a single bank transaction; the reconciliation wizard matches lines to
    outstanding GL entries (AccountMoveLines on the bank account).
    """

    __tablename__ = "bank_statements"

    journal_id = Column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # e.g. "STM/2026/06/00001" — auto-generated on creation
    name = Column(String(64), nullable=False)
    # Statement end date (the date on the paper/electronic statement)
    date = Column(Date, nullable=False)
    balance_start = Column(Numeric(18, 6), nullable=False, default=0)
    balance_end_statement = Column(Numeric(18, 6), nullable=False, default=0)
    state = Column(
        Enum(BankStatementState, name="bank_statement_state_enum", native_enum=True),
        nullable=False,
        default=BankStatementState.draft,
    )

    # Relationships
    journal = relationship("Journal")
    lines = relationship(
        "BankStatementLine",
        back_populates="statement",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="BankStatementLine.sequence",
    )

    __table_args__ = (
        Index("ix_bank_statements_journal_id", "journal_id"),
        Index("ix_bank_statements_company_state", "company_id", "state"),
        Index("ix_bank_statements_company_date", "company_id", "date"),
    )

    def __repr__(self) -> str:
        return f"<BankStatement({self.name} [{self.state}])>"


class BankStatementLine(BaseModel):
    """A single transaction line within a bank statement."""

    __tablename__ = "bank_statement_lines"

    statement_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bank_statements.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence = Column(Integer, nullable=False, default=0)
    date = Column(Date, nullable=False)
    # Bank reference / memo (e.g. "CHQ 001234", "WIRE REF: 9999")
    payment_ref = Column(String(255), nullable=True)
    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Positive = money in (credit on bank statement), negative = money out
    amount = Column(Numeric(18, 6), nullable=False)
    running_balance = Column(Numeric(18, 6), nullable=True)
    narration = Column(Text, nullable=True)
    is_reconciled = Column(Boolean, nullable=False, default=False)
    # The GL journal entry created when this line is fully reconciled (write-off
    # entries or auto-entries live here).  NULL until reconciled.
    move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Relationships
    statement = relationship("BankStatement", back_populates="lines")
    partner = relationship("Partner", foreign_keys=[partner_id])
    move = relationship("AccountMove", foreign_keys=[move_id])
    matched_moves = relationship(
        "BankStatementLineMove",
        back_populates="statement_line",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("ix_bank_statement_lines_statement_id", "statement_id"),
        Index("ix_bank_statement_lines_is_reconciled", "is_reconciled"),
        Index("ix_bank_statement_lines_company_date", "company_id", "date"),
    )

    def __repr__(self) -> str:
        return f"<BankStatementLine({self.date} {self.amount})>"


class BankStatementLineMove(Base):
    """Junction table linking a bank statement line to one or more GL entries.

    Supports partial matching: a single statement line can be reconciled
    against multiple AccountMoveLines (e.g. several payments batched by the bank),
    and each junction record carries the matched amount for that sub-link.
    """

    __tablename__ = "bank_statement_line_moves"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    statement_line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("bank_statement_lines.id", ondelete="CASCADE"),
        nullable=False,
    )
    move_line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_move_lines.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Amount matched in this particular junction (for partial-match support)
    amount = Column(Numeric(18, 6), nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=True,
    )

    # Relationships
    statement_line = relationship("BankStatementLine", back_populates="matched_moves")
    move_line = relationship("AccountMoveLine")

    __table_args__ = (
        Index("ix_bank_statement_line_moves_statement_line_id", "statement_line_id"),
        Index("ix_bank_statement_line_moves_move_line_id", "move_line_id"),
    )


# ── Budgets ───────────────────────────────────────────────────────────────────


class BudgetState(str, enum.Enum):
    draft = "draft"
    approved = "approved"
    cancelled = "cancelled"


#: The longest budget name (the column's length, CB-10).
BUDGET_NAME_MAX = 128
#: The longest note on a budget line.
BUDGET_LINE_NOTE_MAX = 255


class AccBudget(Chattered, BaseModel):
    """A budget: an amount per income or expense account over a date range.

    Lifecycle (one map, enforced in ``budgets.py``): draft → approved (lines
    and header read-only) → back to draft with a reason; draft or approved →
    cancelled; cancelled → back to draft with a reason. Only drafts can be
    edited or deleted. Budget vs actual (``reports.py``) reads posted journal
    lines in the range.

    Chatter-enabled: header changes are tracked old → new; creation, line
    edits, state changes and duplication are logged by ``budgets.py``.
    """

    __tablename__ = "acc_budgets"
    __chatter_model__ = "acc_budgets"
    __chatter_track__ = {
        "name": "Name",
        "date_from": "Start date",
        "date_to": "End date",
        "notes": "Notes",
    }

    # Stored normalised (trimmed, inner spaces collapsed), so lower(name) is
    # the whole "same name" key of the unique index.
    name = Column(String(BUDGET_NAME_MAX), nullable=False)
    date_from = Column(Date, nullable=False)
    date_to = Column(Date, nullable=False)
    state = Column(
        Enum(BudgetState, name="acc_budget_state", native_enum=True),
        nullable=False,
        default=BudgetState.draft,
        server_default="draft",
    )
    notes = Column(Text, nullable=True)

    lines = relationship(
        "AccBudgetLine",
        back_populates="budget",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("uq_acc_budgets_name", "company_id", text("lower(name)"), unique=True),
        Index("ix_acc_budgets_company_state", "company_id", "state"),
        CheckConstraint("date_to >= date_from", name="ck_acc_budgets_date_order"),
    )

    def __repr__(self) -> str:
        return f"<AccBudget({self.name} [{self.state}])>"


register_chatter_model(
    AccBudget, app_name="budgets", title_field="name", label="Budget"
)


class AccBudgetLine(BaseModel):
    """One income or expense account's amount on a budget (one per account)."""

    __tablename__ = "acc_budget_lines"

    budget_id = Column(
        UUID(as_uuid=True),
        ForeignKey("acc_budgets.id", ondelete="CASCADE"),
        nullable=False,
    )
    account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    amount = Column(Numeric(12, 2), nullable=False, default=0, server_default="0")
    note = Column(String(BUDGET_LINE_NOTE_MAX), nullable=True)

    budget = relationship("AccBudget", back_populates="lines")
    account = relationship("Account")

    __table_args__ = (
        UniqueConstraint(
            "budget_id", "account_id", name="uq_acc_budget_lines_budget_account"
        ),
        CheckConstraint("amount >= 0", name="ck_acc_budget_lines_amount"),
        Index("ix_acc_budget_lines_budget", "budget_id"),
        Index("ix_acc_budget_lines_account", "account_id"),
    )

    def __repr__(self) -> str:
        return f"<AccBudgetLine({self.account_id} {self.amount})>"


register_constraint_message(
    "uq_acc_budgets_name", "A budget with this name already exists."
)
register_constraint_message(
    "uq_acc_budget_lines_budget_account",
    "An account can appear only once on a budget.",
)
register_constraint_message(
    "ck_acc_budgets_date_order", "End date must be on or after Start date."
)
register_constraint_message(
    "acc_budget_lines_account_id_fkey",
    "This account is used on a budget and can't be deleted. Archive it instead.",
)
