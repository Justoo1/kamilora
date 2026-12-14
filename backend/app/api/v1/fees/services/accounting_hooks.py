"""The one hook Fees registers with accounting.

``accounting`` must never import ``fees`` (the one-way rule), so it offers
``register_predraft_guard`` (``accounting/services.py``): a callable run
before an invoice is reset to draft or cancelled. This module registers one
for fee invoices:

- From accounting itself, a fee invoice is never reset or cancelled: the
  fee bill would point at an invoice that no longer bills anything. The
  message sends the user to Fees.
- From Fees (``cancelling()`` marks the call), a bill with payments applied
  is refused with a plain message naming them: the receipts are voided
  first, so a guardian's money is never silently unmatched.

``register()`` runs once, from ``fees/__init__.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.accounting.models import Invoice, Payment, PaymentState
from api.v1.accounting.services import register_predraft_guard

_registered = False
_fees_cancelling: ContextVar[bool] = ContextVar("fees_cancelling", default=False)


@contextmanager
def cancelling() -> Iterator[None]:
    """Mark the accounting call inside as Fees cancelling its own bill."""
    token = _fees_cancelling.set(True)
    try:
        yield
    finally:
        _fees_cancelling.reset(token)


def payments_message(db: Session, invoice: Invoice, company_id: UUID) -> str | None:
    """The plain refusal when payments are applied to a fee invoice, naming
    the receipts (or payments) to void first; None when there are none."""
    from ..models import FeeReceipt, FeeReceiptAllocation

    payments = (
        db.query(Payment)
        .filter(
            Payment.company_id == company_id,
            Payment.invoice_id == invoice.id,
            Payment.state == PaymentState.posted,
        )
        .all()
    )
    if not payments:
        return None
    receipt_numbers = sorted(
        {
            number
            for (number,) in db.query(FeeReceipt.number)
            .join(
                FeeReceiptAllocation, FeeReceiptAllocation.receipt_id == FeeReceipt.id
            )
            .filter(FeeReceiptAllocation.payment_id.in_([p.id for p in payments]))
            .all()
        }
    )
    if receipt_numbers:
        names = ", ".join(receipt_numbers)
        plural = "s" if len(receipt_numbers) != 1 else ""
        return (
            f"Payments are applied to this bill (receipt{plural} {names}). "
            f"Void the receipt{plural} first, then cancel the bill."
        )
    return (
        "Payments are applied to this bill in Accounting. Cancel those payments "
        "first, then cancel the bill."
    )


def _fee_invoice_guard(db: Session, invoice: Invoice, company_id: UUID) -> None:
    from ..models import FeeBill

    is_fee_bill = (
        db.query(FeeBill.id)
        .filter(FeeBill.invoice_id == invoice.id, FeeBill.company_id == company_id)
        .first()
        is not None
    )
    if not is_fee_bill:
        return
    if not _fees_cancelling.get():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This invoice is a school fee bill. Cancel it in Fees (Bills → "
                "the bill → Cancel bill), so the student's fees stay right."
            ),
        )
    message = payments_message(db, invoice, company_id)
    if message:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def register() -> None:
    """Idempotent: safe to call more than once."""
    global _registered
    if _registered:
        return
    register_predraft_guard(_fee_invoice_guard)
    _registered = True
