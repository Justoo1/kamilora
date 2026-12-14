"""Billing a term: which structure a student's class falls under, which of
its lines the student pays, the discounts on them, and the run that turns
each student's lines into a bill (an accounting customer invoice to the
primary guardian).

The discount maths (``apply_discounts``) is a pure function, so it can be
tried on its own:

- Percents on a line add up (an item's own and the whole bill's), capped at
  100, and become the invoice line's ``discount``.
- A fixed amount on an item lowers that line's unit price and is named in
  its description ("Tuition — Staff child −200.00").
- A fixed amount on the whole bill is taken from the lines in order.
- Nothing goes below zero: a fixed amount larger than what is left takes
  only what is left.
- Accounting books a line at ``price × (1 − discount ÷ 100)`` without
  rounding to the cent. When a percent would leave a fraction of a cent, the
  line's price carries the discount instead (rounded half up to the cent)
  and the description names the percent, so every bill is whole cents and
  can be paid off exactly.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, event, func
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from api.v1.accounting import services as accounting
from api.v1.accounting.models import InvoiceLine, Journal
from api.v1.accounting.schemas import InvoiceCreate, InvoiceLineCreate
from api.v1.school.models import (
    EnrollmentStatus,
    SchClass,
    SchEnrollment,
    SchGuardianLink,
    SchStudent,
    SchTerm,
)
from core.db import safe_commit
from core.validators import field_error

from ..models import (
    BillKind,
    BillStatus,
    DiscountKind,
    FeeBill,
    FeeBillLine,
    FeeDiscount,
    FeeItem,
    FeeStructure,
    FeeStudentOption,
)
from ..schemas import (
    BillingFailure,
    BillingPreview,
    BillingResult,
    BillingRunIn,
    PreviewLine,
    PreviewSkipped,
    PreviewStudent,
    Ref,
)
from .common import (
    ZERO,
    currency,
    f2,
    fmt_money,
    get_or_422,
    get_settings_row,
    post_note,
    q2,
    ref,
    student_ref,
    today,
)

MINUS = "−"


# ── The discount maths ────────────────────────────────────────────────────────


@dataclass
class BaseLine:
    """A structure line a student pays: the item and its amount."""

    item_id: UUID
    item_name: str
    amount: Decimal


@dataclass
class DiscountRule:
    name: str
    kind: DiscountKind
    value: Decimal
    #: None: the whole bill.
    item_id: UUID | None = None


@dataclass
class PlannedLine:
    item_id: UUID
    item_name: str
    amount: Decimal
    price_unit: Decimal
    discount: Decimal
    fixed: Decimal
    net: Decimal
    description: str
    notes: list[str] = field(default_factory=list)


def _pct_text(value: Decimal) -> str:
    text = format(q2(value).normalize(), "f")
    return f"{text}%"


def apply_discounts(
    lines: list[BaseLine], discounts: list[DiscountRule]
) -> list[PlannedLine]:
    """Each line's unit price, percent discount and net after the student's
    discounts. See the module docstring for the rules."""
    planned = [
        PlannedLine(
            item_id=b.item_id,
            item_name=b.item_name,
            amount=q2(b.amount),
            price_unit=q2(b.amount),
            discount=ZERO,
            fixed=ZERO,
            net=q2(b.amount),
            description=b.item_name,
        )
        for b in lines
    ]
    percents: dict[int, list[DiscountRule]] = defaultdict(list)

    # Fixed amounts on one item, then percents (an item's own and the whole
    # bill's), then fixed amounts on the whole bill, taken in line order.
    for d in discounts:
        if d.kind == DiscountKind.fixed and d.item_id is not None:
            remaining = q2(d.value)
            for line in planned:
                if line.item_id != d.item_id or remaining <= ZERO:
                    continue
                take = min(remaining, line.price_unit)
                if take > ZERO:
                    line.price_unit -= take
                    line.fixed += take
                    line.notes.append(f"{d.name} {MINUS}{take:.2f}")
                    remaining -= take
        elif d.kind == DiscountKind.percent:
            for i, line in enumerate(planned):
                if d.item_id is None or line.item_id == d.item_id:
                    percents[i].append(d)
    for d in discounts:
        if d.kind == DiscountKind.fixed and d.item_id is None:
            remaining = q2(d.value)
            for line in planned:
                if remaining <= ZERO:
                    break
                take = min(remaining, line.price_unit)
                if take > ZERO:
                    line.price_unit -= take
                    line.fixed += take
                    line.notes.append(f"{d.name} {MINUS}{take:.2f}")
                    remaining -= take

    for i, line in enumerate(planned):
        rules = percents.get(i, [])
        pct = min(sum((q2(r.value) for r in rules), ZERO), Decimal("100"))
        exact = line.price_unit * (Decimal("100") - pct) / Decimal("100")
        if exact == q2(exact):
            line.discount = q2(pct)
            line.net = q2(exact)
        else:
            # A fraction of a cent: the price carries the discount instead.
            line.price_unit = q2(exact)
            line.discount = ZERO
            line.net = line.price_unit
            line.notes.append(
                ", ".join(f"{r.name} {_pct_text(r.value)}" for r in rules)
            )
        if line.notes:
            line.description = f"{line.item_name} — {'; '.join(line.notes)}"
    return planned


# ── Which structure, which lines ──────────────────────────────────────────────


def matching_structure(
    structures: list[FeeStructure], grade_level_id: UUID, programme_id: UUID | None
) -> FeeStructure | None:
    """The most specific structure for a class: its grade level and
    programme, else its grade level alone."""
    level_only = None
    for s in structures:
        if s.grade_level_id != grade_level_id:
            continue
        if programme_id is not None and s.programme_id == programme_id:
            return s
        if s.programme_id is None:
            level_only = s
    return level_only


def structure_for_class(
    db: Session, school_class: SchClass, *, company_id: UUID
) -> FeeStructure | None:
    structures = (
        db.query(FeeStructure)
        .filter(
            FeeStructure.company_id == company_id,
            FeeStructure.academic_year_id == school_class.academic_year_id,
            FeeStructure.grade_level_id == school_class.grade_level_id,
        )
        .all()
    )
    return matching_structure(
        structures, school_class.grade_level_id, school_class.programme_id
    )


def base_lines(
    structure: FeeStructure,
    term: SchTerm,
    *,
    new_student: bool,
    opted_items: set[UUID],
) -> list[BaseLine]:
    """The structure's lines this student pays this term."""
    out = []
    for line in structure.lines:
        if line.term_id is not None and line.term_id != term.id:
            continue
        if line.new_students_only and not new_student:
            continue
        if line.is_optional and line.fee_item_id not in opted_items:
            continue
        out.append(
            BaseLine(
                item_id=line.fee_item_id,
                item_name=line.fee_item.name,
                amount=Decimal(line.amount),
            )
        )
    return out


