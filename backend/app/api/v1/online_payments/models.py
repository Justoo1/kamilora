"""Online payments — ORM models (tables ``opay_*``).

``OpaySettings`` holds a company's gateway keys (the secret encrypted with
``ENCRYPTION_KEY``), who bears the gateway's charge and the accounts money
is booked to. ``OpayTransaction`` is one attempt to pay, from the moment the
payer is sent to the gateway until it is booked (or failed, or abandoned).
``OpaySettlement`` is one payout from the gateway, recorded in the books.

A transaction says what it was for through ``purpose`` (a key registered in
``purposes.py``) and ``context``; ``subject_id``/``subject_label`` name the
student or application it was for, for lists and search, with no foreign
key, since the purpose's tables are another app's.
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
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.db import register_constraint_message
from core.model import BaseModel

REFERENCE_LEN = 40
EMAIL_LEN = 254
LABEL_LEN = 200
REASON_LEN = 500


class Provider(str, enum.Enum):
    paystack = "paystack"
    #: Development only (``ONLINE_PAYMENTS_SANDBOX``): a hosted page inside
    #: the app with Pay and Decline buttons.
    sandbox = "sandbox"


PROVIDER_LABELS = {"paystack": "Paystack", "sandbox": "Sandbox (development)"}


class TxnStatus(str, enum.Enum):
    pending = "pending"  # sent to the gateway, not paid yet
    processing = "processing"  # paid; being booked now
    paid = "paid"  # paid and booked
    failed = "failed"  # the gateway refused or the payer cancelled
    abandoned = "abandoned"  # never finished; a late success still books
    needs_attention = "needs_attention"  # money taken but not booked


TXN_STATUS_LABELS = {
    "pending": "Pending",
    "processing": "Recording",
    "paid": "Paid",
    "failed": "Failed",
    "abandoned": "Abandoned",
    "needs_attention": "Needs attention",
}


class CreditState(str, enum.Enum):
    open = "open"  # held for the family, to apply or refund
    applied = "applied"
    refund_pending = "refund_pending"
    refunded = "refunded"


CREDIT_STATE_LABELS = {
    "open": "Credit held",
    "applied": "Credit applied",
    "refund_pending": "Refund pending",
    "refunded": "Refunded",
}


class StartedVia(str, enum.Enum):
    portal = "portal"
    pay_link = "pay_link"
    admissions = "admissions"
    #: A school paying its subscription (Phase 15d, ``tenants/billing.py``).
    subscription = "subscription"


STARTED_VIA_LABELS = {
    "portal": "Family portal",
    "pay_link": "Emailed pay link",
    "admissions": "Application status page",
    "subscription": "School subscription",
}


class SettlementStatus(str, enum.Enum):
    recorded = "recorded"
    undone = "undone"


class OpaySettings(Chattered, BaseModel):
    """One row per company, created on first read."""

    __tablename__ = "opay_settings"
    __chatter_model__ = "opay_settings"
    __chatter_track__ = {
        "enabled": "Online payments on",
        "provider": "Provider",
        "payer_bears_charge": "Payer pays the charge",
        "charge_percent": "Charge rate (%)",
        "minimum_amount": "Smallest amount online",
        "pay_links_in_emails": "Pay links in emails",
    }
    __chatter_labels__ = {"provider": PROVIDER_LABELS}

    enabled = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    provider = Column(
        Enum(Provider, name="opay_provider", native_enum=True),
        nullable=False,
        default=Provider.paystack,
        server_default=Provider.paystack.value,
    )
    public_key = Column(String(200), nullable=True)
    #: Fernet-encrypted (``core.security.encrypt_secret``); never sent out.
    secret_key_enc = Column(Text, nullable=True)
    #: The secret key's last four characters, to show which key is set.
    secret_key_hint = Column(String(8), nullable=True)
    keys_checked_at = Column(DateTime(timezone=True), nullable=True)
    #: True: the payer pays the gateway's charge on top, so the school nets
    #: the amount. False: the school absorbs it.
    payer_bears_charge = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    charge_percent = Column(
        Numeric(5, 2), nullable=False, default=1.95, server_default="1.95"
    )
    minimum_amount = Column(
        Numeric(12, 2), nullable=False, default=1, server_default="1.00"
    )
    pay_links_in_emails = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    #: A bank-type journal whose default debit account is the clearing
    #: account: money held at the gateway until it pays out.
    journal_id = Column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="SET NULL"),
        nullable=True,
    )
    charges_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
    )

    journal = relationship("Journal", lazy="joined")
    charges_account = relationship("Account", lazy="joined")

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_opay_settings_company"),
        CheckConstraint(
            "charge_percent >= 0 AND charge_percent < 20",
            name="ck_opay_settings_charge_percent",
        ),
        CheckConstraint(
            "minimum_amount >= 0.01 AND minimum_amount <= 9999999999.99",
            name="ck_opay_settings_minimum",
        ),
    )

    @property
    def title(self) -> str:
        return "Online payment settings"


register_chatter_model(
    OpaySettings, app_name="fees", title_field="title", label="Online payment settings"
)


class OpaySettlement(Chattered, BaseModel):
    """A gateway payout recorded in the books: Dr bank (received) and Dr
    gateway charges / Cr clearing (both)."""

    __tablename__ = "opay_settlements"
    __chatter_model__ = "opay_settlements"
    __chatter_track__ = {"status": "Status"}
    __chatter_labels__ = {"status": {"recorded": "Recorded", "undone": "Undone"}}

    provider = Column(
        Enum(Provider, name="opay_provider", native_enum=True, create_type=False),
        nullable=False,
    )
    provider_settlement_id = Column(String(64), nullable=False)
    #: The day the gateway says it paid out.
    settled_on = Column(Date, nullable=True)
    #: The day of the journal entry.
    date = Column(Date, nullable=False)
    bank_journal_id = Column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="RESTRICT"),
        nullable=False,
    )
    amount_received = Column(Numeric(12, 2), nullable=False)
    charges = Column(Numeric(12, 2), nullable=False, default=0, server_default="0")
    move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )
    status = Column(
        Enum(SettlementStatus, name="opay_settlement_status", native_enum=True),
        nullable=False,
        default=SettlementStatus.recorded,
        server_default=SettlementStatus.recorded.value,
    )
    undo_reason = Column(String(REASON_LEN), nullable=True)
    undone_at = Column(DateTime(timezone=True), nullable=True)
    undone_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    recorded_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    bank_journal = relationship("Journal", lazy="joined")
    move = relationship("AccountMove", foreign_keys=[move_id])
    recorded_by = relationship("User", foreign_keys=[recorded_by_id])
    undone_by = relationship("User", foreign_keys=[undone_by_id])

    __table_args__ = (
        Index(
            "uq_opay_settlements_recorded",
            "company_id",
            "provider",
            "provider_settlement_id",
            unique=True,
            postgresql_where=text("status = 'recorded'"),
        ),
        CheckConstraint(
            "amount_received >= 0 AND amount_received <= 9999999999.99",
            name="ck_opay_settlements_received",
        ),
        CheckConstraint(
            "charges >= 0 AND charges <= 9999999999.99",
            name="ck_opay_settlements_charges",
        ),
    )

    @property
    def title(self) -> str:
        return f"Payout {self.provider_settlement_id}"


register_chatter_model(
    OpaySettlement, app_name="fees", title_field="title", label="Gateway payout"
)
register_constraint_message(
    "uq_opay_settlements_recorded", "This payout has already been recorded."
)


class OpayTransaction(Chattered, BaseModel):
    __tablename__ = "opay_transactions"
    __chatter_model__ = "opay_transactions"
    __chatter_track__ = {"status": "Status", "credit_state": "Credit"}
    __chatter_labels__ = {
        "status": TXN_STATUS_LABELS,
        "credit_state": CREDIT_STATE_LABELS,
    }

    reference = Column(String(REFERENCE_LEN), nullable=False)
    purpose = Column(String(40), nullable=False)
    #: What the purpose needs to book it (student and bills, application).
    context = Column(JSONB, nullable=False, default=dict, server_default="{}")
    #: The student or application it is for (no foreign key: another app's).
    subject_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    subject_label = Column(String(LABEL_LEN), nullable=True)
    description = Column(String(255), nullable=False)
    status = Column(
        Enum(TxnStatus, name="opay_txn_status", native_enum=True),
        nullable=False,
        default=TxnStatus.pending,
        server_default=TxnStatus.pending.value,
    )
    provider = Column(
        Enum(Provider, name="opay_provider", native_enum=True, create_type=False),
        nullable=False,
    )
    #: What goes to the purpose (the bills, the fee).
    amount = Column(Numeric(12, 2), nullable=False)
    #: The gateway charge the payer pays on top (0 when the school bears it).
    charge = Column(Numeric(12, 2), nullable=False, default=0, server_default="0")
    #: What the payer is charged: amount + charge.
    total = Column(Numeric(12, 2), nullable=False)
    currency = Column(String(3), nullable=False)
    payer_email = Column(String(EMAIL_LEN), nullable=False)
    payer_name = Column(String(120), nullable=True)
    started_via = Column(
        Enum(StartedVia, name="opay_started_via", native_enum=True), nullable=False
    )
    started_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    #: Where the payer is sent back to (the purpose's return page).
    return_url = Column(String(1000), nullable=True)

    provider_txn_id = Column(String(64), nullable=True)
    channel = Column(String(30), nullable=True)
    #: What the gateway kept, as it reported it.
    gateway_fee = Column(Numeric(12, 2), nullable=True)
    gateway_status = Column(String(30), nullable=True)
    paid_at = Column(DateTime(timezone=True), nullable=True)
    checked_at = Column(DateTime(timezone=True), nullable=True)
    processing_started_at = Column(DateTime(timezone=True), nullable=True)
    booked_at = Column(DateTime(timezone=True), nullable=True)
    #: Why it needs attention.
    attention = Column(String(REASON_LEN), nullable=True)

    #: What booking it made (a fee receipt, an application), for a link.
    result_model = Column(String(60), nullable=True)
    result_id = Column(UUID(as_uuid=True), nullable=True)
    result_label = Column(String(LABEL_LEN), nullable=True)
    #: The entry booking a payer-borne charge (Dr clearing / Cr charges).
    charge_move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )

    #: Money taken that could go nowhere: held for the family.
    credit_amount = Column(
        Numeric(12, 2), nullable=False, default=0, server_default="0"
    )
    credit_state = Column(
        Enum(CreditState, name="opay_credit_state", native_enum=True), nullable=True
    )
    #: A fee credit is an accounting payment on the family's contact with no
    #: invoice; an application fee paid twice is an entry to income.
    credit_payment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("payments.id", ondelete="SET NULL"),
        nullable=True,
    )
    credit_move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )

    refund_provider_id = Column(String(64), nullable=True)
    refund_amount = Column(Numeric(12, 2), nullable=True)
    refund_reason = Column(String(REASON_LEN), nullable=True)
    refund_requested_at = Column(DateTime(timezone=True), nullable=True)
    refund_requested_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    refund_done_at = Column(DateTime(timezone=True), nullable=True)
    #: The entry taking a refunded amount back out of the clearing account.
    refund_move_id = Column(
        UUID(as_uuid=True),
        ForeignKey("account_moves.id", ondelete="SET NULL"),
        nullable=True,
    )

    settlement_id = Column(
        UUID(as_uuid=True),
        ForeignKey("opay_settlements.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    started_by = relationship("User", foreign_keys=[started_by_id])
    refund_requested_by = relationship("User", foreign_keys=[refund_requested_by_id])
    settlement = relationship("OpaySettlement", foreign_keys=[settlement_id])

    __table_args__ = (
        UniqueConstraint("reference", name="uq_opay_transactions_reference"),
        Index("ix_opay_transactions_company_created", "company_id", "created_at"),
        Index("ix_opay_transactions_company_status", "company_id", "status"),
        CheckConstraint(
            "amount > 0 AND amount <= 9999999999.99", name="ck_opay_transactions_amount"
        ),
        CheckConstraint("charge >= 0", name="ck_opay_transactions_charge"),
        CheckConstraint("total = amount + charge", name="ck_opay_transactions_total"),
        CheckConstraint("credit_amount >= 0", name="ck_opay_transactions_credit"),
    )

    @property
    def title(self) -> str:
        return f"{self.reference} · {self.description}"


register_chatter_model(
    OpayTransaction, app_name="fees", title_field="title", label="Online payment"
)
