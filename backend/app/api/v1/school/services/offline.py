"""What a device keeps for working with no connection: read-only School
data, and the inputs Attendance needs to work out a class list for a day.

A device downloads either the classes that are the caller's (class teacher
of, or teaching a subject in) or every class of the current year. Both need
School ``read``, which already shows every student, so the choice is about
size, not rights. The attendance and exams bundles pick their classes with
``offline_classes`` too, so the three always agree.
"""

from datetime import UTC, date, datetime, time
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.hr.models import Employee
from core.validators import company_today, company_zone

from ..models import (
    SchClass,
    SchClassSubject,
    SchClosure,
    SchEnrollment,
    SchPeriod,
    SchStudent,
    SchStudentSubject,
    SchTeacher,
    SchTerm,
    SchTimetableSlot,
)
from .common import current_year, school_days
from .photos import data_uri, thumb_bytes

Scope = Literal["mine", "all"]


class OfflineYear(BaseModel):
    id: UUID
    name: str
    start_date: date
    end_date: date


class OfflineTerm(BaseModel):
    id: UUID
    name: str
    start_date: date
    end_date: date


class OfflineClosure(BaseModel):
    name: str
    start_date: date
    end_date: date


class OfflinePeriod(BaseModel):
    id: UUID
    name: str
    sequence: int
    start_time: time
    end_time: time
    is_break: bool


class OfflineClass(BaseModel):
    id: UUID
    name: str
    grade_level: str | None = None
    class_teacher: str | None = None
    room: str | None = None
    #: The caller is its class teacher or teaches a subject in it.
    mine: bool = False


class OfflineEnrollment(BaseModel):
    class_id: UUID
    student_id: UUID
    enrolled_on: date
    ended_on: date | None = None


class OfflineGuardian(BaseModel):
    name: str
    relationship: str
    is_primary: bool = False
    is_emergency_contact: bool = False
    phone: str | None = None
    mobile: str | None = None
    email: str | None = None


class OfflineStudent(BaseModel):
    id: UUID
    student_number: str
    first_name: str
    last_name: str
    full_name: str
    gender: str | None = None
    date_of_birth: date | None = None
    status: str
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    medical_notes: str | None = None
    #: The 200 px thumbnail as a data URI (``services/photos.py``).
    photo: str | None = None
    guardians: list[OfflineGuardian] = Field(default_factory=list)


class OfflineLesson(BaseModel):
    class_id: UUID
    term_id: UUID
    weekday: int
    period_id: UUID
    subject: str
    teacher: str | None = None
    room: str | None = None
    #: For lesson registers: the class subject, the lesson's teacher (the
    #: slot's, else the class subject's) and whether only the students who
    #: take the subject are on its register.
    class_subject_id: UUID | None = None
    teacher_id: UUID | None = None
    #: The name of `teacher_id`'s teacher (`teacher` is the slot's own only).
    teacher_name: str | None = None
    is_elective: bool = False


class OfflineElective(BaseModel):
    """A student taking an elective class subject (``sch_student_subjects``)."""

    class_subject_id: UUID
    student_id: UUID


class SchoolBundle(BaseModel):
    generated_at: datetime
    #: Today in the company's time zone, and that zone.
    today: date
    time_zone: str
    scope: Scope
    year: OfflineYear | None = None
    terms: list[OfflineTerm] = Field(default_factory=list)
    #: 0 = Monday.
    school_days: list[int] = Field(default_factory=list)
    closures: list[OfflineClosure] = Field(default_factory=list)
    periods: list[OfflinePeriod] = Field(default_factory=list)
    classes: list[OfflineClass] = Field(default_factory=list)
    enrollments: list[OfflineEnrollment] = Field(default_factory=list)
    students: list[OfflineStudent] = Field(default_factory=list)
    timetable: list[OfflineLesson] = Field(default_factory=list)
    electives: list[OfflineElective] = Field(default_factory=list)


