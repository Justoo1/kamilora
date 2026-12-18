"""Online payments — request and response schemas. The staff routes that
use them are the Fees app's (``api/v1/fees/controllers.py``)."""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, validate_email

from core.validators import MAX_MONEY, clean_text

from .models import EMAIL_LEN, REASON_LEN, CreditState, Provider, StartedVia, TxnStatus

Money = Annotated[Decimal, Field(ge=0, le=MAX_MONEY, decimal_places=2)]
PositiveMoney = Annotated[Decimal, Field(gt=0, le=MAX_MONEY, decimal_places=2)]

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def clean_email(value: str | None) -> str | None:
    value = (value or "").strip().lower() or None
    if value is None:
        return None
    if len(value) > EMAIL_LEN or not _EMAIL.match(value):
        raise ValueError("Email is not an email address.")
    try:
        return validate_email(value)[1].lower()
    except ValueError as exc:
        raise ValueError("Email is not an email address.") from exc


class Ref(BaseModel):
    id: UUID
    name: str


class Option(BaseModel):
    value: str
    label: str


# ── Settings ──────────────────────────────────────────────────────────────────


class OnlineSettingsOut(BaseModel):
    id: UUID
    enabled: bool
    provider: Provider
    providers: list[Option]
    public_key: str | None
    secret_key_set: bool
    #: The secret key's last four characters.
    secret_key_hint: str | None
    test_mode: bool
    keys_checked_at: dt.datetime | None
    payer_bears_charge: bool
    charge_percent: float
    minimum_amount: float
    pay_links_in_emails: bool
    journal: Ref | None
    charges_account: Ref | None
    #: Clearing account behind the journal.
    clearing_account: Ref | None
    webhook_url: str
    currency: str
    #: What stops payments being taken; empty = ready.
    problems: list[str]
    ready: bool


class OnlineSettingsIn(BaseModel):
    enabled: bool = False
    provider: Provider = Provider.paystack
    public_key: str | None = Field(None, max_length=200)
    #: Omitted or null: keep the key that is set. A value: replace it.
    secret_key: str | None = Field(None, max_length=200)
    #: True: forget the secret key.
    clear_secret_key: bool = False
    payer_bears_charge: bool = False
    charge_percent: Decimal = Field(Decimal("1.95"), ge=0, lt=20, decimal_places=2)
    minimum_amount: PositiveMoney = Decimal("1.00")
    pay_links_in_emails: bool = True
    journal_id: UUID | None = None
    charges_account_id: UUID | None = None

    @field_validator("public_key", "secret_key", mode="before")
    @classmethod
    def _strip(cls, value):
        if isinstance(value, str):
            value = clean_text(value)
            if value and any(ch.isspace() for ch in value):
                raise ValueError("A key has no spaces in it.")
        return value


class CheckKeysOut(BaseModel):
    ok: bool
    message: str
    test_mode: bool


# ── Transactions ──────────────────────────────────────────────────────────────


class TxnListItem(BaseModel):
    id: UUID
    reference: str
    created_at: dt.datetime
    purpose: str
    purpose_label: str
    subject_id: UUID | None
    subject_label: str | None
    description: str
    payer_email: str
    payer_name: str | None
    amount: float
    charge: float
    total: float
    currency: str
    status: TxnStatus
    credit_amount: float
    credit_state: CreditState | None
    channel: str | None
    paid_at: dt.datetime | None
    started_via: StartedVia
    result_label: str | None


class TxnActions(BaseModel):
    check: bool
    retry: bool
    apply_credit: bool
    refund: bool
    delete: bool


class SettlementBrief(BaseModel):
    id: UUID
    provider_settlement_id: str
    date: dt.date


class TxnOut(TxnListItem):
    provider: Provider
    provider_txn_id: str | None
    gateway_status: str | None
    gateway_fee: float | None
    checked_at: dt.datetime | None
    booked_at: dt.datetime | None
    attention: str | None
    started_by: str | None
    result_model: str | None
    result_id: UUID | None
    result_path: str | None
    refund_amount: float | None
    refund_reason: str | None
    refund_requested_at: dt.datetime | None
    refund_requested_by: str | None
    refund_done_at: dt.datetime | None
    settlement: SettlementBrief | None
    test_mode: bool
    actions: TxnActions


class StartOut(BaseModel):
    reference: str
    redirect_url: str


class PaymentQuote(BaseModel):
    """What a payer will pay for ``amount``."""

    amount: float
    charge: float
    total: float
    currency: str


class PayerStatus(BaseModel):
    """One payment as its payer sees it (no internal notes)."""

    reference: str
    #: ``pending`` (still being paid or checked), ``paid``, ``failed``,
    #: ``abandoned``, or ``problem`` (paid, but the school must look at it).
    status: str
    description: str
    amount: float
    charge: float
    total: float
    currency: str
    paid_at: dt.datetime | None
    result_label: str | None
    credit_amount: float
    test_mode: bool


class ReasonIn(BaseModel):
    reason: str = Field(..., min_length=1, max_length=REASON_LEN)

    @field_validator("reason", mode="before")
    @classmethod
    def _clean(cls, value):
        value = clean_text(value) if isinstance(value, str) else value
        if not value:
            raise ValueError("Reason is required.")
        return value


class BulkDeleteIn(BaseModel):
    ids: list[UUID] = Field(..., min_length=1, max_length=500)


class BulkDeleteFailure(BaseModel):
    id: UUID
    label: str
    reason: str


class BulkDeleteResult(BaseModel):
    deleted: int
    failed: list[BulkDeleteFailure]


# ── Payouts ───────────────────────────────────────────────────────────────────


class PayoutTxnOut(BaseModel):
    reference: str
    amount: float
    fee: float
    txn_id: UUID | None
    description: str | None
    status: TxnStatus | None


class RecordedOut(BaseModel):
    id: UUID
    date: dt.date
    amount_received: float
    charges: float
    bank_journal: Ref
    move_id: UUID | None
    move_name: str | None
    recorded_by: str | None
    recorded_at: dt.datetime


class PayoutOut(BaseModel):
    provider_id: str
    settled_on: dt.date | None
    status: str
    currency: str | None
    #: What the gateway says it paid into the bank (None: it didn't say).
    paid: float | None
    gross: float
    charges: float
    #: gross − charges, from the transactions.
    net: float
    transactions: list[PayoutTxnOut]
    unknown_count: int
    recorded: RecordedOut | None


class PayoutReport(BaseModel):
    date_from: dt.date
    date_to: dt.date
    provider_label: str
    currency: str
    payouts: list[PayoutOut]
    #: Money booked to the clearing account and not yet paid out.
    clearing_balance: float
    clearing_account: Ref | None


class RecordSettlementIn(BaseModel):
    provider_settlement_id: str = Field(..., min_length=1, max_length=64)
    date: dt.date
    bank_journal_id: UUID
    amount_received: Money
    charges: Money = Decimal("0")
    #: The payout's payments, as the report listed them, to link to it.
    references: list[str] = Field(default_factory=list, max_length=5000)
    settled_on: dt.date | None = None


class SettlementListItem(BaseModel):
    id: UUID
    provider_settlement_id: str
    settled_on: dt.date | None
    date: dt.date
    bank_journal: Ref
    amount_received: float
    charges: float
    status: str
    move_name: str | None
    recorded_by: str | None
    created_at: dt.datetime
