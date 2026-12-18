"""Exam timetables: a term's sittings, each one paper written by one or more
classes at a date and time, in register rooms, watched by invigilators.

Saving a sitting checks everything before writing and reports every problem
under its line (``classes.{i}.room_id``, ``invigilators.{i}.teacher_id``):

- the date is inside the timetable's dates, on a school day and not in a
  school closure;
- each class is of the term's year and is taught the subject; an assessment
  is the class subject's in the term; an inactive room or teacher is refused
  on a new line; an invigilator's room is one the sitting uses;
- clashes with any other sitting on that date whose times overlap, naming
  it: a class in two sittings (allowed only when both papers are electives
  that no student takes together; otherwise the students who take both are
  named), a room in two sittings, an invigilator in two sittings.

Warnings never refuse: a room seating more students than its seats, an
invigilator with a lesson then (the term's teaching timetable), a class with
no room, a room nobody watches, a class with no assessment.

Publishing puts each sitting on its invigilators' calendars (one event per
sitting, ``res_model="exm_sitting"``, written directly: no invitations) and
shows the timetable in the portal; a later change takes that sitting off the
calendars and marks the timetable as needing to be published again. Exams
imports nothing from the portal: the portal registers an announcer
(``register_announcer``) that publishing calls when asked to tell families.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from api.v1.calendar.models import AttendeeStatus, CalendarAttendee, CalendarEvent
from api.v1.company.models import Company
from api.v1.school.models import (
    SchClass,
    SchClassSubject,
    SchPeriod,
    SchRoom,
    SchStudent,
    SchSubject,
    SchTeacher,
    SchTerm,
    SchTimetableSlot,
)
from api.v1.school.services.closures import register_closure_check
from api.v1.school.services.common import closure_on, school_days
from api.v1.school.services.rooms import register_room_usage
from core.apps import app_enabled
from core.config import config
from core.db import safe_commit, safe_flush
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import company_zone, field_error, name_taken, normalize_name

from ..models import (
    ExmAssessment,
    ExmAssessmentType,
    ExmSitting,
    ExmSittingClass,
    ExmSittingInvigilator,
    ExmTimetable,
    TimetableStatus,
)
from ..schemas import (
    AssessmentsCreated,
    BulkDeleteFailure,
    BulkDeleteResult,
    ClassAssessmentOption,
    InvigilatorOut,
    PublishIn,
    PublishResult,
    PublishSkip,
    Ref,
    RoomRef,
    SittingClassOption,
    SittingClassOut,
    SittingIn,
    SittingOut,
    SittingRoomOut,
    TimetableIn,
    TimetableListItem,
    TimetableOut,
    TimetablePatch,
)
from .common import (
    Caller,
    class_roster,
    conflict,
    elective_takers,
    fmt_day,
    get_or_404,
    is_elective,
    post_note,
    published_set,
    subject_roster_ids,
    user_name,
)

S = TimetableStatus
RES_MODEL = ExmTimetable.__chatter_model__
ASSESSMENT_MODEL = ExmAssessment.__chatter_model__
#: ``CalendarEvent.res_model`` of a published sitting; ``res_id`` is the sitting.
EVENT_MODEL = "exm_sitting"
DEFAULT_MAX_MARKS = 100

TIMETABLE_SORT = {
    "name": func.lower(ExmTimetable.name),
    "start_date": ExmTimetable.start_date,
    "end_date": ExmTimetable.end_date,
    "status": ExmTimetable.status,
    "created_at": ExmTimetable.created_at,
}

STATUS_LABELS = {S.draft: "Draft", S.published: "Published"}


# ── Hooks other apps register ─────────────────────────────────────────────────


@dataclass
class Announcement:
    """What the announcer was asked to post."""

    company_id: UUID
    actor_id: UUID | None
    class_ids: list[UUID]
    title: str
    message: str


#: ``fn(db, announcement) -> (announcement_id, note)``: posts and publishes a
#: portal announcement (the portal registers it). It commits.
Announcer = Callable[[Session, Announcement], tuple[UUID, str]]
_ANNOUNCERS: list[Announcer] = []


def register_announcer(fn: Announcer) -> Announcer:
    if fn not in _ANNOUNCERS:
        _ANNOUNCERS.append(fn)
    return fn


def portal_on(db: Session, company_id: UUID) -> bool:
    """The portal app is on for the company and has said how to announce."""
    if not _ANNOUNCERS:
        return False
    company = db.get(Company, company_id)
    installed = company.installed_apps if company is not None else None
    return app_enabled("portal", config.ENABLED_APPS, installed)


def _sittings_on(db: Session, company_id: UUID, start: date, end: date):
    return (
        db.query(ExmSitting)
        .filter(
            ExmSitting.company_id == company_id,
            ExmSitting.date >= start,
            ExmSitting.date <= end,
        )
        .order_by(ExmSitting.date, ExmSitting.start_time)
    )


def _closure_check(db: Session, company_id: UUID, start: date, end: date):
    """A closure can't cover a day with a sitting."""
    found = _sittings_on(db, company_id, start, end).first()
    if found is None:
        return None
    n = _sittings_on(db, company_id, start, end).count()
    more = f" and {n - 1} more" if n > 1 else ""
    return (
        f"{found.label} ({found.timetable.name}) is on {fmt_day(found.date)}{more}. "
        "Move the exam sittings first."
    )


register_closure_check(_closure_check)


def _room_usage(db: Session, company_id: UUID, ids: list[UUID]) -> dict[UUID, int]:
    out: dict[UUID, set[UUID]] = {}
    for model in (ExmSittingClass, ExmSittingInvigilator):
        for room_id, sitting_id in db.query(model.room_id, model.sitting_id).filter(
            model.company_id == company_id, model.room_id.in_(ids)
        ):
            out.setdefault(room_id, set()).add(sitting_id)
    return {room_id: len(found) for room_id, found in out.items()}


register_room_usage(_room_usage, one="exam sitting", many="exam sittings")


# ── Small helpers ─────────────────────────────────────────────────────────────


def hm(value: time) -> str:
    return value.strftime("%H:%M")


def when(sitting: ExmSitting) -> str:
    """ "Mon 7 Apr 2026, 08:30–10:00"."""
    return (
        f"{sitting.date:%a} {fmt_day(sitting.date)}, "
        f"{hm(sitting.start_time)}–{hm(sitting.end_time)}"
    )