def discount_rules(discounts: list[FeeDiscount]) -> list[DiscountRule]:
    return [
        DiscountRule(
            name=d.name, kind=d.kind, value=Decimal(d.value), item_id=d.fee_item_id
        )
        for d in sorted(discounts, key=lambda d: (d.created_at is None, d.created_at))
    ]


def default_due_date(db: Session, term: SchTerm, *, company_id: UUID) -> date:
    settings = get_settings_row(db, company_id)
    due = term.start_date + timedelta(days=settings.due_days)
    return max(due, today(db, company_id))


# ── The run ───────────────────────────────────────────────────────────────────


@dataclass
class _Plan:
    student: SchStudent
    school_class: SchClass
    guardian: Ref
    partner_id: UUID
    new_student: bool
    lines: list[PlannedLine]

    @property
    def total(self) -> Decimal:
        return sum((ln.net for ln in self.lines), ZERO)


def _enrollments(
    db: Session, term: SchTerm, data: BillingRunIn, *, company_id: UUID
) -> list[SchEnrollment]:
    query = (
        db.query(SchEnrollment)
        .join(SchClass, SchClass.id == SchEnrollment.class_id)
        .join(SchStudent, SchStudent.id == SchEnrollment.student_id)
        .filter(
            SchEnrollment.company_id == company_id,
            SchEnrollment.status == EnrollmentStatus.active,
            SchClass.academic_year_id == term.academic_year_id,
        )
    )
    if data.grade_level_ids:
        query = query.filter(SchClass.grade_level_id.in_(data.grade_level_ids))
    if data.class_ids:
        query = query.filter(SchClass.id.in_(data.class_ids))
    return query.order_by(
        func.lower(SchClass.name),
        func.lower(SchStudent.last_name),
        func.lower(SchStudent.first_name),
        SchStudent.student_number,
    ).all()


