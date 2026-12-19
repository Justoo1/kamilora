"""The registers a device keeps for working with no connection.

Only what is already saved: the registers of the downloaded classes for the
last ``DAYS_BACK`` days. What a register for another day should list is
worked out on the device from School's bundle (enrollment dates, terms,
school days, closures) with the rule in ``common.in_class_on``; the server
checks it again when the register is sent.
"""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from api.v1.school.services.offline import Scope, offline_classes

from ..models import AttendanceMode, AttendanceStatus, AttLessonRegister, AttRegister
from .common import today, user_name
from .lessons import is_elective
from .settings import caller_for, mode_of

DAYS_BACK = 14
#: How far ahead a device may take registers before it has to sync again.
DAYS_AHEAD = 14


class OfflineLine(BaseModel):
    student_id: UUID
    status: AttendanceStatus
    minutes_late: int | None = None
    reason: str | None = None


class OfflineRegister(BaseModel):
    id: UUID
    class_id: UUID
    date: date
    updated_at: datetime | None = None
    notes: str | None = None
    taken_by: str | None = None
    taken_at: datetime | None = None
    lines: list[OfflineLine] = Field(default_factory=list)


class OfflineLessonRegister(BaseModel):
    id: UUID
    class_id: UUID
    date: date
    period_id: UUID
    class_subject_id: UUID
    subject: str
    teacher_id: UUID | None = None
    teacher: str | None = None
    is_elective: bool = False
    updated_at: datetime | None = None
    notes: str | None = None
    taken_by: str | None = None
    taken_at: datetime | None = None
    lines: list[OfflineLine] = Field(default_factory=list)


class AttendanceBundle(BaseModel):
    generated_at: datetime
    today: date
    days_back: int = DAYS_BACK
    days_ahead: int = DAYS_AHEAD
    #: Whether the caller may take a new register, and correct a saved one.
    can_create: bool = False
    can_update: bool = False
    class_ids: list[UUID] = Field(default_factory=list)
    registers: list[OfflineRegister] = Field(default_factory=list)
    #: How the school takes attendance; in "lesson" mode the day register
    #: is worked out on the server and the device takes lesson registers.
    mode: AttendanceMode = AttendanceMode.daily
    #: The caller may take any lesson's register, else only those whose
    #: teacher is one of ``teacher_ids`` (their own teacher records).
    any_lesson: bool = False
    teacher_ids: list[UUID] = Field(default_factory=list)
    lesson_registers: list[OfflineLessonRegister] = Field(default_factory=list)


def attendance_bundle(
    db: Session,
    *,
    company_id: UUID,
    user_id: UUID | None,
    scope: Scope,
    can_create: bool,
    can_update: bool,
) -> AttendanceBundle:
    day = today(db, company_id)
    classes, _ = offline_classes(db, company_id, user_id, scope)
    caller = caller_for(db, company_id, user_id)
    bundle = AttendanceBundle(
        generated_at=datetime.now(UTC),
        today=day,
        can_create=can_create,
        can_update=can_update,
        class_ids=[c.id for c in classes],
        mode=mode_of(db, company_id),
        any_lesson=caller.any_lesson,
        teacher_ids=sorted(caller.teacher_ids, key=str),
    )
    if not classes:
        return bundle
    registers = (
        db.query(AttRegister)
        .filter(
            AttRegister.company_id == company_id,
            AttRegister.class_id.in_(bundle.class_ids),
            AttRegister.date >= day - timedelta(days=DAYS_BACK),
            AttRegister.date <= day,
        )
        .order_by(AttRegister.date, AttRegister.id)
        .all()
    )
    bundle.registers = [
        OfflineRegister(
            id=r.id,
            class_id=r.class_id,
            date=r.date,
            updated_at=r.updated_at,
            notes=r.notes,
            taken_by=user_name(r.taken_by),
            taken_at=r.taken_at,
            lines=[
                OfflineLine(
                    student_id=ln.student_id,
                    status=ln.status,
                    minutes_late=ln.minutes_late,
                    reason=ln.reason,
                )
                for ln in r.lines
            ],
        )
        for r in registers
    ]
    lesson_registers = (
        db.query(AttLessonRegister)
        .filter(
            AttLessonRegister.company_id == company_id,
            AttLessonRegister.class_id.in_(bundle.class_ids),
            AttLessonRegister.date >= day - timedelta(days=DAYS_BACK),
            AttLessonRegister.date <= day,
        )
        .order_by(AttLessonRegister.date, AttLessonRegister.id)
        .all()
    )
    bundle.lesson_registers = [
        OfflineLessonRegister(
            id=r.id,
            class_id=r.class_id,
            date=r.date,
            period_id=r.period_id,
            class_subject_id=r.class_subject_id,
            subject=r.subject_name,
            teacher_id=r.teacher_id,
            teacher=(r.teacher.name or None) if r.teacher is not None else None,
            is_elective=is_elective(r.class_subject),
            updated_at=r.updated_at,
            notes=r.notes,
            taken_by=user_name(r.taken_by),
            taken_at=r.taken_at,
            lines=[
                OfflineLine(
                    student_id=ln.student_id,
                    status=ln.status,
                    minutes_late=ln.minutes_late,
                    reason=ln.reason,
                )
                for ln in r.lines
            ],
        )
        for r in lesson_registers
    ]
    return bundle