def _overlaps(a_start: time, a_end: time, b_start: time, b_end: time) -> bool:
    return a_start < b_end and b_start < a_end


def _room_ref(room: SchRoom | None) -> RoomRef | None:
    if room is None:
        return None
    return RoomRef(id=room.id, name=room.name, seats=room.seats)


def _user_id(teacher: SchTeacher | None) -> UUID | None:
    if teacher is None or teacher.employee is None:
        return None
    return teacher.employee.user_id


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _names(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


# ── Timetables ────────────────────────────────────────────────────────────────


def get_timetable(db: Session, timetable_id: UUID, *, company_id: UUID) -> ExmTimetable:
    return get_or_404(
        db, ExmTimetable, timetable_id, company_id=company_id, label="Exam timetable"
    )


def timetables_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    term_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    status_filter: TimetableStatus | None = None,
    sort: str | None = None,
):
    query = db.query(ExmTimetable).filter(ExmTimetable.company_id == company_id)
    cond = ilike_any(q, ExmTimetable.name, ExmTimetable.notes)
    if cond is not None:
        query = query.filter(cond)
    if term_id is not None:
        query = query.filter(ExmTimetable.term_id == term_id)
    if academic_year_id is not None:
        query = query.join(SchTerm, SchTerm.id == ExmTimetable.term_id).filter(
            SchTerm.academic_year_id == academic_year_id
        )
    if status_filter is not None:
        query = query.filter(ExmTimetable.status == status_filter)
    return apply_sort(
        query,
        sort,
        TIMETABLE_SORT,
        default=ExmTimetable.start_date.desc(),
        tiebreak=ExmTimetable.id,
    )


def _counts(db: Session, ids: list[UUID]) -> tuple[dict, dict]:
    sittings = dict(
        db.query(ExmSitting.timetable_id, func.count(ExmSitting.id))
        .filter(ExmSitting.timetable_id.in_(ids))
        .group_by(ExmSitting.timetable_id)
        .all()
    )
    classes = dict(
        db.query(
            ExmSitting.timetable_id, func.count(func.distinct(ExmSittingClass.class_id))
        )
        .join(ExmSittingClass, ExmSittingClass.sitting_id == ExmSitting.id)
        .filter(ExmSitting.timetable_id.in_(ids))
        .group_by(ExmSitting.timetable_id)
        .all()
    )
    return sittings, classes


def _item_fields(tt: ExmTimetable, sittings: int, classes: int) -> dict:
    term = tt.term
    return {
        "id": tt.id,
        "name": tt.name,
        "term": Ref(id=term.id, name=term.name),
        "academic_year": Ref(id=term.academic_year.id, name=term.academic_year.name),
        "start_date": tt.start_date,
        "end_date": tt.end_date,
        "status": tt.status,
        "assessment_type": (
            Ref(id=tt.assessment_type.id, name=tt.assessment_type.name)
            if tt.assessment_type is not None
            else None
        ),
        "sittings": sittings,
        "classes": classes,
        "needs_publish": tt.status == S.published and tt.needs_publish,
        "published_at": tt.published_at,
        "created_at": tt.created_at,
        "updated_at": tt.updated_at,
    }


def decorate(db: Session, rows: list[ExmTimetable]) -> list[TimetableListItem]:
    if not rows:
        return []
    sittings, classes = _counts(db, [r.id for r in rows])
    return [
        TimetableListItem(
            **_item_fields(r, sittings.get(r.id, 0), classes.get(r.id, 0))
        )
        for r in rows
    ]


def timetable_out(db: Session, tt: ExmTimetable, caller: Caller) -> TimetableOut:
    views = sitting_views(db, tt, list(tt.sittings))
    classes = len({c.school_class.id for v in views for c in v.classes})
    by_name = user_name(tt.published_by)
    return TimetableOut(
        **_item_fields(tt, len(views), classes),
        notes=tt.notes,
        published_by=by_name,
        sitting_list=views,
        warnings=sum(len(v.warnings) for v in views),
        can_schedule=caller.has("schedule"),
        portal_on=portal_on(db, tt.company_id),
    )


def _check_term_dates(term: SchTerm, start: date, end: date) -> None:
    problems: dict[str, str] = {}
    if start < term.start_date or start > term.end_date:
        problems["start_date"] = (
            f"Start date must be within {term.name} "
            f"({fmt_day(term.start_date)} to {fmt_day(term.end_date)})."
        )
    if end < term.start_date or end > term.end_date:
        problems["end_date"] = (
            f"End date must be within {term.name} "
            f"({fmt_day(term.start_date)} to {fmt_day(term.end_date)})."
        )
    if end < start:
        problems["end_date"] = "End date must be on or after Start date."
    if problems:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": " ".join(problems.values()), "fields": problems},
        )


def _check_name(
    db: Session, name: str, term: SchTerm, exclude_id: UUID | None = None
) -> None:
    if name_taken(
        db,
        ExmTimetable.name,
        name,
        scope=(ExmTimetable.term_id == term.id,),
        exclude_id=exclude_id,
        id_column=ExmTimetable.id,
    ):
        raise field_error(
            "name", f"{term.name} already has an exam timetable named '{name}'."
        )


def _assessment_type(db: Session, type_id: UUID | None, company_id: UUID):
    if type_id is None:
        return None
    found = (
        db.query(ExmAssessmentType)
        .filter(
            ExmAssessmentType.company_id == company_id,
            ExmAssessmentType.id == type_id,
        )
        .first()
    )
    if found is None:
        raise field_error("assessment_type_id", "Assessment type not found.")
    return found


