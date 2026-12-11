"""Academic years and their terms.

A year's state (upcoming / active / completed) is read from its dates in the
company's time zone; only "current" is stored, because a school chooses when
to switch. Years never overlap one another, and a year's terms lie inside it
and never overlap each other.
"""

from datetime import date
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import check_date_order, company_today, field_error, name_taken

from ..models import (
    EnrollmentStatus,
    SchAcademicYear,
    SchClass,
    SchEnrollment,
    SchTerm,
    SchTimetableSlot,
)
from ..schemas import (
    AcademicYearCreate,
    AcademicYearResponse,
    AcademicYearUpdate,
    TermIn,
    TermResponse,
)
from .common import conflict, get_or_404


def _state(start: date, end: date, today: date) -> str:
    if today < start:
        return "upcoming"
    if today > end:
        return "completed"
    return "active"


def _term_response(term: SchTerm, today: date) -> TermResponse:
    return TermResponse(
        id=term.id,
        name=term.name,
        sequence=term.sequence,
        start_date=term.start_date,
        end_date=term.end_date,
        is_current=term.is_current,
        state=_state(term.start_date, term.end_date, today),
    )


def to_response(
    db: Session, year: SchAcademicYear, today: date, counts: dict | None = None
) -> AcademicYearResponse:
    if counts is None:
        counts = _counts(db, year.company_id, [year.id])
    class_count, student_count = counts.get(year.id, (0, 0))
    return AcademicYearResponse(
        id=year.id,
        name=year.name,
        start_date=year.start_date,
        end_date=year.end_date,
        is_current=year.is_current,
        state=_state(year.start_date, year.end_date, today),
        terms=[_term_response(t, today) for t in year.terms],
        class_count=class_count,
        student_count=student_count,
    )


def _counts(db: Session, company_id: UUID, year_ids: list[UUID]) -> dict:
    if not year_ids:
        return {}
    classes = dict(
        db.query(SchClass.academic_year_id, func.count(SchClass.id))
        .filter(
            SchClass.company_id == company_id, SchClass.academic_year_id.in_(year_ids)
        )
        .group_by(SchClass.academic_year_id)
        .all()
    )
    students = dict(
        db.query(SchEnrollment.academic_year_id, func.count(SchEnrollment.id))
        .filter(
            SchEnrollment.company_id == company_id,
            SchEnrollment.academic_year_id.in_(year_ids),
            SchEnrollment.status == EnrollmentStatus.active,
        )
        .group_by(SchEnrollment.academic_year_id)
        .all()
    )
    return {yid: (classes.get(yid, 0), students.get(yid, 0)) for yid in year_ids}


def list_years(db: Session, *, company_id: UUID) -> list[AcademicYearResponse]:
    years = (
        db.query(SchAcademicYear)
        .filter(SchAcademicYear.company_id == company_id)
        .order_by(SchAcademicYear.start_date.desc(), SchAcademicYear.id)
        .all()
    )
    today = company_today(db, company_id)
    counts = _counts(db, company_id, [y.id for y in years])
    return [to_response(db, y, today, counts) for y in years]


def get_year(db: Session, year_id: UUID, *, company_id: UUID) -> AcademicYearResponse:
    year = get_or_404(
        db, SchAcademicYear, year_id, company_id=company_id, label="Academic year"
    )
    return to_response(db, year, company_today(db, company_id))


# ── Rules ─────────────────────────────────────────────────────────────────────