def teacher_ids_of(db: Session, company_id: UUID, user_id: UUID | None) -> set[UUID]:
    """The teacher records that are this sign-in's (through its HR employee)."""
    if user_id is None:
        return set()
    return {
        tid
        for (tid,) in db.query(SchTeacher.id)
        .join(Employee, Employee.id == SchTeacher.employee_id)
        .filter(SchTeacher.company_id == company_id, Employee.user_id == user_id)
    }


def _lesson_teacher_name(slot: SchTimetableSlot) -> str | None:
    """The lesson's teacher's name: the slot's, else its class subject's."""
    teacher = slot.teacher
    if teacher is None and slot.class_subject is not None:
        teacher = slot.class_subject.teacher
    return (teacher.name or None) if teacher is not None else None


def own_class_ids(db: Session, company_id: UUID, teacher_ids: set[UUID]) -> set[UUID]:
    if not teacher_ids:
        return set()
    as_class_teacher = db.query(SchClass.id).filter(
        SchClass.company_id == company_id, SchClass.class_teacher_id.in_(teacher_ids)
    )
    as_subject_teacher = db.query(SchClassSubject.class_id).filter(
        SchClassSubject.company_id == company_id,
        SchClassSubject.teacher_id.in_(teacher_ids),
    )
    # A lesson given to another teacher in the timetable makes it theirs too
    # (they take its lesson register).
    as_lesson_teacher = db.query(SchTimetableSlot.class_id).filter(
        SchTimetableSlot.company_id == company_id,
        SchTimetableSlot.teacher_id.in_(teacher_ids),
    )
    return {
        cid for (cid,) in as_class_teacher.union(as_subject_teacher, as_lesson_teacher)
    }


def offline_classes(
    db: Session, company_id: UUID, user_id: UUID | None, scope: Scope
) -> tuple[list[SchClass], set[UUID]]:
    """The current year's classes a device downloads for ``scope``, by name,
    and which of them are the caller's."""
    year = current_year(db, company_id)
    if year is None:
        return [], set()
    own = own_class_ids(db, company_id, teacher_ids_of(db, company_id, user_id))
    query = db.query(SchClass).filter(
        SchClass.company_id == company_id, SchClass.academic_year_id == year.id
    )
    if scope == "mine":
        if not own:
            return [], set()
        query = query.filter(SchClass.id.in_(own))
    classes = query.order_by(func.lower(SchClass.name), SchClass.id).all()
    return classes, own & {c.id for c in classes}


def _guardian(link) -> OfflineGuardian:
    partner = link.partner
    return OfflineGuardian(
        name=partner.name if partner is not None else "",
        relationship=link.relationship_type.value,
        is_primary=bool(link.is_primary),
        is_emergency_contact=bool(link.is_emergency_contact),
        phone=partner.phone if partner is not None else None,
        mobile=partner.mobile if partner is not None else None,
        email=partner.email if partner is not None else None,
    )