def create_timetable(
    db: Session, data: TimetableIn, *, company_id: UUID, caller: Caller
) -> TimetableOut:
    term = (
        db.query(SchTerm)
        .filter(SchTerm.company_id == company_id, SchTerm.id == data.term_id)
        .first()
    )
    if term is None:
        raise field_error("term_id", "Term not found.")
    name = normalize_name(data.name) or ""
    _check_name(db, name, term)
    _check_term_dates(term, data.start_date, data.end_date)
    kind = _assessment_type(db, data.assessment_type_id, company_id)
    if kind is not None and not kind.is_active:
        raise field_error(
            "assessment_type_id", f"{kind.name} is inactive. Pick an active type."
        )
    tt = ExmTimetable(
        company_id=company_id,
        term_id=term.id,
        name=name,
        start_date=data.start_date,
        end_date=data.end_date,
        assessment_type_id=data.assessment_type_id,
        notes=data.notes,
        status=S.draft,
    )
    db.add(tt)
    safe_commit(db)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=tt.id,
        company_id=company_id,
        actor_id=caller.user_id,
        body=(
            f"Exam timetable created for {term.name} "
            f"({term.academic_year.name}): {fmt_day(tt.start_date)} to "
            f"{fmt_day(tt.end_date)}."
        ),
    )
    db.refresh(tt)
    return timetable_out(db, tt, caller)


def update_timetable(
    db: Session,
    timetable_id: UUID,
    data: TimetablePatch,
    *,
    company_id: UUID,
    caller: Caller,
) -> TimetableOut:
    tt = get_timetable(db, timetable_id, company_id=company_id)
    values = data.model_dump(exclude_unset=True)
    if "name" in values:
        name = normalize_name(values["name"])
        if not name:
            raise field_error("name", "Name is required.")
        _check_name(db, name, tt.term, exclude_id=tt.id)
        values["name"] = name
    for key in ("start_date", "end_date"):
        if key in values and values[key] is None:
            raise field_error(key, "This date is required.")
    start = values.get("start_date", tt.start_date)
    end = values.get("end_date", tt.end_date)
    _check_term_dates(tt.term, start, end)
    outside = [s for s in tt.sittings if s.date < start or s.date > end]
    if outside:
        field = "start_date" if any(s.date < start for s in outside) else "end_date"
        listed = _names([f"{s.label} on {fmt_day(s.date)}" for s in outside[:3]])
        more = f" and {len(outside) - 3} more" if len(outside) > 3 else ""
        raise field_error(
            field,
            f"{listed}{more} would fall outside the timetable's dates. "
            "Move or delete those sittings first.",
        )
    if "assessment_type_id" in values:
        kind = _assessment_type(db, values["assessment_type_id"], company_id)
        if kind is not None and not kind.is_active and kind.id != tt.assessment_type_id:
            raise field_error(
                "assessment_type_id", f"{kind.name} is inactive. Pick an active type."
            )
    for key, value in values.items():
        setattr(tt, key, value)
    safe_commit(db)
    db.refresh(tt)
    return timetable_out(db, tt, caller)


def _require_draft(tt: ExmTimetable) -> None:
    if tt.status != S.draft:
        raise conflict(
            f"{tt.name} is published. Put it back to draft before deleting it."
        )


def _delete(db: Session, tt: ExmTimetable) -> None:
    ids = [s.id for s in tt.sittings]
    linked = _linked_assessment_ids(db, ids)
    _drop_events(db, ids)
    db.delete(tt)
    safe_flush(db)
    sync_assessment_dates(db, linked)


def delete_timetable(db: Session, timetable_id: UUID, *, company_id: UUID) -> None:
    tt = get_timetable(db, timetable_id, company_id=company_id)
    _require_draft(tt)
    _delete(db, tt)
    safe_commit(db)


def bulk_delete(db: Session, ids: list[UUID], *, company_id: UUID) -> BulkDeleteResult:
    rows = (
        db.query(ExmTimetable)
        .filter(ExmTimetable.company_id == company_id, ExmTimetable.id.in_(ids))
        .all()
    )
    failed = []
    deleted = 0
    for tt in rows:
        if tt.status != S.draft:
            failed.append(
                BulkDeleteFailure(
                    id=tt.id,
                    label=tt.name,
                    reason="Published. Put it back to draft before deleting it.",
                )
            )
            continue
        _delete(db, tt)
        deleted += 1
    safe_commit(db)
    return BulkDeleteResult(deleted=deleted, failed=failed)


# ── Rosters and warnings ──────────────────────────────────────────────────────


class _Rosters:
    """Students writing a class subject's paper in a term, cached."""

    def __init__(self, db: Session, term: SchTerm) -> None:
        self.db = db
        self.term = term
        self._class: dict[UUID, list[SchStudent]] = {}
        self._takers: dict[UUID, set[UUID]] = {}

    def roster(self, class_id: UUID) -> list[SchStudent]:
        if class_id not in self._class:
            self._class[class_id] = class_roster(self.db, class_id, self.term)
        return self._class[class_id]

    def takers(self, cs: SchClassSubject) -> set[UUID]:
        if cs.id not in self._takers:
            self._takers.update(elective_takers(self.db, [cs.id]))
        return self._takers.get(cs.id, set())

    def ids(self, cs: SchClassSubject) -> list[UUID]:
        roster = self.roster(cs.class_id)
        if not is_elective(cs):
            return [s.id for s in roster]
        return subject_roster_ids(cs, roster, {cs.id: self.takers(cs)})

    def names(self, ids: set[UUID], class_id: UUID) -> list[str]:
        return [s.full_name for s in self.roster(class_id) if s.id in ids]


def _lessons(
    db: Session, term_id: UUID, teacher_ids: set[UUID]
) -> dict[UUID, list[SchTimetableSlot]]:
    out: dict[UUID, list[SchTimetableSlot]] = {}
    if not teacher_ids:
        return out
    for slot in db.query(SchTimetableSlot).filter(
        SchTimetableSlot.term_id == term_id,
        SchTimetableSlot.teacher_id.in_(teacher_ids),
    ):
        out.setdefault(slot.teacher_id, []).append(slot)
    return out


def _lesson_then(
    lessons: dict[UUID, list[SchTimetableSlot]], teacher_id: UUID, sitting
) -> SchTimetableSlot | None:
    for slot in lessons.get(teacher_id, []):
        period: SchPeriod = slot.period
        if slot.weekday == sitting.date.weekday() and _overlaps(
            period.start_time, period.end_time, sitting.start_time, sitting.end_time
        ):
            return slot
    return None


