"""Payments and receipts.

A payment is recorded against a student: a date (not in the future, in the
company's time zone), a journal from the ones the settings offer, an amount
and a reference. It goes to the bills chosen, or else to the student's open
bills, oldest due date first; each part is one accounting payment on that
bill's invoice, and all of them sit under one numbered receipt. More than
is owed is refused, with the amount owed.

Accounting's services commit as they go, so if a part fails half way the
parts already made are cancelled again and the receipt is voided, naming the
error; nothing is left half paid without a record.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.accounting import services as accounting
from api.v1.accounting.models import Journal, Payment, PaymentState
from api.v1.accounting.schemas import PaymentCreate, ResetOrCancelInput
from api.v1.school.models import SchStudent
from api.v1.sequences import services as sequences_services
from core.db import safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error

from ..models import (
    BillStatus,
    FeeBill,
    FeeReceipt,
    FeeReceiptAllocation,
    ReceiptStatus,
)
from ..schemas import (
    AllocationOut,
    PaymentIn,
    ReasonIn,
    ReceiptListItem,
    ReceiptOut,
    Ref,
)
from .bills import open_bills
from .common import (
    ZERO,
    bill_balance,
    bill_number,
    conflict,
    currency,
    f2,
    fmt_money,
    get_or_404,
    get_or_422,
    get_settings_row,
    post_note,
    q2,
    ref,
    student_balance,
    student_ref,
    today,
    user_name,
)

RECEIPT_SEQUENCE = "fee_receipt"

RECEIPT_SORT_COLUMNS = {
    "number": func.lower(FeeReceipt.number),
    "date": FeeReceipt.date,
    "student": func.lower(SchStudent.last_name),
    "journal": func.lower(Journal.name),
    "amount": FeeReceipt.amount,
    "status": FeeReceipt.status,
    "payer": func.lower(FeeReceipt.payer_name),
}


# ── Lists ─────────────────────────────────────────────────────────────────────


def receipts_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    student_id: UUID | None = None,
    journal_id: UUID | None = None,
    status: ReceiptStatus | None = None,
    date_from=None,
    date_to=None,
    sort: str | None = None,
):
    query = (
        db.query(FeeReceipt)
        .join(SchStudent, SchStudent.id == FeeReceipt.student_id)
        .join(Journal, Journal.id == FeeReceipt.journal_id)
        .filter(FeeReceipt.company_id == company_id)
    )
    if student_id:
        query = query.filter(FeeReceipt.student_id == student_id)
    if journal_id:
        query = query.filter(FeeReceipt.journal_id == journal_id)
    if status:
        query = query.filter(FeeReceipt.status == status)
    if date_from:
        query = query.filter(FeeReceipt.date >= date_from)
    if date_to:
        query = query.filter(FeeReceipt.date <= date_to)
    cond = ilike_any(
        q,
        FeeReceipt.number,
        FeeReceipt.reference,
        FeeReceipt.payer_name,
        SchStudent.student_number,
        SchStudent.first_name,
        SchStudent.last_name,
    )
    if cond is not None:
        query = query.filter(cond)
    return apply_sort(
        query,
        sort,
        RECEIPT_SORT_COLUMNS,
        default=[FeeReceipt.date.desc(), FeeReceipt.created_at.desc()],
        tiebreak=FeeReceipt.id,
    )


def receipt_item(row: FeeReceipt, cur: str) -> ReceiptListItem:
    return ReceiptListItem(
        id=row.id,
        number=row.number,
        date=row.date,
        student=student_ref(row.student),
        journal=Ref(id=row.journal.id, name=row.journal.name),
        amount=f2(row.amount),
        currency=cur,
        reference=row.reference,
        payer_name=row.payer_name,
        status=row.status,
        emailed_at=row.emailed_at,
        online_transaction_id=row.online_transaction_id,
    )


def decorate(
    db: Session, rows: list[FeeReceipt], *, company_id: UUID
) -> list[ReceiptListItem]:
    cur = currency(db, company_id)
    return [receipt_item(r, cur) for r in rows]


def receipt_out(db: Session, row: FeeReceipt, *, company_id: UUID) -> ReceiptOut:
    db.refresh(row)
    cur = currency(db, company_id)
    base = receipt_item(row, cur)
    allocations = []
    for a in sorted(row.allocations, key=lambda a: (a.created_at, a.id)):
        payment = a.payment
        allocations.append(
            AllocationOut(
                id=a.id,
                bill_id=a.bill_id,
                bill_number=bill_number(a.bill),
                term=ref(a.bill.term),
                amount=f2(a.amount),
                payment_id=a.payment_id,
                payment_number=payment.move_name if payment else None,
                payment_state=payment.state.value if payment else "cancelled",
            )
        )
    return ReceiptOut(
        **base.model_dump(),
        allocations=allocations,
        void_reason=row.void_reason,
        voided_at=row.voided_at,
        voided_by=user_name(row.voided_by),
        created_by=user_name(row.created_by),
        created_at=row.created_at,
        student_balance=f2(student_balance(db, row.student_id, company_id=company_id)),
    )


def get_receipt_row(db: Session, receipt_id: UUID, *, company_id: UUID) -> FeeReceipt:
    return get_or_404(
        db, FeeReceipt, receipt_id, company_id=company_id, label="Receipt"
    )


def get_receipt(db: Session, receipt_id: UUID, *, company_id: UUID) -> ReceiptOut:
    return receipt_out(
        db,
        get_receipt_row(db, receipt_id, company_id=company_id),
        company_id=company_id,
    )


# ── Recording a payment ───────────────────────────────────────────────────────


def payment_journal(db: Session, journal_id: UUID, *, company_id: UUID) -> Journal:
    settings = get_settings_row(db, company_id)
    offered = {j.id: j for j in settings.payment_journals}
    if not offered:
        raise field_error(
            "journal_id",
            "No journals are offered for payments yet. Choose them in Fees → "
            "Configuration → Settings.",
        )
    journal = offered.get(journal_id)
    if journal is None:
        raise field_error(
            "journal_id",
            "Pick one of the journals offered for fee payments.",
        )
    if journal.default_debit_account_id is None:
        raise field_error(
            "journal_id",
            f"{journal.name} has no cash or bank account. Set its default debit "
            "account in Accounting first.",
        )
    return journal


def plan_allocation(
    bills: list[tuple[UUID, Decimal]], amount: Decimal
) -> list[tuple[UUID, Decimal]]:
    """Spread ``amount`` over ``bills`` (id, owed) in their order: each bill
    paid off before the next. The caller has checked the amount is owed."""
    out = []
    remaining = q2(amount)
    for bill_id, owed in bills:
        if remaining <= ZERO:
            break
        take = min(remaining, q2(owed))
        if take > ZERO:
            out.append((bill_id, take))
            remaining -= take
    return out


def _chosen_bills(
    db: Session, student: SchStudent, bill_ids: list[UUID], *, company_id: UUID
) -> list[FeeBill]:
    if not bill_ids:
        return open_bills(db, student.id, company_id=company_id)
    chosen = []
    for i, bill_id in enumerate(dict.fromkeys(bill_ids)):
        bill = (
            db.query(FeeBill)
            .filter(FeeBill.id == bill_id, FeeBill.company_id == company_id)
            .first()
        )
        if bill is None or bill.student_id != student.id:
            raise field_error(
                "bill_ids", f"Bill {i + 1} is not one of {student.full_name}'s bills."
            )
        if bill.status != BillStatus.posted:
            raise field_error(
                "bill_ids",
                f"{bill_number(bill)} is {bill.status.value} and can't be paid.",
            )
        if bill_balance(bill) <= ZERO:
            raise field_error("bill_ids", f"{bill_number(bill)} is already paid.")
        chosen.append(bill)

    def order(b: FeeBill):
        inv = b.invoice
        return (inv.due_date is None, inv.due_date, inv.date, b.created_at)

    return sorted(chosen, key=order)


def _undo(db: Session, payment_ids: list[UUID], reason: str, company_id: UUID) -> None:
    for payment_id in payment_ids:
        try:
            accounting.cancel_payment(
                db, payment_id, ResetOrCancelInput(reason=reason), company_id=company_id
            )
        except HTTPException:
            db.rollback()


def record_payment(
    db: Session, data: PaymentIn, *, company_id: UUID, actor_id: UUID | None
) -> ReceiptOut:
    student = get_or_422(
        db,
        SchStudent,
        data.student_id,
        company_id=company_id,
        label="Student",
        field="student_id",
    )
    on = today(db, company_id)
    if data.date > on:
        raise field_error("date", "Date can't be in the future.")
    journal = payment_journal(db, data.journal_id, company_id=company_id)
    bills = _chosen_bills(db, student, data.bill_ids, company_id=company_id)
    owed = sum((bill_balance(b) for b in bills), ZERO)
    cur = currency(db, company_id)
    if owed <= ZERO:
        raise field_error("amount", f"{student.full_name} owes nothing.")
    if data.amount > owed:
        where = "on the chosen bills" if data.bill_ids else "in total"
        raise field_error(
            "amount",
            f"That is more than {student.full_name} owes {where}: "
            f"{fmt_money(owed, cur)}.",
        )
    return record_receipt(
        db,
        student=student,
        bills=bills,
        amount=data.amount,
        journal=journal,
        on_date=data.date,
        reference=data.reference,
        payer_name=data.payer_name,
        company_id=company_id,
        actor_id=actor_id,
    )


def record_receipt(
    db: Session,
    *,
    student: SchStudent,
    bills: list[FeeBill],
    amount: Decimal,
    journal: Journal,
    on_date,
    reference: str | None,
    payer_name: str | None,
    company_id: UUID,
    actor_id: UUID | None,
    online_transaction_id: UUID | None = None,
    how: str | None = None,
) -> ReceiptOut:
    """Make the receipt and one accounting payment per bill, in the bills'
    order, oldest due first. The caller has checked the journal, that
    ``amount`` is owed on ``bills`` and the date. ``how`` is added to the
    receipt's history ("Paid online, reference OP…")."""
    cur = currency(db, company_id)
    plan = plan_allocation([(b.id, bill_balance(b)) for b in bills], amount)
    by_id = {b.id: b for b in bills}

    draw = sequences_services.next_by_code(
        db, company_id, RECEIPT_SEQUENCE, draw_date=on_date
    )
    if draw is None:
        raise conflict(
            "No sequence is set up for fee receipts. Add one with the code "
            f"'{RECEIPT_SEQUENCE}' in Settings → Technical → Sequences."
        )
    receipt = FeeReceipt(
        company_id=company_id,
        number=draw.formatted,
        student_id=student.id,
        date=on_date,
        journal_id=journal.id,
        amount=amount,
        reference=reference,
        payer_name=payer_name,
        status=ReceiptStatus.posted,
        created_by_id=actor_id,
        online_transaction_id=online_transaction_id,
    )
    db.add(receipt)
    safe_commit(db)
    db.refresh(receipt)

    made: list[UUID] = []
    ref_text = " · ".join(p for p in (receipt.number, reference) if p)
    try:
        for bill_id, part in plan:
            bill = by_id[bill_id]
            payment = accounting.register_payment(
                db,
                PaymentCreate(
                    partner_id=bill.invoice.partner_id,
                    journal_id=journal.id,
                    invoice_id=bill.invoice_id,
                    date=on_date,
                    amount=part,
                    currency=bill.invoice.currency,
                    ref=ref_text[:255],
                ),
                company_id=company_id,
            )
            made.append(payment.id)
            db.add(
                FeeReceiptAllocation(
                    company_id=company_id,
                    receipt_id=receipt.id,
                    bill_id=bill.id,
                    payment_id=payment.id,
                    amount=part,
                )
            )
            safe_commit(db)
    except HTTPException as exc:
        db.rollback()
        reason = f"Recording failed: {exc.detail}"
        _undo(db, made, reason, company_id)
        receipt = get_receipt_row(db, receipt.id, company_id=company_id)
        receipt.status = ReceiptStatus.void
        receipt.void_reason = str(reason)[:500]
        receipt.voided_at = datetime.now(UTC)
        safe_commit(db)
        raise

    parts = "; ".join(
        f"{bill_number(by_id[bid])} {fmt_money(part, cur)}" for bid, part in plan
    )
    post_note(
        db,
        res_model=FeeReceipt.__chatter_model__,
        res_id=receipt.id,
        company_id=company_id,
        actor_id=actor_id,
        body=(
            f"Receipt {receipt.number}: {fmt_money(amount, cur)} received in "
            f"{journal.name}"
            + (f" from {payer_name}" if payer_name else "")
            + f". Paid on {parts}."
            + (f" {how}" if how else "")
        ),
    )
    for bill_id, part in plan:
        post_note(
            db,
            res_model=FeeBill.__chatter_model__,
            res_id=bill_id,
            company_id=company_id,
            actor_id=actor_id,
            body=f"{fmt_money(part, cur)} paid (receipt {receipt.number})"
            + (" online." if online_transaction_id else "."),
        )
    from .notices import queue_receipt_emails

    queue_receipt_emails(db, [receipt.id], company_id=company_id)
    return receipt_out(db, receipt, company_id=company_id)