def school_bundle(
    db: Session, *, company_id: UUID, user_id: UUID | None, scope: Scope
) -> SchoolBundle:
    bundle = SchoolBundle(
        generated_at=datetime.now(UTC),
        today=company_today(db, company_id),
        time_zone=str(company_zone(db, company_id)),
        scope=scope,
        school_days=school_days(db, company_id),
    )
    year = current_year(db, company_id)
    if year is None:
        return bundle
    bundle.year = OfflineYear(
        id=year.id, name=year.name, start_date=year.start_date, end_date=year.end_date
    )
    terms = (
        db.query(SchTerm)
        .filter(SchTerm.academic_year_id == year.id)
        .order_by(SchTerm.start_date)
        .all()
    )
    bundle.terms = [
        OfflineTerm(id=t.id, name=t.name, start_date=t.start_date, end_date=t.end_date)
        for t in terms
    ]
    bundle.closures = [
        OfflineClosure(name=c.name, start_date=c.start_date, end_date=c.end_date)
        for c in db.query(SchClosure)
        .filter(
            SchClosure.company_id == company_id,
            SchClosure.end_date >= year.start_date,
            SchClosure.start_date <= year.end_date,
        )
        .order_by(SchClosure.start_date)
    ]
    bundle.periods = [
        OfflinePeriod(
            id=p.id,
            name=p.name,
            sequence=p.sequence,
            start_time=p.start_time,
            end_time=p.end_time,
            is_break=bool(p.is_break),
        )
        for p in db.query(SchPeriod)
        .filter(SchPeriod.company_id == company_id, SchPeriod.is_active.is_(True))
        .order_by(SchPeriod.sequence, SchPeriod.start_time)
    ]

    classes, own = offline_classes(db, company_id, user_id, scope)
    if not classes:
        return bundle
    class_ids = [c.id for c in classes]
    bundle.classes = [
        OfflineClass(
            id=c.id,
            name=c.name,
            grade_level=c.grade_level.name if c.grade_level else None,
            class_teacher=(c.class_teacher.name or None) if c.class_teacher else None,
            room=c.room,
            mine=c.id in own,
        )
        for c in classes
    ]
    enrollments = (
        db.query(
            SchEnrollment.class_id,
            SchEnrollment.student_id,
            SchEnrollment.enrolled_on,
            SchEnrollment.ended_on,
        )
        .filter(SchEnrollment.class_id.in_(class_ids))
        .order_by(SchEnrollment.enrolled_on, SchEnrollment.id)
        .all()
    )
    bundle.enrollments = [
        OfflineEnrollment(
            class_id=e.class_id,
            student_id=e.student_id,
            enrolled_on=e.enrolled_on,
            ended_on=e.ended_on,
        )
        for e in enrollments
    ]
    student_ids = {e.student_id for e in enrollments}
    if student_ids:
        students = (
            db.query(SchStudent)
            .filter(SchStudent.company_id == company_id, SchStudent.id.in_(student_ids))
            .order_by(
                func.lower(SchStudent.last_name),
                func.lower(SchStudent.first_name),
                SchStudent.student_number,
            )
            .all()
        )
        thumbs = thumb_bytes(db, [s.id for s in students])
        bundle.students = [
            OfflineStudent(
                id=s.id,
                student_number=s.student_number,
                first_name=s.first_name,
                last_name=s.last_name,
                full_name=s.full_name,
                gender=s.gender.value if s.gender else None,
                date_of_birth=s.date_of_birth,
                status=s.status.value,
                phone=s.phone,
                email=s.email,
                address=", ".join(p for p in (s.address, s.city) if p) or None,
                medical_notes=s.medical_notes,
                photo=data_uri(thumbs.get(s.id)),
                guardians=sorted(
                    (_guardian(link) for link in s.guardian_links),
                    key=lambda g: (not g.is_primary, g.name.lower()),
                ),
            )
            for s in students
        ]
    term_ids = [t.id for t in terms]
    if term_ids:
        slots = (
            db.query(SchTimetableSlot)
            .filter(
                SchTimetableSlot.class_id.in_(class_ids),
                SchTimetableSlot.term_id.in_(term_ids),
            )
            .all()
        )
        bundle.timetable = [
            OfflineLesson(
                class_id=s.class_id,
                term_id=s.term_id,
                weekday=s.weekday,
                period_id=s.period_id,
                subject=(
                    s.class_subject.subject.name
                    if s.class_subject is not None and s.class_subject.subject
                    else ""
                ),
                teacher=(s.teacher.name or None) if s.teacher is not None else None,
                room=s.room,
                class_subject_id=s.class_subject_id,
                teacher_id=(
                    s.teacher_id
                    if s.teacher_id is not None
                    else (s.class_subject.teacher_id if s.class_subject else None)
                ),
                teacher_name=_lesson_teacher_name(s),
                is_elective=bool(
                    s.class_subject is not None
                    and s.class_subject.subject is not None
                    and not s.class_subject.subject.is_core
                ),
            )
            for s in slots
        ]
    bundle.electives = [
        OfflineElective(class_subject_id=cs_id, student_id=sid)
        for cs_id, sid in db.query(
            SchStudentSubject.class_subject_id, SchStudentSubject.student_id
        )
        .join(SchClassSubject, SchClassSubject.id == SchStudentSubject.class_subject_id)
        .filter(SchClassSubject.class_id.in_(class_ids))
        .order_by(SchStudentSubject.class_subject_id, SchStudentSubject.student_id)
    ]
    return bundle
