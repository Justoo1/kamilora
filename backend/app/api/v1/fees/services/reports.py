"""Reports: the dashboard, the outstanding report (as of a date), the
collections report (receipts between two dates, by journal), and the
statements of a student and of a guardian.

Amounts "as of" a date come from accounting's own records: a bill counts
from its invoice date, a payment from its date, and only posted payments on
the bill's invoice count (a voided receipt's payments are cancelled, so they
drop out).
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.accounting.models import Invoice, Journal, Payment, PaymentState
from api.v1.partners.models import Partner
from api.v1.school.models import SchClass, SchStudent, SchTerm
from core.search import ilike_any

from ..models import (
    BillStatus,
    FeeBill,
    FeeReceipt,
    FeeReceiptAllocation,
    FeeReminder,
    ReceiptStatus,
    fee_reminder_bills,
)
from ..schemas import (
    CollectionJournal,
    CollectionRow,
    CollectionsReport,
    Dashboard,
    DashboardClassRow,
    OutstandingGroup,
    OutstandingReport,
    OutstandingRow,
    Ref,
)
from .common import (
    HALF_CENT,
    ZERO,
    bill_number,
    currency,
    f2,
    get_or_404,
    q2,
    ref,
    student_ref,
    today,
)
from .payments import decorate as decorate_receipts


def _rate(collected: Decimal, billed: Decimal) -> float | None:
    if billed <= ZERO:
        return None
    return float((collected / billed * 100).quantize(Decimal("0.1")))


# ── Dashboard ─────────────────────────────────────────────────────────────────


def _default_term(db: Session, company_id: UUID) -> SchTerm | None:
    term = (
        db.query(SchTerm)
        .filter(SchTerm.company_id == company_id, SchTerm.is_current.is_(True))
        .first()
    )
    if term is not None:
        return term
    on = today(db, company_id)
    return (
        db.query(SchTerm)
        .filter(
            SchTerm.company_id == company_id,
            SchTerm.start_date <= on,
            SchTerm.end_date >= on,
        )
        .first()
    )


def dashboard(db: Session, *, company_id: UUID, term_id: UUID | None) -> Dashboard:
    on = today(db, company_id)
    cur = currency(db, company_id)
    term = (
        get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
        if term_id
        else _default_term(db, company_id)
    )
    billed = collected = outstanding = ZERO
    bills = draft = 0
    by_class: list[DashboardClassRow] = []
    if term is not None:
        rows = (
            db.query(FeeBill, Invoice)
            .join(Invoice, Invoice.id == FeeBill.invoice_id)
            .filter(
                FeeBill.company_id == company_id,
                FeeBill.term_id == term.id,
                FeeBill.status.in_((BillStatus.posted, BillStatus.draft)),
            )
            .all()
        )
        groups: dict[UUID | None, dict] = {}
        for bill, inv in rows:
            if bill.status == BillStatus.draft:
                draft += 1
                continue
            bills += 1
            total = q2(inv.amount_total)
            owing = (
                q2(inv.amount_residual) if inv.amount_residual >= HALF_CENT else ZERO
            )
            billed += total
            outstanding += owing
            g = groups.setdefault(
                bill.class_id,
                {
                    "class": bill.school_class,
                    "students": set(),
                    "billed": ZERO,
                    "out": ZERO,
                },
            )
            g["students"].add(bill.student_id)
            g["billed"] += total
            g["out"] += owing
        collected = billed - outstanding
        for g in sorted(
            groups.values(),
            key=lambda g: (
                g["class"] is None,
                (g["class"].name.lower() if g["class"] else ""),
            ),
        ):
            got = g["billed"] - g["out"]
            by_class.append(
                DashboardClassRow(
                    school_class=ref(g["class"]),
                    students=len(g["students"]),
                    billed=f2(g["billed"]),
                    collected=f2(got),
                    outstanding=f2(g["out"]),
                    collection_rate=_rate(got, g["billed"]),
                )
            )
    recent = (
        db.query(FeeReceipt)
        .filter(
            FeeReceipt.company_id == company_id,
            FeeReceipt.status == ReceiptStatus.posted,
        )
        .order_by(FeeReceipt.date.desc(), FeeReceipt.created_at.desc())
        .limit(8)
        .all()
    )
    overdue_rows = (
        db.query(FeeBill.student_id, Invoice.amount_residual)
        .join(Invoice, Invoice.id == FeeBill.invoice_id)
        .filter(
            FeeBill.company_id == company_id,
            FeeBill.status == BillStatus.posted,
            Invoice.amount_residual >= HALF_CENT,
            Invoice.due_date < on,
        )
        .all()
    )
    return Dashboard(
        term=ref(term),
        academic_year=ref(term.academic_year) if term is not None else None,
        currency=cur,
        bills=bills,
        billed=f2(billed),
        collected=f2(collected),
        outstanding=f2(outstanding),
        collection_rate=_rate(collected, billed),
        draft_bills=draft,
        by_class=by_class,
        recent_receipts=decorate_receipts(db, recent, company_id=company_id),
        overdue_bills=len(overdue_rows),
        overdue_students=len({sid for sid, _ in overdue_rows}),
        overdue_amount=f2(sum((q2(r) for _, r in overdue_rows), ZERO)),
    )


# ── Outstanding ───────────────────────────────────────────────────────────────


def _paid_as_of(
    db: Session, invoice_ids: list[UUID], as_of: date
) -> dict[UUID, Decimal]:
    if not invoice_ids:
        return {}
    return {
        inv_id: Decimal(total)
        for inv_id, total in db.query(Payment.invoice_id, func.sum(Payment.amount))
        .filter(
            Payment.invoice_id.in_(invoice_ids),
            Payment.state == PaymentState.posted,
            Payment.date <= as_of,
        )
        .group_by(Payment.invoice_id)
        .all()
    }


def outstanding(
    db: Session,
    *,
    company_id: UUID,
    as_of: date | None = None,
    class_id: UUID | None = None,
    term_id: UUID | None = None,
    q: str | None = None,
) -> OutstandingReport:
    as_of = as_of or today(db, company_id)
    query = (
        db.query(FeeBill, Invoice)
        .join(Invoice, Invoice.id == FeeBill.invoice_id)
        .join(SchStudent, SchStudent.id == FeeBill.student_id)
        .filter(
            FeeBill.company_id == company_id,
            FeeBill.status == BillStatus.posted,
            Invoice.date <= as_of,
        )
    )
    if class_id:
        query = query.filter(FeeBill.class_id == class_id)
    if term_id:
        query = query.filter(FeeBill.term_id == term_id)
    cond = ilike_any(
        q, SchStudent.student_number, SchStudent.first_name, SchStudent.last_name
    )
    if cond is not None:
        query = query.filter(cond)
    rows = query.all()
    paid = _paid_as_of(db, [inv.id for _, inv in rows], as_of)

    @dataclass
    class Acc:
        student: SchStudent
        cls: SchClass | None = None
        cls_date: date | None = None
        partner_id: UUID | None = None
        bills: int = 0
        billed: Decimal = ZERO
        paid: Decimal = ZERO
        overdue: Decimal = ZERO
        oldest_due: date | None = None
        bill_ids: list[UUID] = field(default_factory=list)

    per_student: dict[UUID, Acc] = {}
    for bill, inv in rows:
        total = q2(inv.amount_total)
        got = min(q2(paid.get(inv.id, ZERO)), total)
        owed = total - got
        if owed <= ZERO:
            continue
        acc = per_student.setdefault(bill.student_id, Acc(student=bill.student))
        acc.bills += 1
        acc.billed += total
        acc.paid += got
        acc.bill_ids.append(bill.id)
        if acc.cls_date is None or inv.date >= acc.cls_date:
            acc.cls, acc.cls_date, acc.partner_id = (
                bill.school_class,
                inv.date,
                inv.partner_id,
            )
        if inv.due_date is not None and inv.due_date < as_of:
            acc.overdue += owed
            if acc.oldest_due is None or inv.due_date < acc.oldest_due:
                acc.oldest_due = inv.due_date

    partner_names = dict(
        db.query(Partner.id, Partner.name)
        .filter(Partner.id.in_([a.partner_id for a in per_student.values()] or [None]))
        .all()
    )
    reminders: dict[UUID, tuple[int, object]] = {}
    if per_student:
        for sid, n, last in (
            db.query(
                FeeReminder.student_id,
                func.count(FeeReminder.id),
                func.max(FeeReminder.sent_at),
            )
            .filter(
                FeeReminder.company_id == company_id,
                FeeReminder.student_id.in_(list(per_student)),
            )
            .group_by(FeeReminder.student_id)
            .all()
        ):
            reminders[sid] = (n, last)

    groups: dict[UUID | None, OutstandingGroup] = {}
    for acc in sorted(
        per_student.values(),
        key=lambda a: (a.student.last_name.lower(), a.student.first_name.lower()),
    ):
        owed = acc.billed - acc.paid
        n, last = reminders.get(acc.student.id, (0, None))
        key = acc.cls.id if acc.cls is not None else None
        group = groups.setdefault(
            key,
            OutstandingGroup(
                school_class=ref(acc.cls),
                rows=[],
                billed=0,
                paid=0,
                outstanding=0,
                overdue=0,
            ),
        )
        group.rows.append(
            OutstandingRow(
                student=student_ref(acc.student),
                guardian=Ref(
                    id=acc.partner_id, name=partner_names.get(acc.partner_id, "")
                )
                if acc.partner_id
                else None,
                bills=acc.bills,
                billed=f2(acc.billed),
                paid=f2(acc.paid),
                outstanding=f2(owed),
                overdue=f2(acc.overdue),
                oldest_due=acc.oldest_due,
                reminders=n,
                last_reminded_at=last,
            )
        )
    out_groups = sorted(
        groups.values(),
        key=lambda g: (
            g.school_class is None,
            g.school_class.name.lower() if g.school_class else "",
        ),
    )
    for g in out_groups:
        g.billed = f2(sum(Decimal(str(r.billed)) for r in g.rows))
        g.paid = f2(sum(Decimal(str(r.paid)) for r in g.rows))
        g.outstanding = f2(sum(Decimal(str(r.outstanding)) for r in g.rows))
        g.overdue = f2(sum(Decimal(str(r.overdue)) for r in g.rows))
    return OutstandingReport(
        as_of=as_of,
        currency=currency(db, company_id),
        groups=out_groups,
        students=len(per_student),
        billed=f2(sum(Decimal(str(g.billed)) for g in out_groups)),
        paid=f2(sum(Decimal(str(g.paid)) for g in out_groups)),
        outstanding=f2(sum(Decimal(str(g.outstanding)) for g in out_groups)),
        overdue=f2(sum(Decimal(str(g.overdue)) for g in out_groups)),
    )


# ── Collections ───────────────────────────────────────────────────────────────


def collections(
    db: Session,
    *,
    company_id: UUID,
    date_from: date,
    date_to: date,
    journal_id: UUID | None = None,
) -> CollectionsReport:
    query = (
        db.query(FeeReceipt)
        .join(Journal, Journal.id == FeeReceipt.journal_id)
        .filter(
            FeeReceipt.company_id == company_id,
            FeeReceipt.status == ReceiptStatus.posted,
            FeeReceipt.date >= date_from,
            FeeReceipt.date <= date_to,
        )
    )
    if journal_id:
        query = query.filter(FeeReceipt.journal_id == journal_id)
    rows = query.order_by(
        func.lower(Journal.name), FeeReceipt.date, FeeReceipt.number
    ).all()
    journals: dict[UUID, CollectionJournal] = {}
    for r in rows:
        j = journals.setdefault(
            r.journal_id,
            CollectionJournal(
                journal=Ref(id=r.journal.id, name=r.journal.name),
                count=0,
                total=0,
                rows=[],
            ),
        )
        j.rows.append(
            CollectionRow(
                id=r.id,
                number=r.number,
                date=r.date,
                student=student_ref(r.student),
                amount=f2(r.amount),
                reference=r.reference,
                payer_name=r.payer_name,
            )
        )
    for j in journals.values():
        j.count = len(j.rows)
        j.total = f2(sum(Decimal(str(r.amount)) for r in j.rows))
    out = list(journals.values())
    return CollectionsReport(
        date_from=date_from,
        date_to=date_to,
        currency=currency(db, company_id),
        journals=out,
        count=sum(j.count for j in out),
        total=f2(sum(Decimal(str(j.total)) for j in out)),
    )


# ── Statements ────────────────────────────────────────────────────────────────


@dataclass
class StatementLine:
    date: date
    reference: str
    description: str
    charge: Decimal = ZERO
    payment: Decimal = ZERO
    balance: Decimal = ZERO
    #: Bills before payments on the same day.
    order: int = 0


@dataclass
class Statement:
    student: SchStudent
    opening: Decimal
    lines: list[StatementLine]
    closing: Decimal
    charges: Decimal
    payments: Decimal


def statement(
    db: Session,
    student: SchStudent,
    *,
    company_id: UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    partner_id: UUID | None = None,
) -> Statement:
    """Bills (posted, at their invoice date) and payments (posted, at their
    date), with a running balance. With ``partner_id``: only the bills that
    guardian was billed for."""
    query = (
        db.query(FeeBill, Invoice)
        .join(Invoice, Invoice.id == FeeBill.invoice_id)
        .filter(
            FeeBill.company_id == company_id,
            FeeBill.student_id == student.id,
            FeeBill.status == BillStatus.posted,
        )
    )
    if partner_id is not None:
        query = query.filter(Invoice.partner_id == partner_id)
    bills = query.all()
    entries: list[StatementLine] = []
    for bill, inv in bills:
        term = bill.term
        when = f"{term.name} {term.academic_year.name}" if term is not None else ""
        if bill.kind.value == "extra":
            what = f"Extra bill — {when}" if when else "Extra bill"
        else:
            what = f"Fees, {when}" if when else "Fees"
        entries.append(
            StatementLine(
                date=inv.date,
                reference=bill_number(bill),
                description=what,
                charge=q2(inv.amount_total),
                order=0,
            )
        )
    invoice_ids = [inv.id for _, inv in bills]
    if invoice_ids:
        payments = (
            db.query(Payment, FeeReceipt.number)
            .outerjoin(
                FeeReceiptAllocation, FeeReceiptAllocation.payment_id == Payment.id
            )
            .outerjoin(FeeReceipt, FeeReceipt.id == FeeReceiptAllocation.receipt_id)
            .filter(
                Payment.invoice_id.in_(invoice_ids),
                Payment.state == PaymentState.posted,
            )
            .all()
        )
        numbers = {inv.id: bill_number(b) for b, inv in bills}
        for p, receipt_number in payments:
            entries.append(
                StatementLine(
                    date=p.date,
                    reference=receipt_number or p.move_name or "Payment",
                    description=f"Payment on {numbers.get(p.invoice_id, '')}".strip(),
                    payment=q2(p.amount),
                    order=1,
                )
            )
    entries.sort(key=lambda e: (e.date, e.order, e.reference))
    opening = ZERO
    lines: list[StatementLine] = []
    running = ZERO
    for e in entries:
        running += e.charge - e.payment
        if date_from is not None and e.date < date_from:
            opening = running
            continue
        if date_to is not None and e.date > date_to:
            continue
        e.balance = running
        lines.append(e)
    charges = sum((e.charge for e in lines), ZERO)
    paid = sum((e.payment for e in lines), ZERO)
    return Statement(
        student=student,
        opening=opening,
        lines=lines,
        closing=opening + charges - paid,
        charges=charges,
        payments=paid,
    )


# ── Spreadsheets ──────────────────────────────────────────────────────────────


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def outstanding_xlsx(report: OutstandingReport) -> tuple[bytes, str]:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    book = Workbook()
    ws = book.active
    ws.title = "Outstanding"
    ws.append(
        [f"Outstanding fees as of {report.as_of.isoformat()} ({report.currency})"]
    )
    ws["A1"].font = Font(bold=True, size=13)
    headers = [
        "Class",
        "Student number",
        "Student",
        "Guardian",
        "Bills",
        "Billed",
        "Paid",
        "Outstanding",
        "Overdue",
        "Oldest due date",
        "Reminders sent",
    ]
    ws.append(headers)
    for cell in ws[2]:
        cell.font = Font(bold=True)
    for g in report.groups:
        cls = g.school_class.name if g.school_class else "No class"
        for r in g.rows:
            ws.append(
                [
                    cls,
                    r.student.student_number,
                    r.student.full_name,
                    r.guardian.name if r.guardian else "",
                    r.bills,
                    r.billed,
                    r.paid,
                    r.outstanding,
                    r.overdue,
                    r.oldest_due,
                    r.reminders,
                ]
            )
        ws.append(
            [f"{cls} total", "", "", "", "", g.billed, g.paid, g.outstanding, g.overdue]
        )
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    ws.append(
        [
            "Total",
            "",
            "",
            "",
            "",
            report.billed,
            report.paid,
            report.outstanding,
            report.overdue,
        ]
    )
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    for col, width in zip(
        "ABCDEFGHIJK", (16, 16, 28, 24, 8, 14, 14, 14, 14, 16, 10), strict=True
    ):
        ws.column_dimensions[col].width = width
    for row in ws.iter_rows(min_row=3, min_col=6, max_col=9):
        for cell in row:
            cell.number_format = "#,##0.00"
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue(), f"outstanding-fees-{report.as_of.isoformat()}.xlsx"


def collections_xlsx(report: CollectionsReport) -> tuple[bytes, str]:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    book = Workbook()
    ws = book.active
    ws.title = "Collections"
    ws.append(
        [
            f"Fee collections {report.date_from.isoformat()} to "
            f"{report.date_to.isoformat()} ({report.currency})"
        ]
    )
    ws["A1"].font = Font(bold=True, size=13)
    ws.append(
        [
            "Journal",
            "Date",
            "Receipt",
            "Student number",
            "Student",
            "Reference",
            "Payer",
            "Amount",
        ]
    )
    for cell in ws[2]:
        cell.font = Font(bold=True)
    for j in report.journals:
        for r in j.rows:
            ws.append(
                [
                    j.journal.name,
                    r.date,
                    r.number,
                    r.student.student_number,
                    r.student.full_name,
                    r.reference or "",
                    r.payer_name or "",
                    r.amount,
                ]
            )
        ws.append(
            [
                f"{j.journal.name} total",
                "",
                f"{j.count} receipts",
                "",
                "",
                "",
                "",
                j.total,
            ]
        )
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    ws.append(["Total", "", f"{report.count} receipts", "", "", "", "", report.total])
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    for col, width in zip("ABCDEFGH", (20, 12, 18, 16, 28, 20, 20, 14), strict=True):
        ws.column_dimensions[col].width = width
    for row in ws.iter_rows(min_row=3, min_col=8, max_col=8):
        for cell in row:
            cell.number_format = "#,##0.00"
    buf = io.BytesIO()
    book.save(buf)
    name = (
        f"fee-collections-{report.date_from.isoformat()}-{report.date_to.isoformat()}"
    )
    return buf.getvalue(), f"{_slug(name)}.xlsx"


def reminder_counts(db: Session, bill_ids: list[UUID]) -> dict[UUID, int]:
    if not bill_ids:
        return {}
    return dict(
        db.query(
            fee_reminder_bills.c.bill_id, func.count(fee_reminder_bills.c.reminder_id)
        )
        .filter(fee_reminder_bills.c.bill_id.in_(bill_ids))
        .group_by(fee_reminder_bills.c.bill_id)
        .all()
    )
