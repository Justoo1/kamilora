"""A pretend gateway for development (``ONLINE_PAYMENTS_SANDBOX``).

Its "hosted page" is ``/pay/sandbox?reference=…`` in the app, with Pay and
Decline buttons (``controllers.py`` routes under ``/public/sandbox/``). The
button stamps the transaction's ``context["sandbox"]`` with what was clicked
and ``verify`` answers from that, so the whole flow (return page, webhook-less
confirming, receipts, credit, refunds, payouts) runs without real keys. Tests
use it too.

It keeps 1.95 % as its fee, and pays out each day's payments as one payout
the next day.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlencode
from uuid import UUID

from sqlalchemy.orm import Session

from core.config import config

from . import GatewayError, Payout, PayoutTxn, RefundResult, StartResult, VerifyResult

PAID = "sandbox_paid"
DECLINED = "sandbox_declined"
REFUNDED_PREFIX = "SBXR-"
FEE_RATE = Decimal("0.0195")


def sandbox_fee(total_minor: int) -> int:
    return int((Decimal(total_minor) * FEE_RATE).quantize(Decimal("1"), ROUND_HALF_UP))


class SandboxGateway:
    label = "Sandbox"
    currencies = frozenset({"GHS", "NGN", "KES", "ZAR", "USD", "EUR", "GBP"})
    test_mode = True

    def __init__(self, db: Session, company_id: UUID):
        self._db = db
        self._company_id = company_id

    def _row(self, reference: str):
        from ..models import OpayTransaction

        return (
            self._db.query(OpayTransaction)
            .filter(
                OpayTransaction.reference == reference,
                OpayTransaction.company_id == self._company_id,
            )
            .first()
        )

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
    ) -> StartResult:
        if not config.ONLINE_PAYMENTS_SANDBOX:
            raise GatewayError("The sandbox is only available in development.")
        query = urlencode({"reference": reference})
        return StartResult(
            redirect_url=f"{config.FRONTEND_URL.rstrip('/')}/pay/sandbox?{query}"
        )

    def verify(self, reference: str) -> VerifyResult:
        row = self._row(reference)
        if row is None:
            return VerifyResult(outcome="pending", raw_status="not_found")
        clicked = (row.context or {}).get("sandbox")
        if clicked == PAID:
            total = int(Decimal(row.total) * 100)
            return VerifyResult(
                outcome="success",
                raw_status="success",
                amount_minor=total,
                currency=row.currency,
                provider_txn_id=f"SBX-{row.reference[-8:]}",
                channel="mobile_money",
                fee_minor=sandbox_fee(total),
                paid_at=row.paid_at or datetime.now(UTC),
                payer_name="Sandbox Payer",
            )
        if clicked == DECLINED:
            return VerifyResult(outcome="failed", raw_status="failed")
        return VerifyResult(outcome="pending", raw_status="ongoing")

    def refund(self, reference: str, amount_minor: int, note: str) -> RefundResult:
        row = self._row(reference)
        if row is None:
            raise GatewayError("The sandbox doesn't know that payment.")
        return RefundResult(
            provider_refund_id=f"{REFUNDED_PREFIX}{reference[-8:]}", outcome="processed"
        )

    def refund_status(self, provider_refund_id: str) -> RefundResult:
        return RefundResult(provider_refund_id=provider_refund_id, outcome="processed")

    def payouts(self, date_from: date, date_to: date) -> list[Payout]:
        """One payout a day for the day before's sandbox payments."""
        from ..models import OpayTransaction, TxnStatus

        rows = (
            self._db.query(OpayTransaction)
            .filter(
                OpayTransaction.company_id == self._company_id,
                OpayTransaction.provider == "sandbox",
                OpayTransaction.paid_at.isnot(None),
                OpayTransaction.status.in_(
                    [TxnStatus.paid, TxnStatus.needs_attention, TxnStatus.processing]
                ),
            )
            .all()
        )
        by_day: dict[date, list] = defaultdict(list)
        today = datetime.now(UTC).date()
        for row in rows:
            payout_day = row.paid_at.astimezone(UTC).date() + timedelta(days=1)
            if date_from <= payout_day <= date_to and payout_day <= today:
                by_day[payout_day].append(row)
        out = []
        for day in sorted(by_day):
            txns = []
            for row in sorted(by_day[day], key=lambda r: r.reference):
                total = int(Decimal(row.total) * 100)
                txns.append(
                    PayoutTxn(
                        reference=row.reference,
                        amount_minor=total,
                        fee_minor=sandbox_fee(total),
                    )
                )
            refunded = sum(
                int(Decimal(r.refund_amount or 0) * 100)
                for r in by_day[day]
                if r.refund_done_at is not None
            )
            paid = sum(t.amount_minor - t.fee_minor for t in txns) - refunded
            out.append(
                Payout(
                    provider_id=f"SBX-{day.strftime('%Y%m%d')}",
                    settled_on=day,
                    status="success",
                    currency=by_day[day][0].currency,
                    paid_minor=max(paid, 0),
                    transactions=txns,
                )
            )
        return out

    def check_keys(self) -> None:
        if not config.ONLINE_PAYMENTS_SANDBOX:
            raise GatewayError("The sandbox is only available in development.")

    def signature_ok(self, body: bytes, signature: str | None) -> bool:
        return False
