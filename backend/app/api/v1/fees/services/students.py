"""A student's fees: the list of students with their balances, one
student's bills, receipts and discounts, their optional items for a year,
and their discounts. Changes to options and discounts are noted on the
student's own thread (School's ``sch_students``), so the student's record
carries one history."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, case, func
from sqlalchemy.orm import Session

from api.v1.accounting.models import Invoice
from api.v1.partners.models import Partner
from api.v1.school.models import (
    EnrollmentStatus,
    SchAcademicYear,
    SchClass,
    SchEnrollment,
    SchGuardianLink,
    SchStudent,
    StudentStatus,
)
from api.v1.school.services.common import current_year
from core.db import safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error

from ..models import (
    BillStatus,
    DiscountKind,
    FeeBill,
    FeeDiscount,
    FeeItem,
    FeeStructure,
    FeeStructureLine,
    FeeStudentOption,
)
from ..schemas import (
    DiscountIn,
    DiscountOut,
    DiscountPatch,
    GuardianRef,
    Ref,
    StudentFeesListItem,
    StudentFeesOut,
    StudentOptionsIn,
    StudentOptionsOut,
)
from . import bills as bill_services
from . import payments as payment_services
from .common import (
    HALF_CENT,
    STUDENT_RES_MODEL,
    ZERO,
    currency,
    f2,
    fmt_money,
    get_or_404,
    get_or_422,
    post_note,
    q2,
    ref,
    student_ref,
    today,
)

STUDENT_STATUS_LABELS = {
    StudentStatus.active: "Active",
    StudentStatus.graduated: "Graduated",
    StudentStatus.transferred: "Transferred",
    StudentStatus.withdrawn: "Withdrawn",
}


# ── Balances ──────────────────────────────────────────────────────────────────


def _money_columns(on):
    """billed, balance and overdue sums over a student's posted bills."""
    posted = FeeBill.status == BillStatus.posted
    owing = Invoice.amount_residual >= HALF_CENT
    billed = func.coalesce(
        func.sum(case((posted, Invoice.amount_total), else_=0)), 0
    ).label("billed")
    balance = func.coalesce(
        func.sum(case((and_(posted, owing), Invoice.amount_residual), else_=0)), 0
    ).label("balance")
    overdue = func.coalesce(
        func.sum(
            case(
                (and_(posted, owing, Invoice.due_date < on), Invoice.amount_residual),
                else_=0,
            )
        ),
        0,
    ).label("overdue")
    return billed, balance, overdue


def balances_subquery(db: Session, *, company_id: UUID, on):
    billed, balance, overdue = _money_columns(on)
    return (
        db.query(FeeBill.student_id.label("student_id"), billed, balance, overdue)
        .join(Invoice, Invoice.id == FeeBill.invoice_id)
        .filter(FeeBill.company_id == company_id)
        .group_by(FeeBill.student_id)
        .subquery()
    )


STUDENT_SORT = {
    "number": func.lower(SchStudent.student_number),
    "name": func.lower(SchStudent.last_name),
}


def students_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    class_id: UUID | None = None,
    owing: bool = False,
    overdue: bool = False,
    include_left: bool = False,
    sort: str | None = None,
):
    """Students with their billed, paid, balance and overdue totals. The
    class is the one they are in this academic year."""
    on = today(db, company_id)
    sub = balances_subquery(db, company_id=company_id, on=on)
    year = current_year(db, company_id)
    enrol = (
        db.query(
            SchEnrollment.student_id.label("student_id"),
            SchEnrollment.class_id.label("class_id"),
        )
        .filter(
            SchEnrollment.company_id == company_id,
            SchEnrollment.status == EnrollmentStatus.active,
            SchEnrollment.academic_year_id == (year.id if year else None),
        )
        .subquery()
    )
    query = (
        db.query(
            SchStudent,
            func.coalesce(sub.c.billed, 0),
            func.coalesce(sub.c.balance, 0),
            func.coalesce(sub.c.overdue, 0),
            SchClass,
        )
        .outerjoin(sub, sub.c.student_id == SchStudent.id)
        .outerjoin(enrol, enrol.c.student_id == SchStudent.id)
        .outerjoin(SchClass, SchClass.id == enrol.c.class_id)
        .filter(SchStudent.company_id == company_id)
    )
    if not include_left:
        query = query.filter(
            (SchStudent.status == StudentStatus.active)
            | (func.coalesce(sub.c.balance, 0) >= HALF_CENT)
        )
    if class_id:
        query = query.filter(enrol.c.class_id == class_id)
    if owing:
        query = query.filter(func.coalesce(sub.c.balance, 0) >= HALF_CENT)
    if overdue:
        query = query.filter(func.coalesce(sub.c.overdue, 0) >= HALF_CENT)
    cond = ilike_any(
        q,
        SchStudent.student_number,
        SchStudent.first_name,
        SchStudent.middle_name,
        SchStudent.last_name,
    )
    if cond is not None:
        query = query.filter(cond)
    columns = {
        **STUDENT_SORT,
        "class": func.lower(SchClass.name),
        "billed": func.coalesce(sub.c.billed, 0),
        "balance": func.coalesce(sub.c.balance, 0),
        "overdue": func.coalesce(sub.c.overdue, 0),
        "paid": func.coalesce(sub.c.billed, 0) - func.coalesce(sub.c.balance, 0),
    }
    return apply_sort(
        query,
        sort,
        columns,
        default=[func.lower(SchStudent.last_name), func.lower(SchStudent.first_name)],
        tiebreak=SchStudent.id,
    )


