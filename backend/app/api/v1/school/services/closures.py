"""Closures: days the whole school is shut (a public holiday, a mid-term
break). Both ends count.

Two closures never overlap (the message names the other one). A closure
takes its days out of the school calendar: ``publish_timetable`` writes no
lesson on them and the dependent apps refuse to record on them (attendance
takes no register). Any change to a closure's days marks every term they
touch as changed, so a published timetable says "publish again".

Apps that depend on ``school`` can refuse a closure through
``register_closure_check`` (attendance refuses one covering days with
registers already taken); nothing here imports from them.

A config list like the periods: read with ``read``, changed with
``configure``, no audit trail of its own.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import register_constraint_message, safe_commit
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import check_date_order, company_today, field_error

from ..models import SchClosure, SchTerm
from ..schemas import (
    BulkDeleteResult,
    ClosureBrief,
    ClosureCreate,
    ClosureResponse,
    ClosureUpdate,
    ClosureWhen,
)
from .common import closure_span, get_or_404

register_constraint_message(
    "ck_sch_closures_dates", "End date must be on or after Start date."
)

CLOSURE_SORT = {
    "name": func.lower(SchClosure.name),
    "start_date": SchClosure.start_date,
    "end_date": SchClosure.end_date,
}

#: ``fn(db, company_id, start, end) -> message | None``: a dependent app's
#: reason to refuse a closure over those days (both included).
ClosureCheck = Callable[[Session, UUID, date, date], str | None]
_CLOSURE_CHECKS: list[ClosureCheck] = []


def register_closure_check(fn: ClosureCheck) -> ClosureCheck:
    """Let a dependent app refuse a closure: ``fn`` runs on create and when a
    closure's dates change, and a message it returns is shown under the
    start date. Registering the same function twice adds it once."""
    if fn not in _CLOSURE_CHECKS:
        _CLOSURE_CHECKS.append(fn)
    return fn


# ── Responses ─────────────────────────────────────────────────────────────────


def brief(closure: SchClosure) -> ClosureBrief:
    return ClosureBrief(
        id=closure.id,
        name=closure.name,
        start_date=closure.start_date,
        end_date=closure.end_date,
    )


def _response(closure: SchClosure, today: date) -> ClosureResponse:
    if closure.end_date < today:
        state = "past"
    elif closure.start_date > today:
        state = "upcoming"
    else:
        state = "current"
    return ClosureResponse(
        id=closure.id,
        name=closure.name,
        start_date=closure.start_date,
        end_date=closure.end_date,
        note=closure.note,
        days=(closure.end_date - closure.start_date).days + 1,
        state=state,
    )


# ── Reads ─────────────────────────────────────────────────────────────────────


def closures_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    when: ClosureWhen = "all",
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str | None = None,
):
    """Closures by ``q`` (name, note), by ``when`` against today and, with a
    range, those touching it. Soonest first; past ones latest first."""
    query = db.query(SchClosure).filter(SchClosure.company_id == company_id)
    cond = ilike_any(q, SchClosure.name, SchClosure.note)
    if cond is not None:
        query = query.filter(cond)
    if when != "all":
        today = company_today(db, company_id)
        if when == "upcoming":
            query = query.filter(SchClosure.end_date >= today)
        else:
            query = query.filter(SchClosure.end_date < today)
    if date_from is not None:
        query = query.filter(SchClosure.end_date >= date_from)
    if date_to is not None:
        query = query.filter(SchClosure.start_date <= date_to)
    default = SchClosure.start_date.desc() if when == "past" else SchClosure.start_date
    return apply_sort(
        query, sort, CLOSURE_SORT, default=default, tiebreak=SchClosure.id
    )


def decorate(db: Session, company_id: UUID, rows: list[SchClosure]):
    today = company_today(db, company_id)
    return [_response(c, today) for c in rows]


def get_closure(db: Session, closure_id: UUID, *, company_id: UUID) -> ClosureResponse:
    closure = get_or_404(
        db, SchClosure, closure_id, company_id=company_id, label="Closure"
    )
    return _response(closure, company_today(db, company_id))


def upcoming(
    db: Session, company_id: UUID, today: date, *, limit: int = 3
) -> tuple[SchClosure | None, list[SchClosure]]:
    """The closure running ``today`` (if any) and the next ``limit`` that
    start after it."""
    running = (
        db.query(SchClosure)
        .filter(
            SchClosure.company_id == company_id,
            SchClosure.start_date <= today,
            SchClosure.end_date >= today,
        )
        .first()
    )
    later = (
        db.query(SchClosure)
        .filter(SchClosure.company_id == company_id, SchClosure.start_date > today)
        .order_by(SchClosure.start_date, SchClosure.id)
        .limit(limit)
        .all()
    )
    return running, later


# ── Writes ────────────────────────────────────────────────────────────────────


def _check(
    db: Session,
    *,
    company_id: UUID,
    exclude_id: UUID | None,
    start: date,
    end: date,
) -> None:
    try:
        check_date_order(
            start,
            end,
            start_label="Start date",
            end_label="End date",
            end_field="end_date",
        )
    except ValueError as exc:
        raise field_error("end_date", str(exc)) from exc
    q = db.query(SchClosure).filter(
        SchClosure.company_id == company_id,
        SchClosure.start_date <= end,
        SchClosure.end_date >= start,
    )
    if exclude_id is not None:
        q = q.filter(SchClosure.id != exclude_id)
    other = q.order_by(SchClosure.start_date).first()
    if other is not None:
        raise field_error(
            "start_date",
            f"These dates overlap {other.name} "
            f"({closure_span(other.start_date, other.end_date)}).",
            409,
        )
    message = closure_refusal(db, company_id, start, end)
    if message:
        raise field_error("start_date", message, 409)


def closure_refusal(
    db: Session, company_id: UUID, start: date, end: date
) -> str | None:
    """The first dependent app's reason to refuse a closure over those days
    (attendance: registers already taken), or None."""
    for check in _CLOSURE_CHECKS:
        message = check(db, company_id, start, end)
        if message:
            return message
    return None


def _mark_terms_changed(db: Session, company_id: UUID, *ranges) -> None:
    """Every term touching one of the ``(start, end)`` ranges has changed
    lessons: its published calendar needs publishing again."""
    now = datetime.now(UTC)
    for start, end in ranges:
        terms = db.query(SchTerm).filter(
            SchTerm.company_id == company_id,
            SchTerm.start_date <= end,
            SchTerm.end_date >= start,
        )
        for term in terms:
            term.timetable_changed_at = now


def create_closure(
    db: Session, data: ClosureCreate, *, company_id: UUID
) -> ClosureResponse:
    _check(
        db,
        company_id=company_id,
        exclude_id=None,
        start=data.start_date,
        end=data.end_date,
    )
    closure = SchClosure(company_id=company_id, **data.model_dump())
    db.add(closure)
    _mark_terms_changed(db, company_id, (data.start_date, data.end_date))
    safe_commit(db)
    db.refresh(closure)
    return _response(closure, company_today(db, company_id))


def update_closure(
    db: Session, closure_id: UUID, data: ClosureUpdate, *, company_id: UUID
) -> ClosureResponse:
    closure = get_or_404(
        db, SchClosure, closure_id, company_id=company_id, label="Closure"
    )
    fields = data.model_dump(exclude_unset=True)
    labels = {"name": "Name", "start_date": "Start date", "end_date": "End date"}
    for key, label in labels.items():
        if key in fields and fields[key] is None:
            raise field_error(key, f"{label} is required.")
    old = (closure.start_date, closure.end_date)
    start = fields.get("start_date", closure.start_date)
    end = fields.get("end_date", closure.end_date)
    dates_changed = (start, end) != old
    if dates_changed:
        _check(db, company_id=company_id, exclude_id=closure.id, start=start, end=end)
    for key, value in fields.items():
        setattr(closure, key, value)
    if dates_changed:
        _mark_terms_changed(db, company_id, old, (start, end))
    safe_commit(db)
    db.refresh(closure)
    return _response(closure, company_today(db, company_id))


def delete_closure(db: Session, closure_id: UUID, *, company_id: UUID) -> None:
    closure = get_or_404(
        db, SchClosure, closure_id, company_id=company_id, label="Closure"
    )
    _mark_terms_changed(db, company_id, (closure.start_date, closure.end_date))
    db.delete(closure)
    safe_commit(db)


def bulk_delete_closures(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    """Nothing holds on to a closure, so every one found goes."""
    rows = (
        db.query(SchClosure)
        .filter(SchClosure.company_id == company_id, SchClosure.id.in_(ids))
        .all()
    )
    _mark_terms_changed(db, company_id, *((c.start_date, c.end_date) for c in rows))
    for closure in rows:
        db.delete(closure)
    safe_commit(db)
    return BulkDeleteResult(deleted=len(rows), failed=[])
