"""Generating a term's timetable (Phase 14).

A School Manager picks classes and options; ``check`` lists what stops a run
(a class with more lessons than periods, a teacher with more lessons than
free periods, ...) and what is only worth knowing. ``start`` saves a run
(``sch_timetable_runs``, one a term) and hands it to Celery
(``app.tasks.school.generate_timetable`` on queue ``timetable``), whose body
is ``execute``: it reads the term into a :class:`timetable_solver.Problem`,
solves it and stores the proposal and its report. ``accept`` saves every
chosen class's grid through the editor's own checks; ``discard`` drops it.

What a run keeps:
- pinned lessons of the chosen classes, where they are;
- every lesson of the classes not chosen, which keep their teachers and
  rooms busy.
What it replaces: the chosen classes' other lessons in the term.

A run's ``fingerprint`` hashes what it was made from (the term's lessons, the
chosen classes' subjects and rooms, teachers' times and whether they are
active, school days and periods), so a proposal made from a timetable that
has since changed is refused on accept.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.users.models import User
from core.config import config
from core.db import safe_commit, safe_flush
from core.validators import company_today, field_error, name_key, normalize_name

from ..models import (
    SchClass,
    SchClassSubject,
    SchPeriod,
    SchTeacher,
    SchTeacherUnavailable,
    SchTerm,
    SchTimetableRun,
    SchTimetableSlot,
    TimetableRunStatus,
)
from ..schemas import (
    AcceptResult,
    GenerateCheck,
    GenerateClass,
    GenerateOptions,
    GenerateProblem,
    Ref,
    RunReport,
    TimetableCopyItem,
    TimetableRunResponse,
    TimetableSlotIn,
    TimetableSlotResponse,
)
from .common import WEEKDAY_LABELS, get_or_404, post_note, school_days
from .timetable import (
    RES_MODEL,
    _cell,
    _term_out,
    check_grid_rows,
    drop_slot_events,
    place_rows,
    term_published,
)

_log = logging.getLogger(__name__)

#: A run still queued after this long was never picked up (no worker).
QUEUED_TOO_LONG = timedelta(minutes=10)
#: A run still running this long past its time limit has died.
RUNNING_GRACE = timedelta(minutes=5)
#: Tests lower this to keep runs short; None = the run's own limit.
SECONDS_CAP: float | None = None

_SOFT = ("doubles", "spread", "even_days", "teacher_gaps", "class_gaps")


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


# ── Reading the term ─────────────────────────────────────────────────────────


@dataclass
class _Lesson:
    """A class subject whose lessons the generator places."""

    cs: SchClassSubject
    cls: SchClass
    room: str | None
    count: int
    pinned: list[tuple[int, int]]


@dataclass
class _Term:
    term: SchTerm
    days: list[int]
    #: Teaching periods in order (active, not breaks).
    periods: list[SchPeriod]
    index: dict[UUID, int]
    adjacent: set[int]
    classes: list[SchClass]
    lessons: list[_Lesson] = field(default_factory=list)
    class_busy: dict[UUID, set] = field(default_factory=lambda: defaultdict(set))
    teacher_busy: dict[UUID, set] = field(default_factory=lambda: defaultdict(set))
    room_busy: dict[str, set] = field(default_factory=lambda: defaultdict(set))
    unavailable: dict[UUID, set] = field(default_factory=lambda: defaultdict(set))
    teachers: dict[UUID, SchTeacher] = field(default_factory=dict)
    #: Pinned lessons of chosen classes, kept as they are.
    pinned_slots: list[SchTimetableSlot] = field(default_factory=list)
    #: Class subjects with no periods per week (left out) and pinned lessons
    #: in a time their teacher can't teach: for the warnings.
    no_periods: list[SchClassSubject] = field(default_factory=list)
    pinned_off: list[SchTimetableSlot] = field(default_factory=list)
    over_pinned: list[tuple[SchClassSubject, int]] = field(default_factory=list)

    @property
    def cells(self) -> int:
        return len(self.days) * len(self.periods)


def _teaching_periods(db: Session, company_id: UUID):
    """The teaching periods in order, and the indexes ``i`` where ``i`` and
    ``i + 1`` are back to back (no break between them)."""
    rows = (
        db.query(SchPeriod)
        .filter(SchPeriod.company_id == company_id, SchPeriod.is_active.is_(True))
        .order_by(SchPeriod.sequence)
        .all()
    )
    teaching: list[SchPeriod] = []
    adjacent: set[int] = set()
    after_break = False
    for p in rows:
        if p.is_break:
            after_break = True
            continue
        if teaching and not after_break:
            adjacent.add(len(teaching) - 1)
        teaching.append(p)
        after_break = False
    return teaching, adjacent


def _chosen_classes(
    db: Session, term: SchTerm, class_ids: list[UUID] | None, *, company_id: UUID
) -> list[SchClass]:
    query = db.query(SchClass).filter(
        SchClass.company_id == company_id,
        SchClass.academic_year_id == term.academic_year_id,
    )
    if class_ids is not None:
        wanted = set(class_ids)
        query = query.filter(SchClass.id.in_(wanted))
    classes = query.order_by(func.lower(SchClass.name), SchClass.id).all()
    if class_ids is not None and len(classes) != len(set(class_ids)):
        raise field_error("class_ids", f"Pick classes of {term.academic_year.name}.")
    return classes


def _read(
    db: Session, term: SchTerm, classes: list[SchClass], *, company_id: UUID
) -> _Term:
    periods, adjacent = _teaching_periods(db, company_id)
    data = _Term(
        term=term,
        days=school_days(db, company_id),
        periods=periods,
        index={p.id: i for i, p in enumerate(periods)},
        adjacent=adjacent,
        classes=classes,
    )
    chosen = {c.id for c in classes}
    day_set = set(data.days)

    def cell(slot: SchTimetableSlot):
        i = data.index.get(slot.period_id)
        if i is None or slot.weekday not in day_set:
            return None
        return (slot.weekday, i)

    pinned_by_cs: dict[UUID, list] = defaultdict(list)
    for slot in db.query(SchTimetableSlot).filter(
        SchTimetableSlot.company_id == company_id,
        SchTimetableSlot.term_id == term.id,
    ):
        mine = slot.class_id in chosen
        if mine and not slot.pinned:
            continue  # replaced
        c = cell(slot)
        if mine:
            data.pinned_slots.append(slot)
            if c is not None:
                data.class_busy[slot.class_id].add(c)
                pinned_by_cs[slot.class_subject_id].append(c)
        if c is None:
            continue
        if slot.teacher_id is not None:
            data.teacher_busy[slot.teacher_id].add(c)
        if slot.room:
            data.room_busy[name_key(slot.room)].add(c)

    for cls in classes:
        subjects = sorted(
            cls.subjects, key=lambda r: (not r.subject.is_core, r.subject.name.lower())
        )
        for cs in subjects:
            pinned = pinned_by_cs.get(cs.id, [])
            if cs.periods_per_week is None:
                if not pinned:
                    data.no_periods.append(cs)
                continue
            if len(pinned) > cs.periods_per_week:
                data.over_pinned.append((cs, len(pinned)))
            count = max(cs.periods_per_week - len(pinned), 0)
            if count == 0 and not pinned:
                continue
            room = normalize_name(cs.room or cls.room) or None
            data.lessons.append(
                _Lesson(cs=cs, cls=cls, room=room, count=count, pinned=pinned)
            )

    teacher_ids = {lesson.cs.teacher_id for lesson in data.lessons} | {
        s.teacher_id for s in data.pinned_slots
    }
    teacher_ids.discard(None)
    data.teachers = {
        t.id: t
        for t in db.query(SchTeacher).filter(
            SchTeacher.company_id == company_id, SchTeacher.id.in_(teacher_ids)
        )
    }
    for row in db.query(SchTeacherUnavailable).filter(
        SchTeacherUnavailable.teacher_id.in_(teacher_ids)
    ):
        i = data.index.get(row.period_id)
        if i is not None and row.weekday in day_set:
            data.unavailable[row.teacher_id].add((row.weekday, i))
    for slot in data.pinned_slots:
        c = cell(slot)
        if c is not None and c in data.unavailable.get(slot.teacher_id, set()):
            data.pinned_off.append(slot)
    return data


def _fingerprint(db: Session, term: SchTerm, classes: list[SchClass]) -> str:
    """A hash of everything a proposal depends on."""
    company_id = term.company_id
    lines: list[str] = []
    for s in db.query(SchTimetableSlot).filter(SchTimetableSlot.term_id == term.id):
        lines.append(
            f"slot {s.id} {s.class_id} {s.weekday} {s.period_id} "
            f"{s.class_subject_id} {s.teacher_id} {name_key(s.room or '')} {s.pinned}"
        )
    teacher_ids = set()
    for cls in classes:
        lines.append(f"class {cls.id} {name_key(cls.room or '')}")
        for cs in cls.subjects:
            teacher_ids.add(cs.teacher_id)
            lines.append(
                f"cs {cs.id} {cs.teacher_id} {cs.periods_per_week} "
                f"{cs.double_periods} {name_key(cs.room or '')}"
            )
    for t in db.query(SchTeacher).filter(SchTeacher.company_id == company_id):
        lines.append(f"teacher {t.id} {t.is_active}")
    for u in db.query(SchTeacherUnavailable).filter(
        SchTeacherUnavailable.company_id == company_id
    ):
        lines.append(f"off {u.teacher_id} {u.weekday} {u.period_id}")
    for p in db.query(SchPeriod).filter(SchPeriod.company_id == company_id):
        lines.append(f"period {p.id} {p.sequence} {p.is_active} {p.is_break}")
    lines.append(f"days {school_days(db, company_id)}")
    digest = hashlib.sha256("\n".join(sorted(lines)).encode())
    return digest.hexdigest()


# ── Checking before a run ────────────────────────────────────────────────────


def _term_open(db: Session, term: SchTerm, *, company_id: UUID) -> None:
    if term.end_date < company_today(db, company_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{term.name} of {term.academic_year.name} has ended.",
        )


def _problems(data: _Term, max_per_day: int) -> tuple[list, list]:
    problems: list[GenerateProblem] = []
    warnings: list[GenerateProblem] = []
    if not data.days:
        problems.append(GenerateProblem(message="The school has no school days."))
    if not data.periods:
        problems.append(
            GenerateProblem(message="There are no teaching periods. Add them first.")
        )
    if problems:
        return problems, warnings
    if not any(lesson.count for lesson in data.lessons):
        problems.append(
            GenerateProblem(
                message="Nothing to place: no subject of these classes has periods "
                "per week left to place."
            )
        )

    cells = data.cells
    by_class: dict[UUID, int] = defaultdict(int)
    by_teacher: dict[UUID, int] = defaultdict(int)
    by_room: dict[str, int] = defaultdict(int)
    room_names: dict[str, str] = {}
    room_classes: dict[str, set] = defaultdict(set)
    days = len(data.days)
    for lesson in data.lessons:
        cs, cls = lesson.cs, lesson.cls
        by_class[cls.id] += lesson.count
        if cs.teacher_id is not None:
            by_teacher[cs.teacher_id] += lesson.count
            teacher = data.teachers.get(cs.teacher_id)
            if teacher is not None and not teacher.is_active:
                problems.append(
                    GenerateProblem(
                        message=f"{teacher.name} teaches {cs.subject.name} in "
                        f"{cls.name} but is inactive. Choose another teacher on "
                        "the class's subjects.",
                        class_id=cls.id,
                        teacher_id=teacher.id,
                    )
                )
        elif lesson.count:
            warnings.append(
                GenerateProblem(
                    message=f"{cs.subject.name} in {cls.name} has no teacher: its "
                    "lessons are placed without one.",
                    blocking=False,
                    class_id=cls.id,
                )
            )
        if lesson.room:
            key = name_key(lesson.room)
            by_room[key] += lesson.count
            room_names.setdefault(key, lesson.room)
            room_classes[key].add(cls.id)
        total = lesson.count + len(lesson.pinned)
        if total > max_per_day * days:
            problems.append(
                GenerateProblem(
                    message=f"{cs.subject.name} in {cls.name} needs "
                    f"{_plural(total, 'period')} a week, but at most {max_per_day} "
                    f"a day gives {max_per_day * days}. Raise the daily limit.",
                    class_id=cls.id,
                )
            )

    for cls in data.classes:
        need = by_class.get(cls.id, 0)
        free = cells - len(data.class_busy.get(cls.id, set()))
        if need > free:
            pinned = len(data.class_busy.get(cls.id, set()))
            extra = f" ({pinned} of them pinned)" if pinned else ""
            problems.append(
                GenerateProblem(
                    message=f"{cls.name} needs {need + pinned} lessons a week but has "
                    f"{_plural(cells, 'period')}{extra}.",
                    class_id=cls.id,
                )
            )
    for teacher_id, need in by_teacher.items():
        busy = data.teacher_busy.get(teacher_id, set())
        off = data.unavailable.get(teacher_id, set()) - busy
        free = cells - len(busy) - len(off)
        if need > free:
            teacher = data.teachers.get(teacher_id)
            name = teacher.name if teacher else "A teacher"
            why = []
            if busy:
                why.append(f"{_plural(len(busy), 'lesson')} already placed")
            if off:
                why.append(f"{_plural(len(off), 'period')} they can't teach")
            problems.append(
                GenerateProblem(
                    message=f"{name} has {_plural(need, 'lesson')} to place but only "
                    f"{_plural(free, 'free period')}"
                    + (f" ({', '.join(why)})" if why else "")
                    + ".",
                    teacher_id=teacher_id,
                )
            )
    short_classes = {p.class_id for p in problems if p.class_id}
    for key, need in by_room.items():
        free = cells - len(data.room_busy.get(key, set()))
        # A room only one class uses is that class's problem, said above.
        if len(room_classes[key]) == 1 and room_classes[key] <= short_classes:
            continue
        if need > free:
            problems.append(
                GenerateProblem(
                    message=f"{room_names[key]} is asked for {_plural(need, 'lesson')} "
                    f"but has only {_plural(free, 'free period')} in the week."
                )
            )

    for cs in data.no_periods:
        warnings.append(
            GenerateProblem(
                message=f"{cs.subject.name} in {cs.school_class.name} has no periods "
                "per week: it is left out.",
                blocking=False,
                class_id=cs.class_id,
            )
        )
    for cs, n in data.over_pinned:
        warnings.append(
            GenerateProblem(
                message=f"{cs.subject.name} in {cs.school_class.name} has "
                f"{_plural(n, 'pinned lesson')}, more than its {cs.periods_per_week} "
                "periods a week: no more are placed.",
                blocking=False,
                class_id=cs.class_id,
            )
        )
    for slot in data.pinned_off:
        warnings.append(
            GenerateProblem(
                message=f"{_cell(slot.weekday, slot.period)}, {slot.school_class.name}: "
                f"{slot.teacher.name} can't teach then, but the lesson is pinned.",
                blocking=False,
                class_id=slot.class_id,
                teacher_id=slot.teacher_id,
            )
        )
    return problems, warnings


def check(
    db: Session,
    term_id: UUID,
    *,
    class_ids: list[UUID] | None,
    max_per_day: int,
    company_id: UUID,
) -> GenerateCheck:
    term = get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
    year_classes = _chosen_classes(db, term, None, company_id=company_id)
    classes = (
        year_classes
        if class_ids is None
        else _chosen_classes(db, term, class_ids, company_id=company_id)
    )
    data = _read(db, term, classes, company_id=company_id)
    problems, warnings = _problems(data, max_per_day)
    if term.end_date < company_today(db, company_id):
        problems.insert(
            0,
            GenerateProblem(
                message=f"{term.name} of {term.academic_year.name} has ended."
            ),
        )
    if not classes:
        problems.insert(0, GenerateProblem(message="Pick at least one class."))

    # Every class of the year, for the picker, with its own figures.
    everyone = (
        data
        if class_ids is None
        else _read(db, term, year_classes, company_id=company_id)
    )
    need: dict[UUID, int] = defaultdict(int)
    for lesson in everyone.lessons:
        need[lesson.cls.id] += lesson.count + len(lesson.pinned)
    placed = dict(
        db.query(SchTimetableSlot.class_id, func.count(SchTimetableSlot.id))
        .filter(SchTimetableSlot.term_id == term.id)
        .group_by(SchTimetableSlot.class_id)
        .all()
    )
    return GenerateCheck(
        term=_term_out(term),
        classes=[
            GenerateClass(
                id=c.id,
                name=c.name,
                lessons=need.get(c.id, 0),
                pinned=len(everyone.class_busy.get(c.id, set())),
                periods=everyone.cells,
                placed=placed.get(c.id, 0),
            )
            for c in year_classes
        ],
        problems=problems,
        warnings=warnings,
        periods_per_day=len(data.periods),
        school_days=data.days,
    )


# ── Runs ─────────────────────────────────────────────────────────────────────


def _run(db: Session, term_id: UUID, *, company_id: UUID) -> SchTimetableRun | None:
    return (
        db.query(SchTimetableRun)
        .filter(
            SchTimetableRun.company_id == company_id,
            SchTimetableRun.term_id == term_id,
        )
        .first()
    )


def _settle(db: Session, run: SchTimetableRun) -> None:
    """A run nothing will finish any more is marked failed."""
    now = datetime.now(UTC)
    message = None
    if run.status == TimetableRunStatus.queued and run.created_at:
        if now - run.created_at > QUEUED_TOO_LONG:
            message = (
                "The generator never started. Check that the timetable worker is "
                "running, then generate again."
            )
    elif run.status == TimetableRunStatus.running and run.started_at:
        limit = timedelta(seconds=int(run.options.get("time_limit", 60)))
        if now - run.started_at > limit + RUNNING_GRACE:
            message = "The generator stopped before it finished. Generate again."
    if message:
        run.status = TimetableRunStatus.failed
        run.error = message
        run.finished_at = now
        safe_commit(db)


def _slot_view(
    *,
    key: str,
    cls: SchClass,
    term_id: UUID,
    weekday: int,
    period: SchPeriod,
    cs: SchClassSubject,
    teacher: SchTeacher | None,
    room: str | None,
    pinned: bool,
    unavailable: bool,
) -> TimetableSlotResponse:
    return TimetableSlotResponse(
        id=uuid.uuid5(uuid.NAMESPACE_OID, key),
        class_id=cls.id,
        class_name=cls.name,
        term_id=term_id,
        weekday=weekday,
        weekday_label=WEEKDAY_LABELS[weekday],
        period_id=period.id,
        period_name=period.name,
        period_sequence=period.sequence,
        start_time=period.start_time,
        end_time=period.end_time,
        class_subject_id=cs.id,
        subject_id=cs.subject_id,
        subject_name=cs.subject.name,
        subject_code=cs.subject.code,
        teacher_id=teacher.id if teacher else None,
        teacher_name=teacher.name if teacher else None,
        room=room,
        pinned=pinned,
        teacher_unavailable=unavailable,
    )


def _proposal_slots(
    db: Session, run: SchTimetableRun, *, company_id: UUID
) -> list[TimetableSlotResponse]:
    """The proposal as lessons on the grid: the chosen classes' pinned
    lessons and the placed ones."""
    lessons = run.proposal or []
    classes = {
        c.id: c for c in db.query(SchClass).filter(SchClass.id.in_(run.class_ids or []))
    }
    cs_ids = {UUID(r["class_subject_id"]) for r in lessons}
    subjects = {
        cs.id: cs
        for cs in db.query(SchClassSubject).filter(SchClassSubject.id.in_(cs_ids))
    }
    periods = {
        p.id: p for p in db.query(SchPeriod).filter(SchPeriod.company_id == company_id)
    }
    teacher_ids = {UUID(r["teacher_id"]) for r in lessons if r.get("teacher_id")}
    teachers = {
        t.id: t for t in db.query(SchTeacher).filter(SchTeacher.id.in_(teacher_ids))
    }
    pinned = (
        db.query(SchTimetableSlot)
        .filter(
            SchTimetableSlot.term_id == run.term_id,
            SchTimetableSlot.class_id.in_(list(classes)),
            SchTimetableSlot.pinned.is_(True),
        )
        .all()
    )
    off = {
        (u.teacher_id, u.weekday, u.period_id)
        for u in db.query(SchTeacherUnavailable).filter(
            SchTeacherUnavailable.teacher_id.in_(
                teacher_ids | {s.teacher_id for s in pinned if s.teacher_id}
            )
        )
    }
    out: list[TimetableSlotResponse] = []
    for s in pinned:
        out.append(
            _slot_view(
                key=f"pinned:{s.id}",
                cls=s.school_class,
                term_id=run.term_id,
                weekday=s.weekday,
                period=s.period,
                cs=s.class_subject,
                teacher=s.teacher,
                room=s.room,
                pinned=True,
                unavailable=(s.teacher_id, s.weekday, s.period_id) in off,
            )
        )
    for r in lessons:
        cls = classes.get(UUID(r["class_id"]))
        cs = subjects.get(UUID(r["class_subject_id"]))
        period = periods.get(UUID(r["period_id"]))
        if cls is None or cs is None or period is None:
            continue  # gone since: the proposal is stale anyway
        teacher_id = UUID(r["teacher_id"]) if r.get("teacher_id") else None
        out.append(
            _slot_view(
                key=f"{run.id}:{cls.id}:{r['weekday']}:{period.id}",
                cls=cls,
                term_id=run.term_id,
                weekday=r["weekday"],
                period=period,
                cs=cs,
                teacher=teachers.get(teacher_id) if teacher_id else None,
                room=r.get("room"),
                pinned=False,
                unavailable=(teacher_id, r["weekday"], period.id) in off,
            )
        )
    out.sort(
        key=lambda s: (s.weekday, s.period_sequence, s.class_name.lower(), str(s.id))
    )
    return out


def _user_ref(user: User | None) -> Ref | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    name = profile.full_name if profile is not None and profile.full_name else None
    return Ref(id=user.id, name=name or user.email)


def run_response(
    db: Session, run: SchTimetableRun, *, company_id: UUID
) -> TimetableRunResponse:
    classes = (
        db.query(SchClass)
        .filter(SchClass.id.in_(run.class_ids or []))
        .order_by(func.lower(SchClass.name))
        .all()
    )
    user = db.get(User, run.requested_by_id) if run.requested_by_id else None
    report = dict(run.report or {})
    conflicts = report.pop("conflicts", [])
    done = run.status == TimetableRunStatus.done
    term = db.get(SchTerm, run.term_id)
    return TimetableRunResponse(
        id=run.id,
        term_id=run.term_id,
        status=run.status.value,
        classes=[Ref(id=c.id, name=c.name) for c in classes],
        options=run.options or {},
        requested_by=_user_ref(user),
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        error=run.error,
        conflicts=conflicts,
        report=RunReport(**report) if done and report else None,
        slots=_proposal_slots(db, run, company_id=company_id) if done else [],
        school_days=school_days(db, company_id),
        stale=done and _fingerprint(db, term, classes) != run.fingerprint,
    )


def get_run(
    db: Session, term_id: UUID, *, company_id: UUID
) -> TimetableRunResponse | None:
    get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
    run = _run(db, term_id, company_id=company_id)
    if run is None:
        return None
    _settle(db, run)
    return run_response(db, run, company_id=company_id)


def start(
    db: Session,
    term_id: UUID,
    options: GenerateOptions,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> TimetableRunResponse:
    term = get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
    _term_open(db, term, company_id=company_id)
    classes = _chosen_classes(db, term, options.class_ids, company_id=company_id)
    if not classes:
        raise field_error("class_ids", "Pick at least one class.")
    data = _read(db, term, classes, company_id=company_id)
    problems, _ = _problems(data, options.max_per_day)
    if problems:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": " ".join(p.message for p in problems),
                "code": "not_ready",
                "problems": [p.model_dump(mode="json") for p in problems],
            },
        )

    existing = _run(db, term.id, company_id=company_id)
    if existing is not None:
        if not options.replace:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": f"{term.name} already has a generated timetable "
                    "waiting. Accept or discard it, or replace it.",
                    "code": "run_exists",
                },
            )
        db.delete(existing)
        safe_flush(db)

    run = SchTimetableRun(
        company_id=company_id,
        term_id=term.id,
        class_ids=[c.id for c in classes],
        options=options.model_dump(mode="json", exclude={"class_ids", "replace"}),
        status=TimetableRunStatus.queued,
        requested_by_id=actor_id,
        fingerprint=_fingerprint(db, term, classes),
    )
    db.add(run)
    safe_commit(db)
    run_id = run.id

    from app.tasks.school import generate_timetable

    generate_timetable.delay(str(run_id))
    db.expire_all()
    run = db.get(SchTimetableRun, run_id)
    if run is None:  # replaced meanwhile
        raise HTTPException(status.HTTP_409_CONFLICT, "The run was replaced.")
    return run_response(db, run, company_id=company_id)


def execute(db: Session, run_id: UUID) -> None:
    """The Celery task's body: solve a queued run and store what came of it.
    No transaction is held while the solver works."""
    from .timetable_solver import Problem, Task, solve

    run = db.get(SchTimetableRun, run_id)
    if run is None or run.status != TimetableRunStatus.queued:
        return
    started = datetime.now(UTC)
    run.status = TimetableRunStatus.running
    run.started_at = started
    safe_commit(db)

    try:
        term = db.get(SchTerm, run.term_id)
        classes = (
            db.query(SchClass)
            .filter(SchClass.id.in_(run.class_ids))
            .order_by(func.lower(SchClass.name))
            .all()
        )
        options = run.options or {}
        data = _read(db, term, classes, company_id=run.company_id)
        fingerprint = _fingerprint(db, term, classes)
        limit = float(options.get("time_limit", 60))
        if SECONDS_CAP is not None:
            limit = min(limit, SECONDS_CAP)
        rooms = {
            name_key(lesson.room): lesson.room for lesson in data.lessons if lesson.room
        }
        teacher_names = {str(k): t.name for k, t in data.teachers.items()}
        problem = Problem(
            days=data.days,
            periods=[p.name for p in data.periods],
            adjacent=data.adjacent,
            tasks=[
                Task(
                    key=str(lesson.cs.id),
                    class_key=str(lesson.cls.id),
                    teacher_key=str(lesson.cs.teacher_id)
                    if lesson.cs.teacher_id
                    else None,
                    room_key=name_key(lesson.room) if lesson.room else None,
                    count=lesson.count,
                    doubles=lesson.cs.double_periods or 0,
                    pinned=tuple(lesson.pinned),
                    subject=lesson.cs.subject.name,
                    class_name=lesson.cls.name,
                )
                for lesson in data.lessons
            ],
            class_busy={str(k): v for k, v in data.class_busy.items()},
            teacher_busy={str(k): v for k, v in data.teacher_busy.items()},
            room_busy={k: v for k, v in data.room_busy.items() if k in rooms},
            unavailable={str(k): v for k, v in data.unavailable.items()},
            teacher_names=teacher_names,
            class_names={str(c.id): c.name for c in classes},
            day_names={d: WEEKDAY_LABELS[d] for d in data.days},
            max_per_day=int(options.get("max_per_day", 2)),
            importance={k: options.get(k, "normal") for k in _SOFT},
            time_limit=limit,
            workers=config.TIMETABLE_SOLVER_THREADS,
        )
        lessons_by_key = {str(lesson.cs.id): lesson for lesson in data.lessons}
        # Every pinned lesson of the chosen classes stays, including those of
        # subjects with nothing left to place (the solver sees only the rest).
        pinned_kept = len(data.pinned_slots)
        db.rollback()  # hold nothing while the solver works

        solution = solve(problem)

        proposal = None
        report: dict = {}
        error = None
        if solution.status == "solved":
            proposal = []
            for key, d, i in solution.placements:
                lesson = lessons_by_key[key]
                proposal.append(
                    {
                        "class_id": str(lesson.cls.id),
                        "weekday": d,
                        "period_id": str(data.periods[i].id),
                        "class_subject_id": key,
                        "teacher_id": str(lesson.cs.teacher_id)
                        if lesson.cs.teacher_id
                        else None,
                        "room": lesson.room,
                    }
                )
            report = dict(
                solution.report,
                pinned_kept=pinned_kept,
                best_possible=solution.optimal,
            )
        elif solution.status == "infeasible":
            report = {"conflicts": solution.conflicts}
            error = (
                "No timetable fits these rules together."
                if solution.conflicts
                else "No timetable fits the rules."
            )
        else:
            error = (
                f"No timetable was found in {_plural(int(limit), 'second')}. Allow "
                "more time, or ease the rules: fewer pinned lessons, fewer times "
                "teachers can't teach, or a higher daily limit."
            )
    except Exception:
        _log.exception("Timetable run %s failed", run_id)
        db.rollback()
        proposal, report, fingerprint = None, {}, None
        error = "The generator stopped with an error. Generate again."

    db.expire_all()
    run = db.get(SchTimetableRun, run_id)
    if run is None or run.started_at != started:
        return  # discarded or replaced while it ran
    run.status = (
        TimetableRunStatus.done if proposal is not None else TimetableRunStatus.failed
    )
    run.proposal = proposal
    run.report = report
    run.error = error
    if fingerprint:
        run.fingerprint = fingerprint
    run.finished_at = datetime.now(UTC)
    safe_commit(db)


def discard(db: Session, term_id: UUID, *, company_id: UUID) -> None:
    get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
    run = _run(db, term_id, company_id=company_id)
    if run is not None:
        db.delete(run)
    safe_commit(db)


# ── Accepting ────────────────────────────────────────────────────────────────


def _changed(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"message": detail, "code": "timetable_changed"},
    )


def _describe(slot_like) -> str:
    subject, teacher, room = slot_like
    parts = [subject]
    if teacher:
        parts.append(teacher)
    if room:
        parts.append(room)
    return ", ".join(parts)


def accept(
    db: Session,
    term_id: UUID,
    run_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> AcceptResult:
    """Save each chosen class's grid: its pinned lessons stay, its other
    lessons give way to the proposal's. Every line goes through the editor's
    checks; one class refused refuses them all."""
    term = get_or_404(db, SchTerm, term_id, company_id=company_id, label="Term")
    published = term_published(db, company_id=company_id, term_id=term.id)
    run = _run(db, term.id, company_id=company_id)
    if run is None or run.id != run_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "This generated timetable was discarded or replaced.",
                "code": "run_gone",
            },
        )
    if run.status != TimetableRunStatus.done:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only a finished generated timetable can be accepted.",
        )
    _term_open(db, term, company_id=company_id)
    classes = (
        db.query(SchClass)
        .filter(SchClass.company_id == company_id, SchClass.id.in_(run.class_ids))
        .order_by(func.lower(SchClass.name), SchClass.id)
        .all()
    )
    if (
        len(classes) != len(run.class_ids)
        or _fingerprint(db, term, classes) != run.fingerprint
    ):
        raise _changed(
            "The timetable, the classes' subjects or the teachers' times changed "
            "since this was generated. Generate again."
        )

    def snapshot() -> dict[UUID, dict]:
        out: dict[UUID, dict] = defaultdict(dict)
        for s in db.query(SchTimetableSlot).filter(
            SchTimetableSlot.term_id == term.id,
            SchTimetableSlot.class_id.in_([c.id for c in classes]),
        ):
            out[s.class_id][(s.weekday, s.period.sequence, s.period.name)] = (
                s.class_subject.subject.name,
                s.teacher.name if s.teacher else None,
                s.room,
            )
        return out

    before = snapshot()
    replaced = [
        s
        for s in db.query(SchTimetableSlot).filter(
            SchTimetableSlot.term_id == term.id,
            SchTimetableSlot.class_id.in_([c.id for c in classes]),
            SchTimetableSlot.pinned.is_(False),
        )
    ]
    drop_slot_events(db, company_id=company_id, slot_ids=[s.id for s in replaced])
    for s in replaced:
        db.delete(s)
    safe_flush(db)

    by_class: dict[str, list] = defaultdict(list)
    for r in run.proposal or []:
        by_class[r["class_id"]].append(r)
    placed: dict[UUID, int] = {}
    for cls in classes:
        rows = [
            TimetableSlotIn(
                weekday=r["weekday"],
                period_id=UUID(r["period_id"]),
                class_subject_id=UUID(r["class_subject_id"]),
                teacher_id=UUID(r["teacher_id"]) if r.get("teacher_id") else None,
                room=r.get("room"),
                pinned=False,
            )
            for r in by_class.get(str(cls.id), [])
        ]
        if not rows:
            placed[cls.id] = 0
            continue
        grid = check_grid_rows(db, company_id=company_id, cls=cls, term=term, rows=rows)
        if grid.errors:
            db.rollback()
            raise _changed(
                f"{cls.name}: " + " ".join(grid.messages) + " Generate again."
            )
        place_rows(db, company_id=company_id, cls=cls, term=term, grid=grid)
        placed[cls.id] = len(rows)
    db.delete(run)
    safe_flush(db)

    after = snapshot()
    notes: list[tuple[SchClass, str]] = []
    for cls in classes:
        old, new = before.get(cls.id, {}), after.get(cls.id, {})
        lines = []
        for cell in sorted(set(old) | set(new)):
            where = f"{WEEKDAY_LABELS[cell[0]]} {cell[2]}"
            if cell not in new:
                lines.append(f"Removed {where}: {old[cell][0]}")
            elif cell not in old:
                lines.append(f"Added {where}: {_describe(new[cell])}")
            elif old[cell] != new[cell]:
                lines.append(
                    f"{where}: {_describe(old[cell])} → {_describe(new[cell])}"
                )
        if lines:
            notes.append(
                (
                    cls,
                    f"Timetable for {term.name} generated and accepted:\n"
                    + "\n".join(lines),
                )
            )
    if not notes:
        safe_commit(db)
    for cls, body in notes:
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=cls.id,
            company_id=company_id,
            actor_id=actor_id,
            body=body,
        )
    return AcceptResult(
        classes=[
            TimetableCopyItem(class_id=c.id, class_name=c.name, lessons=placed[c.id])
            for c in classes
        ],
        needs_publish=published,
    )
