"""Bills: the list, one bill with its lines and payments, extra bills,
editing and posting a draft, deleting a draft and cancelling a bill.

State → allowed actions (CB-27), enforced here:

- draft      edit lines (``update``), post (``update``), delete (``delete``),
             cancel (``void``)
- posted     cancel (``void``) while no payment is applied, email
- cancelled  nothing; read-only
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, func, literal
from sqlalchemy.orm import Session

from api.v1.accounting import services as accounting
from api.v1.accounting.models import (
    Account,
    Invoice,
    InvoiceLine,
    InvoiceStatus,
    Journal,
    Payment,
    PaymentState,
)
from api.v1.accounting.schemas import (
    InvoiceLineCreate,
    InvoiceUpdate,
    ResetOrCancelInput,
)
from api.v1.partners.models import Partner
from api.v1.school.models import (
    EnrollmentStatus,
    SchAcademicYear,
    SchClass,
    SchEnrollment,
    SchStudent,
    SchTerm,
)
from core.db import safe_commit, safe_flush
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error

from ..models import (
    BillKind,
    BillStatus,
    FeeBill,
    FeeBillLine,
    FeeItem,
    FeeReceipt,
    FeeReceiptAllocation,
)
from ..schemas import (
    BillLineOut,
    BillLinesIn,
    BillListItem,
    BillOut,
    BillPaymentOut,
    BulkDeleteFailure,
    BulkDeleteResult,
    ExtraBillIn,
    ReasonIn,
    Ref,
)
from . import accounting_hooks
from .billing import (
    bill_ref,
    capture_invoice_lines,
    link_lines,
    post_bill_invoice,
    raise_bill,
    sales_journal,
)
from .common import (
    HALF_CENT,
    bill_balance,
    bill_number,
    bill_state,
    bill_total,
    conflict,
    currency,
    f2,
    fmt_money,
    get_or_404,
    get_or_422,
    get_settings_row,
    is_overdue,
    post_note,
    primary_guardian,
    ref,
    student_ref,
    today,
    user_name,
)
from .config import account_option

BILL_SORT_COLUMNS = {
    "number": func.lower(Invoice.number),
    "date": Invoice.date,
    "due_date": Invoice.due_date,
    "student": func.lower(SchStudent.last_name),
    "class": func.lower(SchClass.name),
    "term": SchTerm.start_date,
    "guardian": func.lower(Partner.name),
    "total": Invoice.amount_total,
    "balance": Invoice.amount_residual,
    "state": FeeBill.status,
    "kind": FeeBill.kind,
}


# ── The list ──────────────────────────────────────────────────────────────────


def state_filter(state: str, on):
    """SQL for a bill state (``BILL_STATES``), plus ``open`` (unpaid or
    partly paid) and ``overdue`` (open and past its due date ``on``)."""
    posted = FeeBill.status == BillStatus.posted
    owing = Invoice.amount_residual >= HALF_CENT
    if state == "draft":
        return FeeBill.status == BillStatus.draft
    if state == "cancelled":
        return FeeBill.status == BillStatus.cancelled
    if state == "paid":
        return and_(posted, Invoice.amount_residual < HALF_CENT)
    if state == "partly_paid":
        return and_(
            posted, owing, Invoice.amount_residual < Invoice.amount_total - HALF_CENT
        )
    if state == "unpaid":
        return and_(
            posted, owing, Invoice.amount_residual >= Invoice.amount_total - HALF_CENT
        )
    if state == "open":
        return and_(posted, owing)
    if state == "overdue":
        return and_(posted, owing, Invoice.due_date < on)
    return literal(True)


def bills_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    state: str | None = None,
    kind: BillKind | None = None,
    term_id: UUID | None = None,
    class_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    student_id: UUID | None = None,
    guardian_id: UUID | None = None,
    overdue: bool = False,
    sort: str | None = None,
):
    on = today(db, company_id)
    query = (
        db.query(FeeBill)
        .join(Invoice, Invoice.id == FeeBill.invoice_id)
        .join(SchStudent, SchStudent.id == FeeBill.student_id)
        .join(Partner, Partner.id == Invoice.partner_id)
        .outerjoin(SchClass, SchClass.id == FeeBill.class_id)
        .outerjoin(SchTerm, SchTerm.id == FeeBill.term_id)
        .filter(FeeBill.company_id == company_id)
    )
    if state:
        query = query.filter(state_filter(state, on))
    if overdue:
        query = query.filter(state_filter("overdue", on))
    if kind:
        query = query.filter(FeeBill.kind == kind)
    if term_id:
        query = query.filter(FeeBill.term_id == term_id)
    if class_id:
        query = query.filter(FeeBill.class_id == class_id)
    if academic_year_id:
        query = query.filter(
            func.coalesce(SchTerm.academic_year_id, SchClass.academic_year_id)
            == academic_year_id
        )
    if student_id:
        query = query.filter(FeeBill.student_id == student_id)
    if guardian_id:
        query = query.filter(Invoice.partner_id == guardian_id)
    cond = ilike_any(
        q,
        Invoice.number,
        Invoice.ref,
        SchStudent.student_number,
        SchStudent.first_name,
        SchStudent.last_name,
        Partner.name,
    )
    if cond is not None:
        query = query.filter(cond)
    return apply_sort(
        query,
        sort,
        BILL_SORT_COLUMNS,
        default=[Invoice.date.desc(), FeeBill.created_at.desc()],
        tiebreak=FeeBill.id,
    )


def _partner_names(db: Session, bills: list[FeeBill]) -> dict[UUID, str]:
    ids = {b.invoice.partner_id for b in bills if b.invoice is not None}
    if not ids:
        return {}
    return dict(db.query(Partner.id, Partner.name).filter(Partner.id.in_(ids)).all())


def list_item(bill: FeeBill, guardian_name: str, on) -> BillListItem:
    inv = bill.invoice
    year = None
    if bill.term is not None:
        year = bill.term.academic_year
    elif bill.school_class is not None:
        year = bill.school_class.academic_year
    total = bill_total(bill)
    balance = bill_balance(bill)
    paid = total - balance if bill.status == BillStatus.posted else Decimal("0")
    return BillListItem(
        id=bill.id,
        number=bill_number(bill),
        kind=bill.kind,
        state=bill_state(bill),
        student=student_ref(bill.student),
        school_class=ref(bill.school_class),
        term=ref(bill.term),
        academic_year=ref(year),
        guardian=Ref(id=inv.partner_id, name=guardian_name),
        invoice_id=inv.id,
        date=inv.date,
        due_date=inv.due_date,
        currency=inv.currency,
        total=f2(total),
        paid=f2(paid),
        balance=f2(balance),
        overdue=is_overdue(bill, on),
        emailed_at=bill.emailed_at,
    )


def decorate(
    db: Session, bills: list[FeeBill], *, company_id: UUID
) -> list[BillListItem]:
    on = today(db, company_id)
    names = _partner_names(db, bills)
    return [list_item(b, names.get(b.invoice.partner_id, ""), on) for b in bills]


# ── One bill ──────────────────────────────────────────────────────────────────


def get_bill_row(db: Session, bill_id: UUID, *, company_id: UUID) -> FeeBill:
    return get_or_404(db, FeeBill, bill_id, company_id=company_id, label="Bill")


def bill_lines(db: Session, bill: FeeBill) -> list[tuple[InvoiceLine, UUID | None]]:
    """The bill's invoice lines in their order on the bill, each with its fee
    item (from ``fee_bill_lines``; None for a line Fees didn't write)."""
    links = {
        link.invoice_line_id: link
        for link in db.query(FeeBillLine).filter(FeeBillLine.bill_id == bill.id)
    }

    def _order(ln: InvoiceLine):
        link = links.get(ln.id)
        return (
            link is None,
            link.sequence if link is not None else 0,
            ln.created_at,
            str(ln.id),
        )

    return [
        (ln, links[ln.id].fee_item_id if ln.id in links else None)
        for ln in sorted(bill.invoice.lines, key=_order)
    ]


def bill_out(db: Session, bill: FeeBill, *, company_id: UUID) -> BillOut:
    db.refresh(bill)
    base = decorate(db, [bill], company_id=company_id)[0]
    accounts = {
        a.id: a
        for a in db.query(Account).filter(
            Account.id.in_([ln.account_id for ln in bill.invoice.lines] or [None])
        )
    }
    lines = [
        BillLineOut(
            id=ln.id,
            fee_item_id=item_id,
            description=ln.description,
            account=account_option(accounts[ln.account_id])
            if ln.account_id in accounts
            else None,
            price_unit=f2(ln.price_unit),
            discount=f2(ln.discount),
            subtotal=f2(ln.subtotal),
        )
        for ln, item_id in bill_lines(db, bill)
    ]
    payments = (
        db.query(Payment, Journal.name, FeeReceipt.id, FeeReceipt.number)
        .outerjoin(Journal, Journal.id == Payment.journal_id)
        .outerjoin(FeeReceiptAllocation, FeeReceiptAllocation.payment_id == Payment.id)
        .outerjoin(FeeReceipt, FeeReceipt.id == FeeReceiptAllocation.receipt_id)
        .filter(Payment.invoice_id == bill.invoice_id)
        .order_by(Payment.date, Payment.created_at)
        .all()
    )
    return BillOut(
        **base.model_dump(),
        lines=lines,
        payments=[
            BillPaymentOut(
                payment_id=p.id,
                number=p.move_name,
                receipt_id=receipt_id,
                receipt_number=receipt_number,
                date=p.date,
                amount=f2(p.amount),
                journal=journal_name,
                state=p.state.value,
            )
            for p, journal_name, receipt_id, receipt_number in payments
        ],
        cancel_reason=bill.cancel_reason,
        cancelled_at=bill.cancelled_at,
        created_by=user_name(bill.created_by),
        created_at=bill.created_at,
    )


def get_bill(db: Session, bill_id: UUID, *, company_id: UUID) -> BillOut:
    return bill_out(
        db, get_bill_row(db, bill_id, company_id=company_id), company_id=company_id
    )


# ── Extra bills ───────────────────────────────────────────────────────────────


def _current_class(db: Session, student_id: UUID, company_id: UUID) -> SchClass | None:
    row = (
        db.query(SchEnrollment)
        .join(SchAcademicYear, SchAcademicYear.id == SchEnrollment.academic_year_id)
        .filter(
            SchEnrollment.company_id == company_id,
            SchEnrollment.student_id == student_id,
            SchEnrollment.status == EnrollmentStatus.active,
        )
        .order_by(SchAcademicYear.start_date.desc())
        .first()
    )
    return row.school_class if row is not None else None


def _items(db: Session, ids: list[UUID], *, company_id: UUID) -> dict[UUID, FeeItem]:
    found = {
        i.id: i
        for i in db.query(FeeItem).filter(
            FeeItem.company_id == company_id, FeeItem.id.in_(ids or [None])
        )
    }
    for i, item_id in enumerate(ids):
        item = found.get(item_id)
        if item is None:
            raise field_error(f"lines.{i}.fee_item_id", "Fee item not found.")
        if not item.is_active:
            raise field_error(
                f"lines.{i}.fee_item_id",
                f"Line {i + 1}: {item.name} is inactive and can't be billed.",
            )
    return found


def create_extra_bill(
    db: Session, data: ExtraBillIn, *, company_id: UUID, actor_id: UUID | None
) -> BillOut:
    student = get_or_422(
        db,
        SchStudent,
        data.student_id,
        company_id=company_id,
        label="Student",
        field="student_id",
    )
    term = None
    if data.term_id is not None:
        term = get_or_422(
            db,
            SchTerm,
            data.term_id,
            company_id=company_id,
            label="Term",
            field="term_id",
        )
    link = primary_guardian(db, student.id)
    if link is None or link.partner is None:
        raise field_error(
            "student_id",
            f"{student.full_name} has no primary guardian to bill. Add one on the "
            "student's record in School first.",
        )
    if not link.partner.is_active:
        raise field_error(
            "student_id",
            f"{student.full_name}'s primary guardian, {link.partner.name}, is "
            "archived.",
        )
    journal = sales_journal(db, company_id=company_id)
    on = today(db, company_id)
    bill_date = data.date or on
    if bill_date > on:
        raise field_error("date", "Bill date can't be in the future.")
    settings = get_settings_row(db, company_id)
    due = data.due_date or bill_date + timedelta(days=settings.due_days)
    if due < bill_date:
        raise field_error("due_date", "Due date must be on or after Bill date.")
    items = _items(db, [ln.fee_item_id for ln in data.lines], company_id=company_id)
    lines = [
        InvoiceLineCreate(
            account_id=items[ln.fee_item_id].income_account_id,
            description=ln.description or items[ln.fee_item_id].name,
            quantity=Decimal("1"),
            price_unit=ln.amount,
            discount=Decimal("0"),
        )
        for ln in data.lines
    ]
    total = sum((ln.amount for ln in data.lines), Decimal("0"))
    cur = currency(db, company_id)
    bill = raise_bill(
        db,
        company_id=company_id,
        actor_id=actor_id,
        student=student,
        partner_id=link.partner.id,
        term=term,
        school_class=_current_class(db, student.id, company_id),
        kind=BillKind.extra,
        journal=journal,
        bill_date=bill_date,
        due_date=due,
        lines=lines,
        item_ids=[ln.fee_item_id for ln in data.lines],
        ref_text=bill_ref(student, term, " (extra)"),
        post=False,
        note=(
            "Extra bill: "
            + "; ".join(
                f"{ln.description or items[ln.fee_item_id].name} "
                f"{fmt_money(ln.amount, cur)}"
                for ln in data.lines
            )
            + f" (total {fmt_money(total, cur)})."
        ),
    )
    if not data.leave_as_draft:
        post_bill_invoice(db, bill, company_id=company_id, actor_id=actor_id)
        from .notices import queue_bill_emails

        queue_bill_emails(db, [bill.id], company_id=company_id)
    return bill_out(db, bill, company_id=company_id)


# ── Drafts ────────────────────────────────────────────────────────────────────


def _require_draft(bill: FeeBill, action: str) -> None:
    if bill.status != BillStatus.draft:
        raise conflict(
            f"Only a draft bill can be {action}. This one is "
            f"{'cancelled' if bill.status == BillStatus.cancelled else 'posted'}."
        )


def _lines_text(db: Session, bill: FeeBill) -> str:
    cur = bill.invoice.currency
    parts = []
    for ln, _item_id in bill_lines(db, bill):
        disc = f" less {f2(ln.discount):g}%" if ln.discount else ""
        parts.append(f"{ln.description} {fmt_money(ln.price_unit, cur)}{disc}")
    return "; ".join(parts) or "none"


def update_lines(
    db: Session,
    bill_id: UUID,
    data: BillLinesIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> BillOut:
    bill = get_bill_row(db, bill_id, company_id=company_id)
    _require_draft(bill, "edited")
    items = _items(db, [ln.fee_item_id for ln in data.lines], company_id=company_id)
    before = _lines_text(db, bill)
    payload = InvoiceUpdate(
        lines=[
            InvoiceLineCreate(
                account_id=items[ln.fee_item_id].income_account_id,
                description=ln.description or items[ln.fee_item_id].name,
                quantity=Decimal("1"),
                price_unit=ln.price_unit,
                discount=ln.discount,
            )
            for ln in data.lines
        ]
    )
    if data.due_date is not None:
        payload.due_date = data.due_date
    with capture_invoice_lines(db) as added:
        accounting.update_invoice(db, bill.invoice_id, payload, company_id=company_id)
    # The old lines went with their links (ON DELETE CASCADE); link the new.
    link_lines(
        db,
        company_id=company_id,
        bill_id=bill.id,
        added=added,
        item_ids=[ln.fee_item_id for ln in data.lines],
    )
    safe_commit(db)
    db.refresh(bill)
    db.expire(bill.invoice)
    after = _lines_text(db, bill)
    if after != before:
        post_note(
            db,
            res_model=FeeBill.__chatter_model__,
            res_id=bill.id,
            company_id=company_id,
            actor_id=actor_id,
            body=f"Lines changed: {before} → {after}.",
        )
    return bill_out(db, bill, company_id=company_id)


def post_bill(
    db: Session, bill_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> BillOut:
    bill = get_bill_row(db, bill_id, company_id=company_id)
    _require_draft(bill, "posted")
    if q_total(bill) <= 0:
        raise conflict("A bill of nothing can't be posted. Add a line with an amount.")
    post_bill_invoice(db, bill, company_id=company_id, actor_id=actor_id)
    from .notices import queue_bill_emails

    queue_bill_emails(db, [bill.id], company_id=company_id)
    return bill_out(db, bill, company_id=company_id)


def q_total(bill: FeeBill) -> Decimal:
    return bill_total(bill)


def _delete_draft(db: Session, bill: FeeBill, *, company_id: UUID) -> None:
    invoice_id = bill.invoice_id
    student_id = bill.student_id
    label = f"{bill_number(bill)} ({fmt_money(bill.invoice.amount_total, bill.invoice.currency)})"
    db.delete(bill)
    safe_flush(db)
    accounting.delete_invoice(db, invoice_id, company_id=company_id)
    post_note(
        db,
        res_model=SchStudent.__chatter_model__,
        res_id=student_id,
        company_id=company_id,
        actor_id=None,
        body=f"Draft fee bill {label} deleted.",
    )


def delete_bill(db: Session, bill_id: UUID, *, company_id: UUID) -> None:
    bill = get_bill_row(db, bill_id, company_id=company_id)
    _require_draft(bill, "deleted")
    _delete_draft(db, bill, company_id=company_id)


def bulk_delete(db: Session, ids: list[UUID], *, company_id: UUID) -> BulkDeleteResult:
    deleted = 0
    failed: list[BulkDeleteFailure] = []
    for bill_id in dict.fromkeys(ids):
        bill = (
            db.query(FeeBill)
            .filter(FeeBill.id == bill_id, FeeBill.company_id == company_id)
            .first()
        )
        if bill is None:
            failed.append(
                BulkDeleteFailure(id=bill_id, label="Bill", reason="Not found.")
            )
            continue
        label = f"{bill_number(bill)} · {bill.student.full_name}"
        if bill.status != BillStatus.draft:
            failed.append(
                BulkDeleteFailure(
                    id=bill.id,
                    label=label,
                    reason="Only draft bills can be deleted; cancel a posted bill instead.",
                )
            )
            continue
        try:
            _delete_draft(db, bill, company_id=company_id)
        except HTTPException as exc:
            db.rollback()
            failed.append(
                BulkDeleteFailure(id=bill_id, label=label, reason=str(exc.detail))
            )
            continue
        deleted += 1
    return BulkDeleteResult(deleted=deleted, failed=failed)


# ── Cancelling ────────────────────────────────────────────────────────────────


def cancel_bill(
    db: Session,
    bill_id: UUID,
    data: ReasonIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> BillOut:
    """Cancel through accounting's own cancel, which refuses while payments
    are applied (the guard in ``accounting_hooks``)."""
    bill = get_bill_row(db, bill_id, company_id=company_id)
    if bill.status == BillStatus.cancelled:
        raise conflict("This bill is already cancelled.")
    message = accounting_hooks.payments_message(db, bill.invoice, company_id)
    if message:
        raise conflict(message)
    bill.status = BillStatus.cancelled
    bill.cancel_reason = data.reason
    bill.cancelled_at = datetime.now(UTC)
    if bill.invoice.status == InvoiceStatus.cancelled:
        safe_commit(db)
    else:
        try:
            with accounting_hooks.cancelling():
                accounting.cancel_invoice(
                    db,
                    bill.invoice_id,
                    ResetOrCancelInput(reason=data.reason),
                    company_id=company_id,
                )
        except HTTPException:
            db.rollback()
            raise
    db.refresh(bill)
    post_note(
        db,
        res_model=FeeBill.__chatter_model__,
        res_id=bill.id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Bill cancelled. Reason: {data.reason}",
    )
    return bill_out(db, bill, company_id=company_id)


def open_bills(db: Session, student_id: UUID, *, company_id: UUID) -> list[FeeBill]:
    """A student's posted bills with something owed, oldest due first."""
    bills = (
        db.query(FeeBill)
        .join(Invoice, Invoice.id == FeeBill.invoice_id)
        .filter(
            FeeBill.company_id == company_id,
            FeeBill.student_id == student_id,
            FeeBill.status == BillStatus.posted,
            Invoice.amount_residual >= HALF_CENT,
        )
        .order_by(
            Invoice.due_date.asc().nulls_last(),
            Invoice.date.asc(),
            FeeBill.created_at.asc(),
            FeeBill.id,
        )
        .all()
    )
    return bills


def payments_on(db: Session, invoice_ids: list[UUID]) -> list[Payment]:
    if not invoice_ids:
        return []
    return (
        db.query(Payment)
        .filter(
            Payment.invoice_id.in_(invoice_ids), Payment.state == PaymentState.posted
        )
        .all()
    )
