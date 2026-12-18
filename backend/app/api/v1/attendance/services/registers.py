"""Registers: the sheet for a class and day, saving it, the register list
and deletes.

A register lists exactly the students in the class on its date (the
enrollment rule in ``common.in_class_on``). Saving replaces the whole
register; the audit trail says what changed, student by student, in
words. A deleted register leaves a note on the class it belonged to.
"""

from datetime import UTC, date, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from api.v1.school.models import SchClass, SchStudent, SchTerm
from api.v1.school.services.common import WEEKDAY_LABELS, get_or_404, post_note
from api.v1.school.services.photos import photo_version
from api.v1.user_profiles.models import UserProfile
from api.v1.users.models import User
from core.db import safe_commit, safe_flush
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import company_zone, field_error

from ..models import AttendanceStatus, AttLine, AttRegister
from ..schemas import (
    BulkDeleteResult,
    Ref,
    RegisterListItem,
    Sheet,
    SheetLine,
    SheetLineIn,
    SheetSave,
    StatusCounts,
)
from .common import (
    STATUS_LABELS,
    counts_of,
    counts_text,
    day_problem,
    fmt_day,
    roster,
    today,
    user_name,
    user_ref,
)
from .notices import notices_enabled, send_absence_notices

RES_MODEL = AttRegister.__chatter_model__
CLASS_MODEL = SchClass.__chatter_model__


def load_class(db: Session, class_id: UUID, *, company_id: UUID) -> SchClass:
    return get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")


def find_register(
    db: Session, class_id: UUID, day: date, *, company_id: UUID
) -> AttRegister | None:
    return (
        db.query(AttRegister)
        .filter(
            AttRegister.company_id == company_id,
            AttRegister.class_id == class_id,
            AttRegister.date == day,
        )
        .first()
    )


def get_register(db: Session, register_id: UUID, *, company_id: UUID) -> AttRegister:
    return get_or_404(
        db, AttRegister, register_id, company_id=company_id, label="Register"
    )


# ── The sheet ─────────────────────────────────────────────────────────────────


def _mark(status_: AttendanceStatus, minutes: int | None, reason: str | None) -> str:
    """ "Absent (Sick)", "Late (15 min, Bus)", "Present"."""
    extras = []
    if minutes is not None:
        extras.append(f"{minutes} min")
    if reason:
        extras.append(reason)
    label = STATUS_LABELS[status_]
    return f"{label} ({', '.join(extras)})" if extras else label


def build_sheet(db: Session, cls: SchClass, day: date, *, company_id: UUID) -> Sheet:
    register = find_register(db, cls.id, day, company_id=company_id)
    term, why_not = day_problem(
        db,
        company_id=company_id,
        year=cls.academic_year,
        day=day,
        today=today(db, company_id),
    )
    students = roster(db, cls.id, day)
    if why_not is None and not students:
        why_not = f"{cls.name} has no students on {fmt_day(day)}."

    saved = {line.student_id: line for line in register.lines} if register else {}
    lines: list[SheetLine] = []
    for student in students:
        line = saved.get(student.id)
        lines.append(
            SheetLine(
                student_id=student.id,
                student_number=student.student_number,
                full_name=student.full_name,
                photo_version=photo_version(student),
                status=line.status if line else AttendanceStatus.present,
                minutes_late=line.minutes_late if line else None,
                reason=line.reason if line else None,
                recorded=line is not None,
                guardian_notified_at=line.guardian_notified_at if line else None,
            )
        )
    on_roster = {s.id for s in students}
    gone = [line for sid, line in saved.items() if sid not in on_roster]
    gone.sort(
        key=lambda ln: (ln.student.last_name.lower(), ln.student.first_name.lower())
    )
    for line in gone:
        lines.append(
            SheetLine(
                student_id=line.student_id,
                student_number=line.student.student_number,
                full_name=line.student.full_name,
                photo_version=photo_version(line.student),
                status=line.status,
                minutes_late=line.minutes_late,
                reason=line.reason,
                recorded=True,
                in_class=False,
                guardian_notified_at=line.guardian_notified_at,
            )
        )

    counted = (
        counts_of(line.status for line in register.lines)
        if register
        else StatusCounts()
    )
    shown_term = register.term if register else term
    return Sheet(
        id=register.id if register else None,
        exists=register is not None,
        class_id=cls.id,
        class_name=cls.name,
        academic_year=Ref(id=cls.academic_year.id, name=cls.academic_year.name),
        date=day,
        weekday=WEEKDAY_LABELS[day.weekday()],
        term=Ref(id=shown_term.id, name=shown_term.name) if shown_term else None,
        can_take=why_not is None,
        why_not=why_not,
        notes=register.notes if register else None,
        taken_by=user_ref(register.taken_by) if register else None,
        taken_at=register.taken_at if register else None,
        updated_at=register.updated_at if register else None,
        counts=counted,
        lines=lines,
        absence_notices_enabled=notices_enabled(db, company_id),
    )