def _skipped(
    student: SchStudent, cls: SchClass | None, reason: str, message: str
) -> PreviewSkipped:
    return PreviewSkipped(
        student=student_ref(student),
        school_class=ref(cls),
        reason=reason,
        message=message,
    )


def _plan_run(
    db: Session, term: SchTerm, data: BillingRunIn, *, company_id: UUID
) -> tuple[list[_Plan], list[PreviewSkipped]]:
    enrollments = _enrollments(db, term, data, company_id=company_id)
    student_ids = [e.student_id for e in enrollments]
    plans: list[_Plan] = []
    skipped: list[PreviewSkipped] = []
    if not student_ids:
        return plans, skipped

    guardians = {
        link.student_id: link
        for link in db.query(SchGuardianLink)
        .filter(
            SchGuardianLink.student_id.in_(student_ids),
            SchGuardianLink.is_primary.is_(True),
        )
        .all()
    }
    billed = {
        b.student_id: b
        for b in db.query(FeeBill)
        .filter(
            FeeBill.company_id == company_id,
            FeeBill.student_id.in_(student_ids),
            FeeBill.term_id == term.id,
            FeeBill.kind == BillKind.term,
            FeeBill.status != BillStatus.cancelled,
        )
        .all()
    }
    earlier = {
        sid
        for (sid,) in db.query(FeeBill.student_id)
        .join(SchTerm, SchTerm.id == FeeBill.term_id)
        .filter(
            FeeBill.company_id == company_id,
            FeeBill.student_id.in_(student_ids),
            FeeBill.kind == BillKind.term,
            FeeBill.status != BillStatus.cancelled,
            SchTerm.start_date < term.start_date,
        )
        .distinct()
        .all()
    }
    structures = (
        db.query(FeeStructure)
        .filter(
            FeeStructure.company_id == company_id,
            FeeStructure.academic_year_id == term.academic_year_id,
        )
        .all()
    )
    options: dict[UUID, set[UUID]] = defaultdict(set)
    for opt in db.query(FeeStudentOption).filter(
        FeeStudentOption.student_id.in_(student_ids),
        FeeStudentOption.academic_year_id == term.academic_year_id,
    ):
        options[opt.student_id].add(opt.fee_item_id)
    discounts: dict[UUID, list[FeeDiscount]] = defaultdict(list)
    for d in db.query(FeeDiscount).filter(
        FeeDiscount.student_id.in_(student_ids),
        FeeDiscount.is_active.is_(True),
        (FeeDiscount.academic_year_id.is_(None))
        | (FeeDiscount.academic_year_id == term.academic_year_id),
    ):
        discounts[d.student_id].append(d)

    year_name = term.academic_year.name
    for enrollment in enrollments:
        student = enrollment.student
        cls = enrollment.school_class

        existing = billed.get(student.id)
        if existing is not None:
            number = (
                existing.invoice.number
                if existing.invoice is not None and existing.invoice.number != "/"
                else "a draft bill"
            )
            skipped.append(
                _skipped(
                    student,
                    cls,
                    "already_billed",
                    f"Already billed for {term.name} ({number}).",
                )
            )
            continue
        link = guardians.get(student.id)
        if link is None or link.partner is None:
            skipped.append(
                _skipped(student, cls, "no_guardian", "No primary guardian to bill.")
            )
            continue
        if not link.partner.is_active:
            skipped.append(
                _skipped(
                    student,
                    cls,
                    "guardian_archived",
                    f"The primary guardian, {link.partner.name}, is archived.",
                )
            )
            continue
        structure = matching_structure(structures, cls.grade_level_id, cls.programme_id)
        if structure is None:
            level = cls.grade_level.name if cls.grade_level else "this grade level"
            skipped.append(
                _skipped(
                    student,
                    cls,
                    "no_structure",
                    f"No fee structure for {level} in {year_name}.",
                )
            )
            continue
        new_student = student.id not in earlier
        lines = apply_discounts(
            base_lines(
                structure,
                term,
                new_student=new_student,
                opted_items=options.get(student.id, set()),
            ),
            discount_rules(discounts.get(student.id, [])),
        )
        plan = _Plan(
            student=student,
            school_class=cls,
            guardian=Ref(id=link.partner.id, name=link.partner.name),
            partner_id=link.partner.id,
            new_student=new_student,
            lines=lines,
        )
        if not lines or plan.total <= ZERO:
            skipped.append(
                _skipped(
                    student,
                    cls,
                    "nothing_to_bill",
                    "Nothing to bill: "
                    + (
                        "every line is discounted to zero."
                        if lines
                        else f"the structure has no line for {term.name}."
                    ),
                )
            )
            continue
        plans.append(plan)
    return plans, skipped