# ── Voiding ───────────────────────────────────────────────────────────────────


def void_receipt(
    db: Session,
    receipt_id: UUID,
    data: ReasonIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> ReceiptOut:
    """Cancel the receipt's payments through accounting (each bill owes its
    part again) and mark the receipt void."""
    receipt = get_receipt_row(db, receipt_id, company_id=company_id)
    if receipt.status == ReceiptStatus.void:
        raise conflict("This receipt is already void.")
    for allocation in receipt.allocations:
        payment = db.get(Payment, allocation.payment_id)
        if payment is None or payment.state == PaymentState.cancelled:
            continue
        try:
            accounting.cancel_payment(
                db,
                payment.id,
                ResetOrCancelInput(
                    reason=f"Receipt {receipt.number} voided: {data.reason}"
                ),
                company_id=company_id,
            )
        except HTTPException:
            db.rollback()
            raise
    receipt = get_receipt_row(db, receipt_id, company_id=company_id)
    receipt.status = ReceiptStatus.void
    receipt.void_reason = data.reason
    receipt.voided_at = datetime.now(UTC)
    receipt.voided_by_id = actor_id
    safe_commit(db)
    if receipt.online_transaction_id is not None:
        # Paid online: the gateway still holds the money, so it becomes
        # credit on the payment it came from, to apply again or refund.
        from ..online import credit_from_void

        credit_from_void(db, receipt, actor_id=actor_id)
        receipt = get_receipt_row(db, receipt_id, company_id=company_id)
    cur = currency(db, company_id)
    post_note(
        db,
        res_model=FeeReceipt.__chatter_model__,
        res_id=receipt.id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Receipt voided. Reason: {data.reason}",
    )
    for allocation in receipt.allocations:
        post_note(
            db,
            res_model=FeeBill.__chatter_model__,
            res_id=allocation.bill_id,
            company_id=company_id,
            actor_id=actor_id,
            body=(
                f"Payment of {fmt_money(allocation.amount, cur)} on receipt "
                f"{receipt.number} voided: {data.reason}"
            ),
        )
    return receipt_out(db, receipt, company_id=company_id)