def sitting_views(
    db: Session, tt: ExmTimetable, sittings: list[ExmSitting]
) -> list[SittingOut]:
    rosters = _Rosters(db, tt.term)
    teacher_ids = {i.teacher_id for s in sittings for i in s.invigilators}
    lessons = _lessons(db, tt.term_id, teacher_ids)
    out = []
    for s in sittings:
        classes = sorted(s.classes, key=lambda c: c.school_class.name.casefold())
        counts = {c.id: len(rosters.ids(c.class_subject)) for c in classes}
        warnings: list[str] = []

        rooms: dict[UUID, dict] = {}
        for c in classes:
            if c.room is None:
                warnings.append(f"{c.school_class.name} has no room.")
                continue
            entry = rooms.setdefault(
                c.room.id, {"room": c.room, "classes": [], "students": 0, "inv": []}
            )
            entry["classes"].append(c.school_class.name)
            entry["students"] += counts[c.id]
        everywhere = [i for i in s.invigilators if i.room_id is None]
        for i in s.invigilators:
            if i.room_id is not None and i.room_id in rooms:
                rooms[i.room_id]["inv"].append(i.teacher.name)
        for entry in rooms.values():
            room: SchRoom = entry["room"]
            if room.seats is not None and entry["students"] > room.seats:
                warnings.append(
                    f"{room.name} seats {room.seats} but "
                    f"{_plural(entry['students'], 'student')} write here."
                )
            if not entry["inv"] and not everywhere:
                warnings.append(f"Nobody invigilates {room.name}.")
        if not s.invigilators:
            warnings.append("No invigilator.")
        for i in s.invigilators:
            slot = _lesson_then(lessons, i.teacher_id, s)
            if slot is not None:
                warnings.append(
                    f"{i.teacher.name} teaches {slot.class_subject.subject.name} "
                    f"to {slot.school_class.name} then ({slot.period.name})."
                )
        for c in classes:
            if c.assessment_id is None:
                warnings.append(
                    f"{c.school_class.name} has no assessment to mark it under."
                )

        out.append(
            SittingOut(
                id=s.id,
                subject=Ref(id=s.subject.id, name=s.subject.name),
                paper=s.paper,
                label=s.label,
                date=s.date,
                start_time=hm(s.start_time),
                end_time=hm(s.end_time),
                notes=s.notes,
                classes=[
                    SittingClassOut(
                        school_class=Ref(
                            id=c.school_class.id, name=c.school_class.name
                        ),
                        class_subject_id=c.class_subject_id,
                        assessment=(
                            Ref(id=c.assessment.id, name=c.assessment.name)
                            if c.assessment is not None
                            else None
                        ),
                        room=_room_ref(c.room),
                        students=counts[c.id],
                    )
                    for c in classes
                ],
                invigilators=[
                    InvigilatorOut(
                        teacher=Ref(id=i.teacher.id, name=i.teacher.name),
                        room=_room_ref(i.room),
                        has_user=_user_id(i.teacher) is not None,
                    )
                    for i in sorted(
                        s.invigilators, key=lambda i: i.teacher.name.casefold()
                    )
                ],
                rooms=[
                    SittingRoomOut(
                        room=_room_ref(e["room"]),  # type: ignore[arg-type]
                        classes=e["classes"],
                        students=e["students"],
                        invigilators=e["inv"] + [i.teacher.name for i in everywhere],
                    )
                    for e in sorted(
                        rooms.values(), key=lambda e: e["room"].name.casefold()
                    )
                ],
                warnings=warnings,
            )
        )
    return out


# ── The sitting form's options ────────────────────────────────────────────────


def _assessments_by_cs(
    db: Session, term_id: UUID, cs_ids: list[UUID]
) -> dict[UUID, list[ExmAssessment]]:
    out: dict[UUID, list[ExmAssessment]] = {}
    if not cs_ids:
        return out
    for a in (
        db.query(ExmAssessment)
        .filter(
            ExmAssessment.term_id == term_id,
            ExmAssessment.class_subject_id.in_(cs_ids),
        )
        .order_by(ExmAssessment.date.asc().nulls_last(), func.lower(ExmAssessment.name))
    ):
        out.setdefault(a.class_subject_id, []).append(a)
    return out


def _default_assessment(
    found: list[ExmAssessment], type_id: UUID | None
) -> ExmAssessment | None:
    if type_id is None:
        return None
    of_type = [a for a in found if a.type_id == type_id]
    return of_type[0] if len(of_type) == 1 else None


def class_options(
    db: Session, timetable_id: UUID, subject_id: UUID, *, company_id: UUID
) -> list[SittingClassOption]:
    tt = get_timetable(db, timetable_id, company_id=company_id)
    rows = (
        db.query(SchClassSubject)
        .join(SchClass, SchClass.id == SchClassSubject.class_id)
        .filter(
            SchClass.company_id == company_id,
            SchClass.academic_year_id == tt.term.academic_year_id,
            SchClassSubject.subject_id == subject_id,
        )
        .all()
    )
    rows.sort(key=lambda cs: cs.school_class.name.casefold())
    rosters = _Rosters(db, tt.term)
    assessments = _assessments_by_cs(db, tt.term_id, [cs.id for cs in rows])
    rooms = {
        name.casefold(): rid
        for rid, name in db.query(SchRoom.id, SchRoom.name).filter(
            SchRoom.company_id == company_id, SchRoom.is_active.is_(True)
        )
    }
    out = []
    for cs in rows:
        cls = cs.school_class
        found = assessments.get(cs.id, [])
        default = _default_assessment(found, tt.assessment_type_id)
        home = " ".join(cls.room.split()).casefold() if cls.room else None
        out.append(
            SittingClassOption(
                class_id=cls.id,
                class_name=cls.name,
                grade_level=cls.grade_level.name if cls.grade_level else None,
                class_subject_id=cs.id,
                is_elective=is_elective(cs),
                students=len(rosters.ids(cs)),
                home_room_id=rooms.get(home) if home else None,
                assessments=[
                    ClassAssessmentOption(
                        id=a.id, name=a.name, type=Ref(id=a.type.id, name=a.type.name)
                    )
                    for a in found
                ],
                default_assessment_id=default.id if default else None,
            )
        )
    return out


# ── Saving a sitting ──────────────────────────────────────────────────────────


class _Problems:
    def __init__(self) -> None:
        self.fields: dict[str, str] = {}
        self.messages: list[str] = []

    def add(self, field: str, message: str, where: str | None = None) -> None:
        self.fields.setdefault(field, message)
        line = f"{where}: {message}" if where else message
        if line not in self.messages:
            self.messages.append(line)

    def raise_any(self) -> None:
        if self.fields:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"message": " ".join(self.messages), "fields": self.fields},
            )