def get_sheet(db: Session, class_id: UUID, day: date, *, company_id: UUID) -> Sheet:
    cls = load_class(db, class_id, company_id=company_id)
    return build_sheet(db, cls, day, company_id=company_id)


def register_exists(
    db: Session, class_id: UUID, day: date, *, company_id: UUID
) -> bool:
    load_class(db, class_id, company_id=company_id)
    return find_register(db, class_id, day, company_id=company_id) is not None


def _check_lines(
    db: Session,
    cls: SchClass,
    day: date,
    lines: list[SheetLineIn],
) -> tuple[list[SchStudent], dict[str, str]]:
    """Every problem with the lines at once: ``{field: message}``."""
    students = roster(db, cls.id, day)
    by_id = {s.id: s for s in students}
    errors: dict[str, str] = {}
    seen: set[UUID] = set()
    strangers = [ln.student_id for ln in lines if ln.student_id not in by_id]
    names = (
        {
            s.id: s.full_name
            for s in db.query(SchStudent).filter(
                SchStudent.company_id == cls.company_id, SchStudent.id.in_(strangers)
            )
        }
        if strangers
        else {}
    )

    for i, line in enumerate(lines):
        if line.student_id in seen:
            errors[f"lines.{i}.student_id"] = "This student is listed twice."
            continue
        seen.add(line.student_id)
        if line.student_id not in by_id:
            name = names.get(line.student_id)
            errors[f"lines.{i}.student_id"] = (
                f"{name} is not in {cls.name} on {fmt_day(day)}."
                if name
                else "Student not found."
            )
            continue
        if line.minutes_late is not None and line.status != AttendanceStatus.late:
            errors[f"lines.{i}.minutes_late"] = (
                "Minutes late can only be given when the student is marked Late."
            )
    missing = [s for s in students if s.id not in seen]
    if missing:
        listed = ", ".join(s.full_name for s in missing)
        errors["lines"] = (
            f"Missing from the register: {listed}."
            if len(missing) > 1
            else f"{listed} is missing from the register."
        )
    return students, errors


def _refuse(errors: dict[str, str]) -> HTTPException:
    messages = list(dict.fromkeys(errors.values()))
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail={"message": " ".join(messages), "fields": errors},
    )