def _guard_name(
    db: Session, company_id: UUID, name: str, exclude_id: UUID | None
) -> None:
    if name_taken(
        db,
        SchAcademicYear.name,
        name,
        scope=(SchAcademicYear.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=SchAcademicYear.id,
    ):
        raise field_error(
            "name", f"An academic year named '{name}' already exists.", 409
        )


def _guard_no_overlap(
    db: Session, company_id: UUID, start: date, end: date, exclude_id: UUID | None
) -> None:
    q = db.query(SchAcademicYear).filter(
        SchAcademicYear.company_id == company_id,
        SchAcademicYear.start_date <= end,
        SchAcademicYear.end_date >= start,
    )
    if exclude_id is not None:
        q = q.filter(SchAcademicYear.id != exclude_id)
    other = q.first()
    if other is not None:
        raise field_error(
            "start_date",
            f"These dates overlap the academic year {other.name} "
            f"({other.start_date.isoformat()} to {other.end_date.isoformat()}).",
            409,
        )


def _check_terms(terms: list[TermIn], start: date, end: date) -> None:
    seen_numbers: set[int] = set()
    seen_names: set[str] = set()
    for i, term in enumerate(terms):
        where = f"terms.{i}"
        if term.sequence in seen_numbers:
            raise field_error(
                f"{where}.sequence", f"Term number {term.sequence} is used twice."
            )
        seen_numbers.add(term.sequence)
        key = term.name.casefold()
        if key in seen_names:
            raise field_error(f"{where}.name", f"Two terms are named '{term.name}'.")
        seen_names.add(key)
        if term.start_date < start or term.end_date > end:
            raise field_error(
                f"{where}.start_date",
                f"{term.name} must lie within the academic year "
                f"({start.isoformat()} to {end.isoformat()}).",
            )
    ordered = sorted(terms, key=lambda t: t.start_date)
    for prev, nxt in zip(ordered, ordered[1:], strict=False):
        if nxt.start_date <= prev.end_date:
            raise field_error(
                "terms",
                f"{nxt.name} starts before {prev.name} ends. Terms can't overlap.",
            )


def _guard_removed_terms(db: Session, year: SchAcademicYear, kept: set) -> None:
    """A term with lessons on the timetable stays until its grids are cleared."""
    for term in year.terms:
        if term.id in kept:
            continue
        lessons = (
            db.query(func.count(SchTimetableSlot.id))
            .filter(SchTimetableSlot.term_id == term.id)
            .scalar()
        )
        if lessons:
            raise field_error(
                "terms",
                f"{term.name} has {lessons} lesson{'s' if lessons != 1 else ''} on the "
                "timetable and can't be removed. Clear its timetables first.",
                409,
            )


def _clear_current_years(db: Session, company_id: UUID, keep_id: UUID | None) -> None:
    q = db.query(SchAcademicYear).filter(
        SchAcademicYear.company_id == company_id, SchAcademicYear.is_current.is_(True)
    )
    if keep_id is not None:
        q = q.filter(SchAcademicYear.id != keep_id)
    for other in q.all():
        other.is_current = False
    db.flush()


def _clear_current_terms(db: Session, company_id: UUID, keep_id: UUID | None) -> None:
    q = db.query(SchTerm).filter(
        SchTerm.company_id == company_id, SchTerm.is_current.is_(True)
    )
    if keep_id is not None:
        q = q.filter(SchTerm.id != keep_id)
    for other in q.all():
        other.is_current = False
    db.flush()


def _sync_terms(db: Session, year: SchAcademicYear, terms: list[TermIn]) -> None:
    existing = {t.id: t for t in year.terms}
    wanted = {t.id for t in terms if t.id is not None}
    for term_id, term in existing.items():
        if term_id not in wanted:
            year.terms.remove(term)
    db.flush()

    # Numbers and names may swap between rows in one save (term 2 becomes
    # term 1). Postgres checks unique keys per statement, so the kept rows
    # first move to values no real term uses (numbers stop at 12), then
    # take their new ones.
    kept = [existing[t.id] for t in terms if t.id is not None and t.id in existing]
    for i, term in enumerate(kept):
        term.sequence = 100 + i
        term.name = f"~tmp-{term.id}"
    db.flush()

    for data in terms:
        if data.id is not None and data.id in existing:
            term = existing[data.id]
        else:
            term = SchTerm(company_id=year.company_id)
            year.terms.append(term)
        term.name = data.name
        term.sequence = data.sequence
        term.start_date = data.start_date
        term.end_date = data.end_date
    db.flush()


# ── Writes ────────────────────────────────────────────────────────────────────


def create_year(
    db: Session, data: AcademicYearCreate, *, company_id: UUID
) -> AcademicYearResponse:
    _guard_name(db, company_id, data.name, None)
    _guard_no_overlap(db, company_id, data.start_date, data.end_date, None)
    _check_terms(data.terms, data.start_date, data.end_date)
    if data.is_current:
        _clear_current_years(db, company_id, None)
    year = SchAcademicYear(
        company_id=company_id,
        name=data.name,
        start_date=data.start_date,
        end_date=data.end_date,
        is_current=data.is_current,
    )
    db.add(year)
    db.flush()
    _sync_terms(db, year, data.terms)
    safe_commit(db)
    db.refresh(year)
    return to_response(db, year, company_today(db, company_id))


def update_year(
    db: Session, year_id: UUID, data: AcademicYearUpdate, *, company_id: UUID
) -> AcademicYearResponse:
    year = get_or_404(
        db, SchAcademicYear, year_id, company_id=company_id, label="Academic year"
    )
    fields = data.model_dump(exclude_unset=True)
    terms = fields.pop("terms", None)
    for required in ("name", "start_date", "end_date", "is_current"):
        if required in fields and fields[required] is None:
            raise field_error(
                required, f"{required.replace('_', ' ').capitalize()} is required."
            )

    start = fields.get("start_date", year.start_date)
    end = fields.get("end_date", year.end_date)
    try:
        check_date_order(
            start,
            end,
            start_label="Start date",
            end_label="End date",
            end_field="end_date",
            strict=True,
        )
    except ValueError as exc:
        raise field_error("end_date", str(exc)) from exc
    if "name" in fields:
        _guard_name(db, company_id, fields["name"], year.id)
    if "start_date" in fields or "end_date" in fields:
        _guard_no_overlap(db, company_id, start, end, year.id)
        # Classes keep their year; their enrollments' dates must still fit.
        outside = (
            db.query(func.count(SchEnrollment.id))
            .filter(
                SchEnrollment.academic_year_id == year.id,
                (SchEnrollment.enrolled_on > end),
            )
            .scalar()
        )
        if outside:
            raise field_error(
                "end_date",
                f"{outside} enrollment{'s start' if outside != 1 else ' starts'} after "
                f"{end.isoformat()}. Fix those first, or keep the later end date.",
                409,
            )

    if terms is not None:
        term_models = [TermIn(**t) for t in terms]
        _check_terms(term_models, start, end)
        _guard_removed_terms(db, year, {t.id for t in term_models if t.id})
    else:
        term_models = None
        _check_terms(
            [
                TermIn(
                    id=t.id,
                    name=t.name,
                    sequence=t.sequence,
                    start_date=t.start_date,
                    end_date=t.end_date,
                )
                for t in year.terms
            ],
            start,
            end,
        )

    if fields.get("is_current"):
        _clear_current_years(db, company_id, year.id)
    elif fields.get("is_current") is False and year.is_current:
        # No year current any more: neither is any of its terms.
        for term in year.terms:
            term.is_current = False
    for key, value in fields.items():
        setattr(year, key, value)
    if term_models is not None:
        _sync_terms(db, year, term_models)
    safe_commit(db)
    db.refresh(year)
    return to_response(db, year, company_today(db, company_id))


def delete_year(db: Session, year_id: UUID, *, company_id: UUID) -> None:
    year = get_or_404(
        db, SchAcademicYear, year_id, company_id=company_id, label="Academic year"
    )
    classes = (
        db.query(func.count(SchClass.id))
        .filter(SchClass.academic_year_id == year.id)
        .scalar()
    )
    if classes:
        raise conflict(
            f"{year.name} has {classes} class{'es' if classes != 1 else ''} and can't be "
            "deleted. Delete its classes first."
        )
    db.delete(year)
    safe_commit(db)


def set_current_year(
    db: Session, year_id: UUID, *, company_id: UUID
) -> AcademicYearResponse:
    year = get_or_404(
        db, SchAcademicYear, year_id, company_id=company_id, label="Academic year"
    )
    _clear_current_years(db, company_id, year.id)
    # A current term must belong to the current year.
    stale = (
        db.query(SchTerm)
        .filter(
            SchTerm.company_id == company_id,
            SchTerm.is_current.is_(True),
            SchTerm.academic_year_id != year.id,
        )
        .all()
    )
    for term in stale:
        term.is_current = False
    year.is_current = True
    safe_commit(db)
    db.refresh(year)
    return to_response(db, year, company_today(db, company_id))


def set_current_term(
    db: Session, term_id: UUID, *, company_id: UUID
) -> AcademicYearResponse:
    term = get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
    year = term.academic_year
    _clear_current_terms(db, company_id, term.id)
    _clear_current_years(db, company_id, year.id)
    year.is_current = True
    term.is_current = True
    safe_commit(db)
    db.refresh(year)
    return to_response(db, year, company_today(db, company_id))