def _describe(s: ExmSitting) -> str:
    """ "Mathematics Paper 2, Mon 7 Apr 2026, 08:30–10:00: Primary 4A
    (Hall), Primary 4B (Hall); invigilators Ama Mensah (Hall)"."""
    classes = ", ".join(
        f"{c.school_class.name} ({c.room.name})" if c.room else c.school_class.name
        for c in sorted(s.classes, key=lambda c: c.school_class.name.casefold())
    )
    inv = ", ".join(
        f"{i.teacher.name} ({i.room.name})" if i.room else i.teacher.name
        for i in sorted(s.invigilators, key=lambda i: i.teacher.name.casefold())
    )
    text = f"{s.label}, {when(s)}: {classes}"
    return f"{text}; invigilators {inv}" if inv else text


def _others(
    db: Session, company_id: UUID, data: SittingIn, exclude_id: UUID | None
) -> list[ExmSitting]:
    query = db.query(ExmSitting).filter(
        ExmSitting.company_id == company_id,
        ExmSitting.date == data.date,
        ExmSitting.start_time < data.end_time,
        ExmSitting.end_time > data.start_time,
    )
    if exclude_id is not None:
        query = query.filter(ExmSitting.id != exclude_id)
    return query.all()


def _check_sitting(
    db: Session,
    tt: ExmTimetable,
    data: SittingIn,
    *,
    company_id: UUID,
    existing: ExmSitting | None,
) -> dict:
    p = _Problems()
    term = tt.term

    subject = (
        db.query(SchSubject)
        .filter(SchSubject.company_id == company_id, SchSubject.id == data.subject_id)
        .first()
    )
    if subject is None:
        p.add("subject_id", "Subject not found.")
        p.raise_any()

    # When
    if data.date < tt.start_date or data.date > tt.end_date:
        p.add(
            "date",
            f"Date must be within the timetable's dates ({fmt_day(tt.start_date)} "
            f"to {fmt_day(tt.end_date)}).",
        )
    elif data.date.weekday() not in set(school_days(db, company_id)):
        p.add("date", f"{data.date:%A} is not a school day.")
    else:
        closed = closure_on(db, company_id, data.date)
        if closed is not None:
            p.add(
                "date", f"The school is closed on {fmt_day(data.date)} ({closed.name})."
            )

    # Classes
    class_ids = [c.class_id for c in data.classes]
    classes = {
        c.id: c
        for c in db.query(SchClass).filter(
            SchClass.company_id == company_id, SchClass.id.in_(class_ids)
        )
    }
    css = {
        cs.class_id: cs
        for cs in db.query(SchClassSubject).filter(
            SchClassSubject.class_id.in_(class_ids),
            SchClassSubject.subject_id == data.subject_id,
        )
    }
    assessment_ids = {c.assessment_id for c in data.classes if c.assessment_id}
    assessments = {
        a.id: a
        for a in db.query(ExmAssessment).filter(
            ExmAssessment.company_id == company_id,
            ExmAssessment.id.in_(assessment_ids),
        )
    }
    room_ids = {c.room_id for c in data.classes if c.room_id} | {
        i.room_id for i in data.invigilators if i.room_id
    }
    rooms = {
        r.id: r
        for r in db.query(SchRoom).filter(
            SchRoom.company_id == company_id, SchRoom.id.in_(room_ids)
        )
    }
    had_rooms = set()
    had_teachers = set()
    if existing is not None:
        had_rooms = {c.room_id for c in existing.classes} | {
            i.room_id for i in existing.invigilators
        }
        had_teachers = {i.teacher_id for i in existing.invigilators}

    seen_classes: set[UUID] = set()
    lines = []
    for i, line in enumerate(data.classes):
        cls = classes.get(line.class_id)
        key = f"classes.{i}"
        if cls is None:
            p.add(f"{key}.class_id", "Class not found.")
            continue
        where = cls.name
        if line.class_id in seen_classes:
            p.add(f"{key}.class_id", "This class is listed twice.", where)
            continue
        seen_classes.add(line.class_id)
        if cls.academic_year_id != term.academic_year_id:
            p.add(
                f"{key}.class_id",
                f"{cls.name} is not a class of {term.academic_year.name}.",
                where,
            )
            continue
        cs = css.get(cls.id)
        if cs is None:
            p.add(f"{key}.class_id", f"{cls.name} is not taught {subject.name}.", where)
            continue
        assessment = None
        if line.assessment_id is not None:
            assessment = assessments.get(line.assessment_id)
            if assessment is None:
                p.add(f"{key}.assessment_id", "Assessment not found.", where)
            elif assessment.class_subject_id != cs.id or assessment.term_id != term.id:
                p.add(
                    f"{key}.assessment_id",
                    f"{assessment.name} is not a {term.name} assessment of "
                    f"{cls.name} {subject.name}.",
                    where,
                )
        room = None
        if line.room_id is not None:
            room = rooms.get(line.room_id)
            if room is None:
                p.add(f"{key}.room_id", "Room not found.", where)
            elif not room.is_active and room.id not in had_rooms:
                p.add(f"{key}.room_id", f"{room.name} is inactive.", where)
        lines.append(
            {"cls": cls, "cs": cs, "assessment": assessment, "room": room, "i": i}
        )

    used_rooms = {line["room"].id for line in lines if line["room"] is not None}
    teachers = {
        t.id: t
        for t in db.query(SchTeacher).filter(
            SchTeacher.company_id == company_id,
            SchTeacher.id.in_([i.teacher_id for i in data.invigilators]),
        )
    }
    seen_teachers: set[UUID] = set()
    watchers = []
    for i, inv in enumerate(data.invigilators):
        key = f"invigilators.{i}"
        teacher = teachers.get(inv.teacher_id)
        if teacher is None:
            p.add(f"{key}.teacher_id", "Teacher not found.")
            continue
        where = teacher.name
        if teacher.id in seen_teachers:
            p.add(f"{key}.teacher_id", "This teacher is listed twice.", where)
            continue
        seen_teachers.add(teacher.id)
        if not teacher.is_active and teacher.id not in had_teachers:
            p.add(f"{key}.teacher_id", f"{teacher.name} is inactive.", where)
        room = None
        if inv.room_id is not None:
            room = rooms.get(inv.room_id)
            if room is None:
                p.add(f"{key}.room_id", "Room not found.", where)
            elif room.id not in used_rooms:
                p.add(
                    f"{key}.room_id",
                    f"No class of this sitting writes in {room.name}.",
                    where,
                )
        watchers.append({"teacher": teacher, "room": room, "i": i})

    # Clashes with other sittings at the same time
    others = _others(db, company_id, data, existing.id if existing else None)
    if others and lines:
        rosters = _Rosters(db, term)
        for line in lines:
            cls, cs, i = line["cls"], line["cs"], line["i"]
            for other in others:
                for oc in other.classes:
                    if oc.class_id != cls.id:
                        continue
                    if is_elective(cs) and is_elective(oc.class_subject):
                        both = set(rosters.ids(cs)) & set(rosters.ids(oc.class_subject))
                        if not both:
                            continue
                        names = rosters.names(both, cls.id)
                        listed = _names(names[:3])
                        more = f" and {len(names) - 3} more" if len(names) > 3 else ""
                        p.add(
                            f"classes.{i}.class_id",
                            f"{listed}{more} also take {other.label}, "
                            f"written {hm(other.start_time)}–{hm(other.end_time)}.",
                            cls.name,
                        )
                    else:
                        p.add(
                            f"classes.{i}.class_id",
                            f"{cls.name} writes {other.label} then "
                            f"({hm(other.start_time)}–{hm(other.end_time)}).",
                            cls.name,
                        )
            room = line["room"]
            if room is not None:
                for other in others:
                    if any(oc.room_id == room.id for oc in other.classes):
                        p.add(
                            f"classes.{i}.room_id",
                            f"{room.name} is used for {other.label} then "
                            f"({hm(other.start_time)}–{hm(other.end_time)}).",
                            cls.name,
                        )
                        break
    if others:
        for w in watchers:
            teacher = w["teacher"]
            for other in others:
                if any(oi.teacher_id == teacher.id for oi in other.invigilators):
                    p.add(
                        f"invigilators.{w['i']}.teacher_id",
                        f"{teacher.name} invigilates {other.label} then "
                        f"({hm(other.start_time)}–{hm(other.end_time)}).",
                        teacher.name,
                    )
                    break

    p.raise_any()
    return {"subject": subject, "lines": lines, "watchers": watchers}