def save_sheet(
    db: Session,
    class_id: UUID,
    day: date,
    data: SheetSave,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> Sheet:
    cls = load_class(db, class_id, company_id=company_id)
    term, why_not = day_problem(
        db,
        company_id=company_id,
        year=cls.academic_year,
        day=day,
        today=today(db, company_id),
    )
    if why_not is not None:
        raise field_error("date", why_not)
    register = find_register(db, cls.id, day, company_id=company_id)
    _check_base(db, cls, day, register, data, company_id=company_id)
    dropped = (
        _fit_to_roster(db, cls, day, data, company_id=company_id)
        if data.recorded_at is not None
        else []
    )
    students, errors = _check_lines(db, cls, day, data.lines)
    if not students:
        errors.setdefault("lines", f"{cls.name} has no students on {fmt_day(day)}.")
    if errors:
        raise _refuse(errors)

    names = {s.id: s.full_name for s in students}
    offline_at = _offline_stamp(db, data.recorded_at, company_id=company_id)
    was_absent = {
        ln.student_id
        for ln in (register.lines if register else [])
        if ln.status == AttendanceStatus.absent
    }
    if register is None:
        _create(
            db,
            cls,
            day,
            term,
            data,
            company_id=company_id,
            actor_id=actor_id,
            offline_at=offline_at,
        )
    else:
        _update(
            db,
            register,
            term,
            data,
            names,
            company_id=company_id,
            actor_id=actor_id,
            offline_at=offline_at,
        )
    # After the commit: email the guardians of today's new absences.
    notices = send_absence_notices(
        db,
        cls,
        day,
        company_id=company_id,
        actor_id=actor_id,
        already_absent=was_absent,
    )
    db.expire_all()
    sheet = build_sheet(db, cls, day, company_id=company_id)
    sheet.notices_sent = notices.emails
    sheet.notices_students = notices.students
    sheet.dropped = dropped
    return sheet


def _changed(register: AttRegister | None, data: SheetSave) -> bool:
    """Whether the register is no longer what the sender started from."""
    if data.base_exists is None:
        return False
    if register is None:
        return data.base_exists
    if not data.base_exists:
        return True
    return data.base_updated_at != register.updated_at


def _check_base(
    db: Session,
    cls: SchClass,
    day: date,
    register: AttRegister | None,
    data: SheetSave,
    *,
    company_id: UUID,
) -> None:
    if not _changed(register, data):
        return
    if register is None:
        message = (
            f"The register for {cls.name} on {fmt_day(day)} was deleted while "
            "you were working on it."
        )
    else:
        who = user_name(register.taken_by)
        message = (
            f"The register for {cls.name} on {fmt_day(day)} was saved by someone "
            "else while you were working on it."
            if data.base_exists or not who
            else f"{who} has already taken the register for {cls.name} on "
            f"{fmt_day(day)}."
        )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "message": message,
            "code": "register_changed",
            "sheet": build_sheet(db, cls, day, company_id=company_id).model_dump(
                mode="json"
            ),
        },
    )


def _fit_to_roster(
    db: Session, cls: SchClass, day: date, data: SheetSave, *, company_id: UUID
) -> list[str]:
    """A register taken offline against a class list that has since changed.

    Marks for students no longer in the class that day are left out and
    named. Students the device never listed can't be guessed: the save is
    refused (409 ``roster_changed``) with the register as it should be, so
    the person marks them and sends again.
    """
    students = roster(db, cls.id, day)
    on = {s.id for s in students}
    gone = [ln.student_id for ln in data.lines if ln.student_id not in on]
    dropped: list[str] = []
    if gone:
        names = {
            s.id: s.full_name
            for s in db.query(SchStudent).filter(
                SchStudent.company_id == company_id, SchStudent.id.in_(gone)
            )
        }
        dropped = sorted(
            names.get(sid, "A student no longer on record") for sid in gone
        )
        data.lines = [ln for ln in data.lines if ln.student_id in on]
    sent = {ln.student_id for ln in data.lines}
    missing = [s for s in students if s.id not in sent]
    if missing:
        listed = ", ".join(s.full_name for s in missing)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": (
                    f"{cls.name} has changed since this register was taken. "
                    f"Not marked yet: {listed}."
                ),
                "code": "roster_changed",
                "missing": [
                    {"student_id": str(s.id), "full_name": s.full_name} for s in missing
                ],
                "dropped": dropped,
                "sheet": build_sheet(db, cls, day, company_id=company_id).model_dump(
                    mode="json"
                ),
            },
        )
    return dropped


def _offline_stamp(
    db: Session, recorded_at: datetime | None, *, company_id: UUID
) -> datetime | None:
    """When an offline register was taken, never later than now (a device
    clock can be wrong), in the company's time zone."""
    if recorded_at is None:
        return None
    if recorded_at.tzinfo is None:
        recorded_at = recorded_at.replace(tzinfo=UTC)
    return min(recorded_at, datetime.now(UTC)).astimezone(company_zone(db, company_id))


def _offline_text(offline_at: datetime) -> str:
    return (
        f"taken with no connection on {fmt_day(offline_at.date())} at "
        f"{offline_at:%H:%M} and sent when the device was back online"
    )