def _preview_student(plan: _Plan) -> PreviewStudent:
    return PreviewStudent(
        student=student_ref(plan.student),
        school_class=ref(plan.school_class),
        guardian=plan.guardian,
        new_student=plan.new_student,
        lines=[
            PreviewLine(
                fee_item=Ref(id=ln.item_id, name=ln.item_name),
                description=ln.description,
                amount=f2(ln.amount),
                price_unit=f2(ln.price_unit),
                discount_percent=f2(ln.discount),
                fixed_discount=f2(ln.fixed),
                net=f2(ln.net),
            )
            for ln in plan.lines
        ],
        total=f2(plan.total),
    )


def _term(db: Session, term_id: UUID, company_id: UUID) -> SchTerm:
    return get_or_422(
        db, SchTerm, term_id, company_id=company_id, label="Term", field="term_id"
    )


def _dates(
    db: Session, term: SchTerm, data: BillingRunIn, *, company_id: UUID
) -> tuple[date, date]:
    bill_date = today(db, company_id)
    due = data.due_date or default_due_date(db, term, company_id=company_id)
    if due < bill_date:
        raise field_error("due_date", "Due date can't be before the bill date (today).")
    return bill_date, due


def preview(db: Session, data: BillingRunIn, *, company_id: UUID) -> BillingPreview:
    """Who would be billed what, and who is skipped and why. Writes nothing."""
    term = _term(db, data.term_id, company_id)
    bill_date, due = _dates(db, term, data, company_id=company_id)
    plans, skipped = _plan_run(db, term, data, company_id=company_id)
    students = [_preview_student(p) for p in plans]
    return BillingPreview(
        term=ref(term),
        academic_year=ref(term.academic_year),
        bill_date=bill_date,
        due_date=due,
        currency=currency(db, company_id),
        students=students,
        skipped=skipped,
        total=f2(sum((p.total for p in plans), ZERO)),
    )


def sales_journal(db: Session, *, company_id: UUID) -> Journal:
    """The journal bills are raised in, or a plain refusal saying where to
    set it."""
    settings = get_settings_row(db, company_id)
    journal = settings.sales_journal
    if journal is None:
        raise field_error(
            "sales_journal_id",
            "Choose the sales journal for bills in Fees → Configuration → "
            "Settings first.",
        )
    if journal.default_debit_account_id is None:
        raise field_error(
            "sales_journal_id",
            f"The sales journal {journal.name} has no receivable account. Set its "
            "default debit account in Accounting first.",
        )
    return journal


def invoice_lines(lines: list[PlannedLine], items: dict[UUID, FeeItem]):
    return [
        InvoiceLineCreate(
            account_id=items[ln.item_id].income_account_id,
            description=ln.description,
            quantity=Decimal("1"),
            price_unit=ln.price_unit,
            discount=ln.discount,
        )
        for ln in lines
    ]