def _linked_assessment_ids(db: Session, sitting_ids: list[UUID]) -> set[UUID]:
    if not sitting_ids:
        return set()
    return {
        aid
        for (aid,) in db.query(ExmSittingClass.assessment_id).filter(
            ExmSittingClass.sitting_id.in_(sitting_ids),
            ExmSittingClass.assessment_id.isnot(None),
        )
    }


def sync_assessment_dates(db: Session, assessment_ids: set[UUID]) -> None:
    """A linked assessment's date is its earliest sitting's. One whose class
    has published reports for the term keeps its date. Flushes."""
    if not assessment_ids:
        return
    firsts = dict(
        db.query(ExmSittingClass.assessment_id, func.min(ExmSitting.date))
        .join(ExmSitting, ExmSitting.id == ExmSittingClass.sitting_id)
        .filter(ExmSittingClass.assessment_id.in_(assessment_ids))
        .group_by(ExmSittingClass.assessment_id)
        .all()
    )
    for a in db.query(ExmAssessment).filter(ExmAssessment.id.in_(assessment_ids)):
        first = firsts.get(a.id)
        if first is None or a.date == first:
            continue
        if published_set(db, a.class_id, a.term_id) is not None:
            continue
        a.date = first
    safe_flush(db)


def _mark_changed(db: Session, tt: ExmTimetable, sitting_ids: list[UUID]) -> None:
    """A published timetable's changed sittings leave the calendars until
    it is published again."""
    if tt.status == S.published:
        _drop_events(db, sitting_ids)
        tt.needs_publish = True


def save_sitting(
    db: Session,
    timetable_id: UUID,
    data: SittingIn,
    *,
    company_id: UUID,
    caller: Caller,
    sitting_id: UUID | None = None,
) -> SittingOut:
    tt = get_timetable(db, timetable_id, company_id=company_id)
    existing = None
    if sitting_id is not None:
        existing = (
            db.query(ExmSitting)
            .filter(
                ExmSitting.id == sitting_id,
                ExmSitting.timetable_id == tt.id,
                ExmSitting.company_id == company_id,
            )
            .first()
        )
        if existing is None:
            raise HTTPException(status_code=404, detail="Sitting not found.")
    checked = _check_sitting(db, tt, data, company_id=company_id, existing=existing)
    before = _describe(existing) if existing is not None else None
    old_assessments = (
        _linked_assessment_ids(db, [existing.id]) if existing is not None else set()
    )

    found = _assessments_by_cs(
        db, tt.term_id, [line["cs"].id for line in checked["lines"]]
    )
    if existing is None:
        sitting = ExmSitting(company_id=company_id, timetable_id=tt.id)
        db.add(sitting)
    else:
        sitting = existing
        for c in list(sitting.classes):
            sitting.classes.remove(c)
        for i in list(sitting.invigilators):
            sitting.invigilators.remove(i)
        safe_flush(db)
    sitting.subject_id = data.subject_id
    sitting.paper = normalize_name(data.paper)
    sitting.date = data.date
    sitting.start_time = data.start_time
    sitting.end_time = data.end_time
    sitting.notes = data.notes
    for line in checked["lines"]:
        assessment = line["assessment"] or _default_assessment(
            found.get(line["cs"].id, []), tt.assessment_type_id
        )
        sitting.classes.append(
            ExmSittingClass(
                company_id=company_id,
                class_id=line["cls"].id,
                class_subject_id=line["cs"].id,
                assessment_id=assessment.id if assessment else None,
                room_id=line["room"].id if line["room"] else None,
            )
        )
    for w in checked["watchers"]:
        sitting.invigilators.append(
            ExmSittingInvigilator(
                company_id=company_id,
                teacher_id=w["teacher"].id,
                room_id=w["room"].id if w["room"] else None,
            )
        )
    safe_flush(db)
    db.refresh(sitting)
    _mark_changed(db, tt, [sitting.id])
    sync_assessment_dates(
        db, old_assessments | _linked_assessment_ids(db, [sitting.id])
    )
    after = _describe(sitting)
    if before is None:
        body = f"Sitting added: {after}."
    elif before != after:
        body = f"Sitting changed: {before} → {after}."
    else:
        body = f"Sitting saved: {after}."
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=tt.id,
        company_id=company_id,
        actor_id=caller.user_id,
        body=body,
    )
    db.refresh(sitting)
    return sitting_views(db, tt, [sitting])[0]