def _create(
    db, cls, day, term, data: SheetSave, *, company_id, actor_id, offline_at=None
) -> None:
    register = AttRegister(
        company_id=company_id,
        class_id=cls.id,
        date=day,
        term_id=term.id,
        taken_by_id=actor_id,
        taken_at=offline_at or datetime.now(UTC),
        notes=data.notes,
    )
    for line in data.lines:
        register.lines.append(
            AttLine(
                company_id=company_id,
                student_id=line.student_id,
                status=line.status,
                minutes_late=line.minutes_late,
                reason=line.reason,
            )
        )
    db.add(register)
    safe_flush(db)
    body = f"Register taken: {counts_text(counts_of(ln.status for ln in data.lines))}."
    if offline_at is not None:
        body = (
            f"Register {_offline_text(offline_at)}: "
            f"{counts_text(counts_of(ln.status for ln in data.lines))}."
        )
    if data.notes:
        body += f"\nNotes: {data.notes}"
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=register.id,
        company_id=company_id,
        actor_id=actor_id,
        body=body,
    )


def _update(
    db,
    register: AttRegister,
    term,
    data: SheetSave,
    names,
    *,
    company_id,
    actor_id,
    offline_at=None,
) -> None:
    changes: list[str] = []
    existing = {line.student_id: line for line in register.lines}
    sent = {line.student_id for line in data.lines}

    for line in data.lines:
        name = names[line.student_id]
        current = existing.get(line.student_id)
        new_mark = (line.status, line.minutes_late, line.reason)
        if current is None:
            register.lines.append(
                AttLine(
                    company_id=company_id,
                    student_id=line.student_id,
                    status=line.status,
                    minutes_late=line.minutes_late,
                    reason=line.reason,
                )
            )
            changes.append(f"{name}: added as {_mark(*new_mark)}")
            continue
        old_mark = (current.status, current.minutes_late, current.reason)
        if old_mark != new_mark:
            changes.append(f"{name}: {_mark(*old_mark)} → {_mark(*new_mark)}")
            current.status, current.minutes_late, current.reason = new_mark

    for student_id, current in existing.items():
        if student_id not in sent:
            changes.append(
                f"{current.student.full_name}: removed (not in {register.school_class.name} "
                f"on {fmt_day(register.date)})"
            )
            register.lines.remove(current)

    if (register.notes or None) != data.notes:
        changes.append(f"Notes: {register.notes or '—'} → {data.notes or '—'}")
        register.notes = data.notes
    if term is not None and register.term_id != term.id:
        register.term_id = term.id

    if not changes:
        safe_commit(db)
        return
    # A changed line does not touch the register's own row, and the
    # register's "last changed" is what the next save is compared with.
    register.updated_at = datetime.now(UTC)
    safe_flush(db)
    heading = (
        f"Register changed ({_offline_text(offline_at)}):"
        if offline_at is not None
        else "Register changed:"
    )
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=register.id,
        company_id=company_id,
        actor_id=actor_id,
        body=heading + "\n" + "\n".join(changes),
    )


# ── The register list ─────────────────────────────────────────────────────────


def _count_columns():
    def _n(status_: AttendanceStatus):
        return func.coalesce(
            func.sum(case((AttLine.status == status_, 1), else_=0)), 0
        ).label(status_.value)

    return [
        _n(AttendanceStatus.present),
        _n(AttendanceStatus.absent),
        _n(AttendanceStatus.late),
        _n(AttendanceStatus.excused),
    ]