def _primary_names(db: Session, student_ids: list[UUID]) -> dict[UUID, Ref]:
    if not student_ids:
        return {}
    rows = (
        db.query(SchGuardianLink.student_id, Partner.id, Partner.name)
        .join(Partner, Partner.id == SchGuardianLink.partner_id)
        .filter(
            SchGuardianLink.student_id.in_(student_ids),
            SchGuardianLink.is_primary.is_(True),
        )
        .all()
    )
    return {sid: Ref(id=pid, name=name) for sid, pid, name in rows}


def decorate_students(db: Session, rows) -> list[StudentFeesListItem]:
    guardians = _primary_names(db, [r[0].id for r in rows])
    out = []
    for student, billed, balance, overdue, cls in rows:
        billed, balance = q2(billed), q2(balance)
        out.append(
            StudentFeesListItem(
                id=student.id,
                student_number=student.student_number,
                full_name=student.full_name,
                status=STUDENT_STATUS_LABELS.get(student.status, student.status.value),
                school_class=ref(cls),
                guardian=guardians.get(student.id),
                billed=f2(billed),
                paid=f2(billed - balance),
                balance=f2(balance),
                overdue=f2(overdue),
            )
        )
    return out


def _current_class(db: Session, student_id: UUID, company_id: UUID):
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


def student_fees(db: Session, student_id: UUID, *, company_id: UUID) -> StudentFeesOut:
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    cls = _current_class(db, student.id, company_id)
    bills = bill_services.bills_query(
        db, company_id=company_id, student_id=student.id
    ).all()
    bill_items = bill_services.decorate(db, bills, company_id=company_id)
    receipts = payment_services.receipts_query(
        db, company_id=company_id, student_id=student.id
    ).all()
    posted = [b for b in bill_items if b.state not in ("draft", "cancelled")]
    billed = sum((Decimal(str(b.total)) for b in posted), ZERO)
    balance = sum((Decimal(str(b.balance)) for b in posted), ZERO)
    overdue = sum((Decimal(str(b.balance)) for b in posted if b.overdue), ZERO)
    links = (
        db.query(SchGuardianLink)
        .filter(SchGuardianLink.student_id == student.id)
        .order_by(SchGuardianLink.is_primary.desc())
        .all()
    )
    return StudentFeesOut(
        student=student_ref(student),
        status=STUDENT_STATUS_LABELS.get(student.status, student.status.value),
        school_class=ref(cls),
        academic_year=ref(cls.academic_year) if cls is not None else None,
        guardians=[
            GuardianRef(
                id=link.partner.id,
                name=link.partner.name,
                email=link.partner.email,
                is_primary=link.is_primary,
            )
            for link in links
            if link.partner is not None
        ],
        currency=currency(db, company_id),
        billed=f2(billed),
        paid=f2(billed - balance),
        balance=f2(balance),
        overdue=f2(overdue),
        bills=bill_items,
        receipts=payment_services.decorate(db, receipts, company_id=company_id),
        discounts=list_discounts(db, student.id, company_id=company_id),
        credit_held=f2(_credit_held(db, student.id, company_id)),
    )


def _credit_held(db: Session, student_id: UUID, company_id: UUID):
    from ..online import credit_held

    return credit_held(db, student_id, company_id=company_id)