@contextmanager
def capture_invoice_lines(db: Session) -> Iterator[list[InvoiceLine]]:
    """The invoice lines accounting adds while the block runs, in the order
    it adds them (the order of the lines it was given)."""
    added: list[InvoiceLine] = []

    def _on_attach(_session, instance) -> None:
        if isinstance(instance, InvoiceLine):
            added.append(instance)

    event.listen(db, "after_attach", _on_attach)
    try:
        yield added
    finally:
        event.remove(db, "after_attach", _on_attach)


def link_lines(
    db: Session,
    *,
    company_id: UUID,
    bill_id: UUID,
    added: list[InvoiceLine],
    item_ids: list[UUID],
) -> None:
    """Record which fee item each new invoice line is for, and its place on
    the bill. ``added`` is from ``capture_invoice_lines`` around the
    accounting call that wrote the lines; ``item_ids`` is in the same order
    as the lines given to it."""
    lines = [ln for ln in added if sa_inspect(ln).persistent]
    if len(lines) != len(item_ids):
        raise RuntimeError(
            f"Expected {len(item_ids)} invoice lines for the bill, found {len(lines)}."
        )
    for sequence, (line, item_id) in enumerate(zip(lines, item_ids, strict=True)):
        db.add(
            FeeBillLine(
                company_id=company_id,
                bill_id=bill_id,
                invoice_line_id=line.id,
                fee_item_id=item_id,
                sequence=sequence,
            )
        )


def bill_ref(student: SchStudent, term: SchTerm | None, extra: str = "") -> str:
    when = f" — {term.name} {term.academic_year.name}" if term is not None else ""
    return f"{student.student_number} {student.full_name}{when}{extra}"[:255]


def raise_bill(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    student: SchStudent,
    partner_id: UUID,
    term: SchTerm | None,
    school_class: SchClass | None,
    kind: BillKind,
    journal: Journal,
    bill_date: date,
    due_date: date,
    lines: list[InvoiceLineCreate],
    item_ids: list[UUID],
    ref_text: str,
    post: bool,
    note: str,
) -> FeeBill:
    """An accounting invoice and its fee bill; posted at once with ``post``.

    Accounting's services commit as they go, so the invoice is made first
    and the bill after it; when the bill can't be saved (another run billed
    the student a moment ago) the draft invoice is deleted again. The fee
    item of each line (``item_ids``, in the order of ``lines``) is saved with
    the bill. Raises the HTTPException that stopped it."""
    with capture_invoice_lines(db) as added:
        invoice = accounting.create_invoice(
            db,
            InvoiceCreate(
                partner_id=partner_id,
                journal_id=journal.id,
                date=bill_date,
                due_date=due_date,
                currency=currency(db, company_id),
                ref=ref_text,
                lines=lines,
            ),
            company_id=company_id,
        )
    bill = FeeBill(
        id=uuid.uuid4(),
        company_id=company_id,
        student_id=student.id,
        term_id=term.id if term is not None else None,
        class_id=school_class.id if school_class is not None else None,
        kind=kind,
        status=BillStatus.draft,
        invoice_id=invoice.id,
        created_by_id=actor_id,
    )
    db.add(bill)
    link_lines(
        db, company_id=company_id, bill_id=bill.id, added=added, item_ids=item_ids
    )
    try:
        safe_commit(db)
    except HTTPException:
        db.rollback()
        accounting.delete_invoice(db, invoice.id, company_id=company_id)
        raise
    db.refresh(bill)
    post_note(
        db,
        res_model=FeeBill.__chatter_model__,
        res_id=bill.id,
        company_id=company_id,
        actor_id=actor_id,
        body=note,
    )
    if post:
        post_bill_invoice(db, bill, company_id=company_id, actor_id=actor_id)
    return bill