def registers_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    class_id: UUID | None = None,
    term_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str | None = None,
):
    if date_from and date_to and date_to < date_from:
        raise field_error("date_to", "Date to must be on or after Date from.")
    counts = (
        db.query(
            AttLine.register_id.label("register_id"),
            *_count_columns(),
            func.count(AttLine.id).label("total"),
        )
        .group_by(AttLine.register_id)
        .subquery()
    )
    taker = func.lower(func.coalesce(UserProfile.full_name, User.email))
    query = (
        db.query(AttRegister)
        .join(SchClass, SchClass.id == AttRegister.class_id)
        .join(SchTerm, SchTerm.id == AttRegister.term_id)
        .outerjoin(counts, counts.c.register_id == AttRegister.id)
        .outerjoin(User, User.id == AttRegister.taken_by_id)
        .outerjoin(UserProfile, UserProfile.user_id == User.id)
        .filter(AttRegister.company_id == company_id)
    )
    cond = ilike_any(q, SchClass.name)
    if cond is not None:
        query = query.filter(cond)
    if class_id is not None:
        query = query.filter(AttRegister.class_id == class_id)
    if term_id is not None:
        query = query.filter(AttRegister.term_id == term_id)
    if academic_year_id is not None:
        query = query.filter(SchTerm.academic_year_id == academic_year_id)
    if date_from is not None:
        query = query.filter(AttRegister.date >= date_from)
    if date_to is not None:
        query = query.filter(AttRegister.date <= date_to)
    columns = {
        "date": AttRegister.date,
        "class": func.lower(SchClass.name),
        "term": SchTerm.start_date,
        "present": func.coalesce(counts.c.present, 0),
        "absent": func.coalesce(counts.c.absent, 0),
        "late": func.coalesce(counts.c.late, 0),
        "excused": func.coalesce(counts.c.excused, 0),
        "total": func.coalesce(counts.c.total, 0),
        "taken_by": taker,
        "taken_at": AttRegister.taken_at,
    }
    return apply_sort(
        query,
        sort,
        columns,
        default=[AttRegister.date.desc(), func.lower(SchClass.name)],
        tiebreak=AttRegister.id,
    )


def _counts_by_register(db: Session, ids: list[UUID]) -> dict[UUID, StatusCounts]:
    result = {rid: StatusCounts() for rid in ids}
    if not ids:
        return result
    rows = (
        db.query(AttLine.register_id, AttLine.status, func.count(AttLine.id))
        .filter(AttLine.register_id.in_(ids))
        .group_by(AttLine.register_id, AttLine.status)
        .all()
    )
    for register_id, status_, n in rows:
        counts = result[register_id]
        setattr(counts, status_.value, n)
        counts.total += n
    return result


def decorate(db: Session, rows: list[AttRegister]) -> list[RegisterListItem]:
    counts = _counts_by_register(db, [r.id for r in rows])
    items = []
    for r in rows:
        c = counts[r.id]
        items.append(
            RegisterListItem(
                id=r.id,
                class_id=r.class_id,
                class_name=r.school_class.name,
                academic_year=r.school_class.academic_year.name,
                date=r.date,
                term_id=r.term_id,
                term_name=r.term.name,
                present=c.present,
                absent=c.absent,
                late=c.late,
                excused=c.excused,
                total=c.total,
                taken_by=user_ref(r.taken_by),
                taken_at=r.taken_at,
            )
        )
    return items


# ── Deletes ───────────────────────────────────────────────────────────────────


def _delete(db: Session, register: AttRegister, *, actor_id: UUID | None) -> None:
    """Delete the register and say so on its class's audit trail (the
    register's own thread goes with it). ``post_note`` commits both."""
    counted = counts_of(line.status for line in register.lines)
    class_id, company_id, day = register.class_id, register.company_id, register.date
    db.delete(register)
    safe_flush(db)
    post_note(
        db,
        res_model=CLASS_MODEL,
        res_id=class_id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Register for {fmt_day(day)} deleted ({counts_text(counted)}).",
    )


def delete_register(
    db: Session, register_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> None:
    register = get_register(db, register_id, company_id=company_id)
    _delete(db, register, actor_id=actor_id)


def bulk_delete_registers(
    db: Session, ids: list[UUID], *, company_id: UUID, actor_id: UUID | None
) -> BulkDeleteResult:
    rows = (
        db.query(AttRegister)
        .filter(AttRegister.company_id == company_id, AttRegister.id.in_(ids))
        .order_by(AttRegister.date, AttRegister.id)
        .all()
    )
    for register in rows:
        _delete(db, register, actor_id=actor_id)
    return BulkDeleteResult(deleted=len(rows), failed=[])