# ── Optional items ────────────────────────────────────────────────────────────


def _available_items(db: Session, year_id: UUID, company_id: UUID) -> list[FeeItem]:
    """Active items that are optional on a structure line of the year."""
    return (
        db.query(FeeItem)
        .join(FeeStructureLine, FeeStructureLine.fee_item_id == FeeItem.id)
        .join(FeeStructure, FeeStructure.id == FeeStructureLine.structure_id)
        .filter(
            FeeItem.company_id == company_id,
            FeeItem.is_active.is_(True),
            FeeStructureLine.is_optional.is_(True),
            FeeStructure.academic_year_id == year_id,
        )
        .distinct()
        .order_by(FeeItem.name)
        .all()
    )


def _year(db: Session, year_id: UUID | None, company_id: UUID) -> SchAcademicYear:
    if year_id is not None:
        return get_or_422(
            db,
            SchAcademicYear,
            year_id,
            company_id=company_id,
            label="Academic year",
            field="academic_year_id",
        )
    year = current_year(db, company_id)
    if year is None:
        raise field_error(
            "academic_year_id",
            "There is no current academic year. Pick a year.",
        )
    return year


def get_options(
    db: Session, student_id: UUID, *, company_id: UUID, academic_year_id: UUID | None
) -> StudentOptionsOut:
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    year = _year(db, academic_year_id, company_id)
    opts = (
        db.query(FeeStudentOption)
        .filter(
            FeeStudentOption.student_id == student.id,
            FeeStudentOption.academic_year_id == year.id,
        )
        .all()
    )
    items = sorted((o.fee_item for o in opts), key=lambda i: i.name.lower())
    return StudentOptionsOut(
        academic_year=ref(year),
        items=[ref(i) for i in items],
        available=[ref(i) for i in _available_items(db, year.id, company_id)],
    )