def delete_sitting(
    db: Session,
    timetable_id: UUID,
    sitting_id: UUID,
    *,
    company_id: UUID,
    caller: Caller,
) -> None:
    tt = get_timetable(db, timetable_id, company_id=company_id)
    sitting = (
        db.query(ExmSitting)
        .filter(
            ExmSitting.id == sitting_id,
            ExmSitting.timetable_id == tt.id,
            ExmSitting.company_id == company_id,
        )
        .first()
    )
    if sitting is None:
        raise HTTPException(status_code=404, detail="Sitting not found.")
    described = _describe(sitting)
    linked = _linked_assessment_ids(db, [sitting.id])
    _mark_changed(db, tt, [sitting.id])
    db.delete(sitting)
    safe_flush(db)
    sync_assessment_dates(db, linked)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=tt.id,
        company_id=company_id,
        actor_id=caller.user_id,
        body=f"Sitting removed: {described}.",
    )


# ── Creating missing assessments ──────────────────────────────────────────────


def create_missing_assessments(
    db: Session, timetable_id: UUID, *, company_id: UUID, caller: Caller
) -> AssessmentsCreated:
    """Each class line with no assessment is linked to its class subject's
    one assessment of the timetable's type, or one is made (named after the
    type, out of 100, dated its first sitting). A class with published
    reports for the term, or with several assessments of the type, is
    skipped and named."""
    tt = get_timetable(db, timetable_id, company_id=company_id)
    kind = tt.assessment_type
    if kind is None:
        raise field_error(
            "assessment_type_id",
            "Set the timetable's assessment type first: new assessments are "
            "made of that type.",
        )
    missing: dict[UUID, list[ExmSittingClass]] = {}
    for s in tt.sittings:
        for c in s.classes:
            if c.assessment_id is None:
                missing.setdefault(c.class_subject_id, []).append(c)
    found = _assessments_by_cs(db, tt.term_id, list(missing))
    created = linked = 0
    skipped: list[str] = []
    new_ids: list[UUID] = []
    for cs_id, lines in missing.items():
        cs = lines[0].class_subject
        cls = lines[0].school_class
        name = f"{cls.name} {cs.subject.name}"
        of_type = [a for a in found.get(cs_id, []) if a.type_id == kind.id]
        if len(of_type) > 1:
            skipped.append(
                f"{name}: has {len(of_type)} {kind.name} assessments; pick one."
            )
            continue
        if of_type:
            target = of_type[0]
        else:
            if published_set(db, cls.id, tt.term_id) is not None:
                skipped.append(f"{name}: the term's reports are published.")
                continue
            if any(
                a.name.casefold() == kind.name.casefold() for a in found.get(cs_id, [])
            ):
                skipped.append(
                    f"{name}: an assessment named {kind.name} of another type exists."
                )
                continue
            target = ExmAssessment(
                company_id=company_id,
                class_id=cls.id,
                class_subject_id=cs_id,
                term_id=tt.term_id,
                type_id=kind.id,
                name=kind.name,
                max_marks=DEFAULT_MAX_MARKS,
                date=min(line.sitting.date for line in lines),
            )
            db.add(target)
            safe_flush(db)
            created += 1
            new_ids.append(target.id)
        for line in lines:
            line.assessment_id = target.id
            linked += 1
    safe_flush(db)
    sync_assessment_dates(db, _linked_assessment_ids(db, [s.id for s in tt.sittings]))
    safe_commit(db)
    for aid in new_ids:
        post_note(
            db,
            res_model=ASSESSMENT_MODEL,
            res_id=aid,
            company_id=company_id,
            actor_id=caller.user_id,
            body=f"Created from the exam timetable {tt.name}.",
        )
    if created or linked:
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=tt.id,
            company_id=company_id,
            actor_id=caller.user_id,
            body=(
                f"Assessments: {_plural(created, 'created', 'created')} new, "
                f"{_plural(linked, 'class line')} linked."
            ),
        )
    return AssessmentsCreated(created=created, linked=linked, skipped=skipped)


# ── Publishing ────────────────────────────────────────────────────────────────


def _drop_events(db: Session, sitting_ids: list[UUID]) -> int:
    """Delete the calendar events of these sittings. Attendees and alarms go
    with them (``ON DELETE CASCADE``)."""
    if not sitting_ids:
        return 0
    return (
        db.query(CalendarEvent)
        .filter(
            CalendarEvent.res_model == EVENT_MODEL,
            CalendarEvent.res_id.in_(sitting_ids),
        )
        .delete(synchronize_session=False)
    )


def _drop_orphan_events(db: Session, company_id: UUID) -> None:
    """Events of sittings that no longer exist."""
    db.query(CalendarEvent).filter(
        CalendarEvent.company_id == company_id,
        CalendarEvent.res_model == EVENT_MODEL,
        or_(
            CalendarEvent.res_id.is_(None),
            ~CalendarEvent.res_id.in_(select(ExmSitting.id)),
        ),
    ).delete(synchronize_session=False)


def _event_description(view: SittingOut, tt: ExmTimetable) -> str:
    lines = [f"{tt.name}, {tt.term.name}."]
    for room in view.rooms:
        seats = f" of {room.room.seats}" if room.room.seats else ""
        who = f"; {', '.join(room.invigilators)}" if room.invigilators else ""
        lines.append(
            f"{room.room.name}: {', '.join(room.classes)} "
            f"({room.students}{seats} students){who}."
        )
    roomless = [c.school_class.name for c in view.classes if c.room is None]
    if roomless:
        lines.append(f"No room yet: {', '.join(roomless)}.")
    return "\n".join(lines)


