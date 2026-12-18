"""Payment gateways behind one interface.

A gateway is built per company (``get_gateway``) from its settings. Every
amount crossing this boundary is in the currency's minor unit (pesewas,
cents) as an ``int``, the way gateways count; the services convert.

Adding a provider (Hubtel, say) means a module here implementing
``Gateway``, a value in ``models.Provider`` and a case in ``get_gateway``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Protocol


class GatewayError(Exception):
    """The gateway refused or did not answer; ``str(exc)`` is shown to staff
    or the payer, so it is written in plain words."""


@dataclass(frozen=True)
class StartResult:
    redirect_url: str


@dataclass(frozen=True)
class VerifyResult:
    #: ``success``, ``failed`` or ``pending`` (anything not final).
    outcome: str
    #: The gateway's own word for it ("abandoned", "ongoing", …).
    raw_status: str
    amount_minor: int | None = None
    currency: str | None = None
    provider_txn_id: str | None = None
    channel: str | None = None
    fee_minor: int | None = None
    paid_at: datetime | None = None
    payer_name: str | None = None


@dataclass(frozen=True)
class RefundResult:
    provider_refund_id: str | None
    #: ``pending``, ``processed`` or ``failed``.
    outcome: str


@dataclass(frozen=True)
class PayoutTxn:
    reference: str
    amount_minor: int
    fee_minor: int


@dataclass(frozen=True)
class Payout:
    provider_id: str
    settled_on: date | None
    status: str
    currency: str | None
    #: What the gateway says it paid into the bank, when it says.
    paid_minor: int | None
    transactions: list[PayoutTxn] = field(default_factory=list)


class Gateway(Protocol):
    #: Shown in messages: "Paystack did not answer".
    label: str
    #: Currencies it takes.
    currencies: frozenset[str]
    #: True when the keys are test keys (or the sandbox): no real money.
    test_mode: bool

    def start(
        self,
        *,
        reference: str,
        amount_minor: int,
        currency: str,
        email: str,
        return_url: str,
        cancel_url: str,
        description: str,
    ) -> StartResult: ...

    def verify(self, reference: str) -> VerifyResult: ...

    def refund(self, reference: str, amount_minor: int, note: str) -> RefundResult: ...

    def refund_status(self, provider_refund_id: str) -> RefundResult: ...

    def payouts(self, date_from: date, date_to: date) -> list[Payout]: ...

    def check_keys(self) -> None:
        """Raise ``GatewayError`` unless the keys work."""
        ...

    def signature_ok(self, body: bytes, signature: str | None) -> bool: ...


def to_minor(amount: Decimal) -> int:
    return int((Decimal(amount) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def from_minor(value: int | None) -> Decimal:
    return (Decimal(value or 0) / 100).quantize(Decimal("0.01"))