def set_options(
    db: Session,
    student_id: UUID,
    data: StudentOptionsIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> StudentOptionsOut:
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    year = _year(db, data.academic_year_id, company_id)
    wanted = list(dict.fromkeys(data.fee_item_ids))
    items = {
        i.id: i
        for i in db.query(FeeItem).filter(
            FeeItem.company_id == company_id, FeeItem.id.in_(wanted or [None])
        )
    }
    for item_id in wanted:
        if item_id not in items:
            raise field_error("fee_item_ids", "Fee item not found.")
    current = {
        o.fee_item_id: o
        for o in db.query(FeeStudentOption).filter(
            FeeStudentOption.student_id == student.id,
            FeeStudentOption.academic_year_id == year.id,
        )
    }
    added = [items[i] for i in wanted if i not in current]
    for item in added:
        if not item.is_active:
            raise field_error(
                "fee_item_ids", f"{item.name} is inactive and can't be opted into."
            )
    removed = [o for item_id, o in current.items() if item_id not in set(wanted)]
    for item in added:
        db.add(
            FeeStudentOption(
                company_id=company_id,
                student_id=student.id,
                fee_item_id=item.id,
                academic_year_id=year.id,
            )
        )
    removed_names = [o.fee_item.name for o in removed]
    for o in removed:
        db.delete(o)
    safe_commit(db)
    if added or removed:
        parts = []
        if added:
            parts.append("opted into " + ", ".join(i.name for i in added))
        if removed_names:
            parts.append("opted out of " + ", ".join(removed_names))
        post_note(
            db,
            res_model=STUDENT_RES_MODEL,
            res_id=student.id,
            company_id=company_id,
            actor_id=actor_id,
            body=f"Fees, {year.name}: " + "; ".join(parts) + ".",
        )
    return get_options(db, student.id, company_id=company_id, academic_year_id=year.id)


# ── Discounts ─────────────────────────────────────────────────────────────────


def discount_out(row: FeeDiscount) -> DiscountOut:
    return DiscountOut(
        id=row.id,
        student_id=row.student_id,
        name=row.name,
        kind=row.kind,
        value=f2(row.value),
        fee_item=ref(row.fee_item),
        academic_year=ref(row.academic_year),
        is_active=row.is_active,
    )


def list_discounts(
    db: Session, student_id: UUID, *, company_id: UUID
) -> list[DiscountOut]:
    rows = (
        db.query(FeeDiscount)
        .filter(
            FeeDiscount.company_id == company_id, FeeDiscount.student_id == student_id
        )
        .order_by(FeeDiscount.is_active.desc(), FeeDiscount.created_at)
        .all()
    )
    return [discount_out(r) for r in rows]


def _describe(row: FeeDiscount, cur: str) -> str:
    amount = (
        f"{f2(row.value):g}%"
        if row.kind == DiscountKind.percent
        else fmt_money(row.value, cur)
    )
    on = row.fee_item.name if row.fee_item else "the whole bill"
    when = row.academic_year.name if row.academic_year else "every year"
    state = "" if row.is_active else ", inactive"
    return f"{row.name}: {amount} off {on}, {when}{state}"


def _check_refs(
    db: Session, fee_item_id: UUID | None, year_id: UUID | None, company_id: UUID
) -> None:
    if fee_item_id is not None:
        get_or_422(
            db,
            FeeItem,
            fee_item_id,
            company_id=company_id,
            label="Fee item",
            field="fee_item_id",
        )
    if year_id is not None:
        get_or_422(
            db,
            SchAcademicYear,
            year_id,
            company_id=company_id,
            label="Academic year",
            field="academic_year_id",
        )


def create_discount(
    db: Session, data: DiscountIn, *, company_id: UUID, actor_id: UUID | None
) -> DiscountOut:
    student = get_or_422(
        db,
        SchStudent,
        data.student_id,
        company_id=company_id,
        label="Student",
        field="student_id",
    )
    _check_refs(db, data.fee_item_id, data.academic_year_id, company_id)
    row = FeeDiscount(
        company_id=company_id,
        student_id=student.id,
        name=data.name,
        kind=data.kind,
        value=data.value,
        fee_item_id=data.fee_item_id,
        academic_year_id=data.academic_year_id,
        is_active=data.is_active,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    post_note(
        db,
        res_model=STUDENT_RES_MODEL,
        res_id=student.id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Fee discount added — {_describe(row, currency(db, company_id))}.",
    )
    db.refresh(row)
    return discount_out(row)


def update_discount(
    db: Session,
    discount_id: UUID,
    data: DiscountPatch,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> DiscountOut:
    row = get_or_404(
        db, FeeDiscount, discount_id, company_id=company_id, label="Discount"
    )
    values = data.model_dump(exclude_unset=True)
    for required in ("name", "kind", "value", "is_active"):
        if required in values and values[required] is None:
            values.pop(required)
    kind = values.get("kind", row.kind)
    value = values.get("value", row.value)
    if kind == DiscountKind.percent and Decimal(value) > 100:
        raise field_error("value", "A percent discount can be at most 100.")
    _check_refs(
        db, values.get("fee_item_id"), values.get("academic_year_id"), company_id
    )
    cur = currency(db, company_id)
    before = _describe(row, cur)
    for key, v in values.items():
        setattr(row, key, v)
    safe_commit(db)
    db.refresh(row)
    db.expire(row, ["fee_item", "academic_year"])
    after = _describe(row, cur)
    if after != before:
        post_note(
            db,
            res_model=STUDENT_RES_MODEL,
            res_id=row.student_id,
            company_id=company_id,
            actor_id=actor_id,
            body=f"Fee discount changed — {before} → {after}.",
        )
        db.refresh(row)
    return discount_out(row)


def delete_discount(
    db: Session, discount_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> None:
    row = get_or_404(
        db, FeeDiscount, discount_id, company_id=company_id, label="Discount"
    )
    text = _describe(row, currency(db, company_id))
    student_id = row.student_id
    db.delete(row)
    safe_commit(db)
    post_note(
        db,
        res_model=STUDENT_RES_MODEL,
        res_id=student_id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Fee discount removed — {text}.",
    )


# ── For reports: bills, payments and receipts per student ────────────────────


def guardian_students(
    db: Session, partner_id: UUID, *, company_id: UUID
) -> list[SchStudent]:
    """Every child billed to this guardian (any bill, any state but
    cancelled)."""
    ids = [
        sid
        for (sid,) in db.query(FeeBill.student_id)
        .join(Invoice, Invoice.id == FeeBill.invoice_id)
        .filter(
            FeeBill.company_id == company_id,
            Invoice.partner_id == partner_id,
            FeeBill.status != BillStatus.cancelled,
        )
        .distinct()
        .all()
    ]
    if not ids:
        return []
    return (
        db.query(SchStudent)
        .filter(SchStudent.id.in_(ids))
        .order_by(func.lower(SchStudent.last_name), func.lower(SchStudent.first_name))
        .all()
    )