def post_bill_invoice(
    db: Session, bill: FeeBill, *, company_id: UUID, actor_id: UUID | None
) -> None:
    """Post the bill's invoice; the bill's status changes in the same commit.
    Raises (with the bill left a draft) when accounting refuses."""
    bill.status = BillStatus.posted
    try:
        accounting.post_invoice(db, bill.invoice_id, company_id=company_id)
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
        body=(
            f"Bill posted as {bill.invoice.number}: "
            f"{fmt_money(bill.invoice.amount_total, bill.invoice.currency)}, due "
            f"{bill.invoice.due_date.isoformat() if bill.invoice.due_date else '—'}."
        ),
    )


def _error_text(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        return str(detail.get("message") or detail)
    return str(detail)


def confirm(
    db: Session, data: BillingRunIn, *, company_id: UUID, actor_id: UUID | None
) -> BillingResult:
    """Bill the students the preview lists. Students already billed for the
    term are skipped, so running a term again bills only new joiners."""
    term = _term(db, data.term_id, company_id)
    journal = sales_journal(db, company_id=company_id)
    bill_date, due = _dates(db, term, data, company_id=company_id)
    plans, skipped = _plan_run(db, term, data, company_id=company_id)
    if data.student_ids is not None:
        wanted = set(data.student_ids)
        plans = [p for p in plans if p.student.id in wanted]
    item_ids = {ln.item_id for p in plans for ln in p.lines}
    items = {
        i.id: i
        for i in db.query(FeeItem).filter(
            FeeItem.company_id == company_id, FeeItem.id.in_(item_ids or [None])
        )
    }
    created: list[FeeBill] = []
    posted = 0
    failed: list[BillingFailure] = []
    total = ZERO
    for plan in plans:
        student = plan.student
        sref = student_ref(student)
        cls = plan.school_class
        try:
            bill = raise_bill(
                db,
                company_id=company_id,
                actor_id=actor_id,
                student=student,
                partner_id=plan.partner_id,
                term=term,
                school_class=cls,
                kind=BillKind.term,
                journal=journal,
                bill_date=bill_date,
                due_date=due,
                lines=invoice_lines(plan.lines, items),
                item_ids=[ln.item_id for ln in plan.lines],
                ref_text=bill_ref(student, term),
                post=False,
                note=(
                    f"Billed for {term.name} {term.academic_year.name} "
                    f"({cls.name}): {fmt_money(plan.total, currency(db, company_id))}"
                    + (" as a new student" if plan.new_student else "")
                    + "."
                ),
            )
        except HTTPException as exc:
            db.rollback()
            if exc.status_code == 409 and "already" in _error_text(exc).lower():
                skipped.append(
                    PreviewSkipped(
                        student=sref,
                        school_class=ref(cls),
                        reason="already_billed",
                        message=f"Already billed for {term.name}.",
                    )
                )
            else:
                failed.append(BillingFailure(student=sref, message=_error_text(exc)))
            continue
        created.append(bill)
        total += plan.total
        if not data.leave_as_drafts:
            try:
                post_bill_invoice(db, bill, company_id=company_id, actor_id=actor_id)
                posted += 1
            except HTTPException as exc:
                failed.append(
                    BillingFailure(
                        student=sref,
                        message=f"Saved as a draft, not posted: {_error_text(exc)}",
                    )
                )
    if posted:
        from .notices import queue_bill_emails

        queue_bill_emails(
            db,
            [b.id for b in created if b.status == BillStatus.posted],
            company_id=company_id,
        )
    return BillingResult(
        created=len(created),
        posted=posted,
        total=f2(total),
        bill_ids=[b.id for b in created],
        skipped=skipped,
        failed=failed,
    )


def live_term_bill(
    db: Session, student_id: UUID, term_id: UUID, *, company_id: UUID
) -> FeeBill | None:
    return (
        db.query(FeeBill)
        .filter(
            and_(
                FeeBill.company_id == company_id,
                FeeBill.student_id == student_id,
                FeeBill.term_id == term_id,
                FeeBill.kind == BillKind.term,
                FeeBill.status != BillStatus.cancelled,
            )
        )
        .first()
    )