def publish(
    db: Session,
    timetable_id: UUID,
    data: PublishIn,
    *,
    company_id: UUID,
    caller: Caller,
) -> PublishResult:
    tt = get_timetable(db, timetable_id, company_id=company_id)
    sittings = list(tt.sittings)
    if not sittings:
        raise conflict(f"{tt.name} has no sittings yet. Add them before publishing.")
    if data.announce and not portal_on(db, company_id):
        raise field_error(
            "announce", "The Portal isn't on, so families can't be told here."
        )
    zone = company_zone(db, company_id)

    def at(day: date, moment: time) -> datetime:
        return datetime.combine(day, moment, tzinfo=zone).astimezone(UTC)

    _drop_events(db, [s.id for s in sittings])
    _drop_orphan_events(db, company_id)
    views = {v.id: v for v in sitting_views(db, tt, sittings)}
    skipped: dict[str, str] = {}
    events = 0
    watchers: set[UUID] = set()
    for s in sittings:
        users = []
        for inv in s.invigilators:
            user_id = _user_id(inv.teacher)
            if user_id is None:
                skipped.setdefault(inv.teacher.name, "Has no user account.")
                continue
            if user_id not in users:
                users.append(user_id)
        if not users:
            continue
        view = views[s.id]
        rooms = ", ".join(r.room.name for r in view.rooms)
        classes = ", ".join(c.school_class.name for c in view.classes)
        event_id = uuid.uuid4()
        db.add(
            CalendarEvent(
                id=event_id,
                company_id=company_id,
                owner_id=caller.user_id,
                title=f"Invigilation: {s.label} — {classes}"[:255],
                description=_event_description(view, tt),
                location=rooms[:255] or None,
                start_at=at(s.date, s.start_time),
                end_at=at(s.date, s.end_time),
                all_day=False,
                timezone=zone.key,
                allow_overtime=True,
                res_model=EVENT_MODEL,
                res_id=s.id,
            )
        )
        for user_id in users:
            db.add(
                CalendarAttendee(
                    company_id=company_id,
                    event_id=event_id,
                    user_id=user_id,
                    status=AttendeeStatus.accepted,
                    is_organizer=user_id == caller.user_id,
                )
            )
            watchers.add(user_id)
        events += 1
    first = tt.status != S.published
    tt.status = S.published
    tt.published_at = datetime.now(UTC)
    tt.published_by_id = caller.user_id
    tt.needs_publish = False
    safe_commit(db)

    words = (
        f"{'Published' if first else 'Published again'}: "
        f"{_plural(len(sittings), 'sitting')}, {_plural(events, 'calendar event')} "
        f"for {_plural(len(watchers), 'invigilator')}."
    )
    if skipped:
        words += (
            " Not on a calendar: "
            + "; ".join(
                f"{name} ({why.rstrip('.').lower()})" for name, why in skipped.items()
            )
            + "."
        )
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=tt.id,
        company_id=company_id,
        actor_id=caller.user_id,
        body=words,
    )

    announcement_id = None
    announcement_note = None
    if data.announce:
        class_ids = sorted({c.class_id for s in sittings for c in s.classes}, key=str)
        announcement_id, announcement_note = _ANNOUNCERS[0](
            db,
            Announcement(
                company_id=company_id,
                actor_id=caller.user_id,
                class_ids=class_ids,
                title=data.title or tt.name,
                message=data.message or "",
            ),
        )
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=tt.id,
            company_id=company_id,
            actor_id=caller.user_id,
            body=announcement_note,
        )
    db.refresh(tt)
    return PublishResult(
        timetable=timetable_out(db, tt, caller),
        sittings=len(sittings),
        events_created=events,
        invigilators=len(watchers),
        skipped=[PublishSkip(teacher=k, reason=v) for k, v in skipped.items()],
        announcement_id=announcement_id,
        announcement_note=announcement_note,
    )


def _draft_tail(db: Session, company_id: UUID, removed: int) -> str:
    """' Taken off the portal; 3 calendar events removed.', naming only what
    happened."""
    done = []
    if portal_on(db, company_id):
        done.append("taken off the portal")
    if removed:
        done.append(f"{_plural(removed, 'calendar event')} removed")
    if not done:
        return ""
    text = "; ".join(done)
    return f" {text[0].upper()}{text[1:]}."


def to_draft(
    db: Session,
    timetable_id: UUID,
    reason: str,
    *,
    company_id: UUID,
    caller: Caller,
) -> TimetableOut:
    tt = get_timetable(db, timetable_id, company_id=company_id)
    if tt.status != S.published:
        raise conflict(f"{tt.name} is already a draft.")
    removed = _drop_events(db, [s.id for s in tt.sittings])
    tt.status = S.draft
    tt.needs_publish = False
    safe_commit(db)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=tt.id,
        company_id=company_id,
        actor_id=caller.user_id,
        body=f"Back to draft: {reason}{_draft_tail(db, company_id, removed)}",
    )
    db.refresh(tt)
    return timetable_out(db, tt, caller)


# ── For families ──────────────────────────────────────────────────────────────


def family_timetables(
    db: Session, *, company_id: UUID, student_id: UUID, class_ids: list[UUID]
) -> list[ExmTimetable]:
    """Published timetables with a sitting for one of ``class_ids``."""
    if not class_ids:
        return []
    return (
        db.query(ExmTimetable)
        .join(ExmSitting, ExmSitting.timetable_id == ExmTimetable.id)
        .join(ExmSittingClass, ExmSittingClass.sitting_id == ExmSitting.id)
        .filter(
            ExmTimetable.company_id == company_id,
            ExmTimetable.status == S.published,
            ExmSittingClass.class_id.in_(class_ids),
        )
        .distinct()
        .order_by(ExmTimetable.start_date, ExmTimetable.id)
        .all()
    )


def family_sittings(
    db: Session, tt: ExmTimetable, *, student_id: UUID, class_ids: list[UUID]
) -> list[tuple[ExmSitting, ExmSittingClass]]:
    """The student's sittings in ``tt``: their class's, electives only when
    they take the subject."""
    out = []
    taken: dict[UUID, bool] = {}
    for s in tt.sittings:
        for c in s.classes:
            if c.class_id not in class_ids:
                continue
            cs = c.class_subject
            if is_elective(cs):
                if cs.id not in taken:
                    taken[cs.id] = student_id in elective_takers(db, [cs.id])[cs.id]
                if not taken[cs.id]:
                    continue
            out.append((s, c))
    return out


def status_label(value: TimetableStatus) -> str:
    return STATUS_LABELS[value]
