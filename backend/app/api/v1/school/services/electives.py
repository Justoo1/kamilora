"""Electives: which students of a class take each of its elective subjects.

A subject marked core (``SchSubject.is_core``) is taken by the whole class
and has no links. An elective is taken by the students linked to its class
subject (``SchStudentSubject``). Exams reads the links to decide who is on a
subject's score sheet and report. A student who leaves the class keeps their
links, so the terms they spent in it still show the electives they took;
changing a class's electives touches only the students in it now.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.validators import field_error

from ..models import (
    EnrollmentStatus,
    SchClass,
    SchClassSubject,
    SchEnrollment,
    SchStudent,
    SchStudentSubject,
)
from ..schemas import (
    ClassElective,
    ElectiveStudent,
    ElectiveStudentsIn,
    Ref,
    StudentElective,
    StudentElectives,
    StudentElectivesIn,
)
from .common import current_year, get_or_404, post_note


def _ref(obj) -> Ref | None:
    return Ref(id=obj.id, name=obj.name) if obj is not None else None


def _electives(cls: SchClass) -> list[SchClassSubject]:
    return sorted(
        (cs for cs in cls.subjects if not cs.subject.is_core),
        key=lambda cs: cs.subject.name.lower(),
    )


def _active_students(db: Session, class_id: UUID) -> list[SchStudent]:
    return (
        db.query(SchStudent)
        .join(SchEnrollment, SchEnrollment.student_id == SchStudent.id)
        .filter(
            SchEnrollment.class_id == class_id,
            SchEnrollment.status == EnrollmentStatus.active,
        )
        .order_by(func.lower(SchStudent.last_name), func.lower(SchStudent.first_name))
        .all()
    )


def _links(db: Session, cs_ids: list[UUID]) -> dict[UUID, set[UUID]]:
    out: dict[UUID, set[UUID]] = {cid: set() for cid in cs_ids}
    if cs_ids:
        for cid, sid in db.query(
            SchStudentSubject.class_subject_id, SchStudentSubject.student_id
        ).filter(SchStudentSubject.class_subject_id.in_(cs_ids)):
            out[cid].add(sid)
    return out


def class_electives(
    db: Session, class_id: UUID, *, company_id: UUID
) -> list[ClassElective]:
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    electives = _electives(cls)
    students = _active_students(db, cls.id)
    links = _links(db, [cs.id for cs in electives])
    return [
        ClassElective(
            class_subject_id=cs.id,
            subject=_ref(cs.subject),
            teacher=_ref(cs.teacher),
            students=[
                ElectiveStudent(
                    id=s.id, name=s.full_name, student_number=s.student_number
                )
                for s in students
                if s.id in links[cs.id]
            ],
        )
        for cs in electives
    ]


def _elective_of(
    db: Session, cls: SchClass, cs_id: UUID, field: str
) -> SchClassSubject:
    cs = (
        db.query(SchClassSubject)
        .filter(SchClassSubject.id == cs_id, SchClassSubject.class_id == cls.id)
        .first()
    )
    if cs is None:
        raise field_error(field, f"That subject is not taught in {cls.name}.")
    if cs.subject.is_core:
        raise field_error(
            field,
            f"{cs.subject.name} is a core subject: every student in the class takes it.",
        )
    return cs


def set_class_elective(
    db: Session,
    class_id: UUID,
    cs_id: UUID,
    data: ElectiveStudentsIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> list[ClassElective]:
    cls = get_or_404(db, SchClass, class_id, company_id=company_id, label="Class")
    cs = (
        db.query(SchClassSubject)
        .filter(SchClassSubject.id == cs_id, SchClassSubject.company_id == company_id)
        .first()
    )
    if cs is None or cs.class_id != cls.id:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Class subject not found.")
    if cs.subject.is_core:
        raise field_error(
            "student_ids",
            f"{cs.subject.name} is a core subject: every student in the class takes it.",
        )
    students = {s.id: s for s in _active_students(db, cls.id)}
    wanted = list(dict.fromkeys(data.student_ids))
    strangers = [sid for sid in wanted if sid not in students]
    if strangers:
        names = [
            s.full_name
            for s in db.query(SchStudent).filter(
                SchStudent.company_id == company_id, SchStudent.id.in_(strangers)
            )
        ]
        listed = ", ".join(sorted(names)) or "A student"
        raise field_error(
            "student_ids",
            f"{listed} {'is' if len(strangers) == 1 else 'are'} not in {cls.name}.",
        )
    current = {
        link.student_id: link
        for link in db.query(SchStudentSubject).filter(
            SchStudentSubject.class_subject_id == cs.id
        )
    }
    added = [students[sid] for sid in wanted if sid not in current]
    removed = [
        students[sid] for sid in current if sid in students and sid not in set(wanted)
    ]
    for s in added:
        db.add(
            SchStudentSubject(
                company_id=company_id, student_id=s.id, class_subject_id=cs.id
            )
        )
    for s in removed:
        db.delete(current[s.id])
    if not added and not removed:
        safe_commit(db)
        return class_electives(db, cls.id, company_id=company_id)
    safe_flush(db)
    parts = []
    if added:
        parts.append("added " + ", ".join(s.full_name for s in added))
    if removed:
        parts.append("removed " + ", ".join(s.full_name for s in removed))
    post_note(
        db,
        res_model=SchClass.__chatter_model__,
        res_id=cls.id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"{cs.subject.name} elective: {'; '.join(parts)}.",
    )
    return class_electives(db, cls.id, company_id=company_id)


def _current_class(db: Session, student: SchStudent) -> SchClass | None:
    """The class of the student's active enrollment: the current year's if
    there is one, else the latest."""
    year = current_year(db, student.company_id)
    q = db.query(SchEnrollment).filter(
        SchEnrollment.student_id == student.id,
        SchEnrollment.status == EnrollmentStatus.active,
    )
    if year is not None:
        found = q.filter(SchEnrollment.academic_year_id == year.id).first()
        if found is not None:
            return found.school_class
    latest = q.order_by(SchEnrollment.enrolled_on.desc()).first()
    return latest.school_class if latest else None


def student_electives(
    db: Session, student_id: UUID, *, company_id: UUID
) -> StudentElectives:
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    cls = _current_class(db, student)
    if cls is None:
        return StudentElectives(electives=[])
    electives = _electives(cls)
    links = _links(db, [cs.id for cs in electives])
    return StudentElectives(
        school_class=_ref(cls),
        academic_year=_ref(cls.academic_year),
        electives=[
            StudentElective(
                class_subject_id=cs.id,
                subject=_ref(cs.subject),
                teacher=_ref(cs.teacher),
                taken=student.id in links[cs.id],
            )
            for cs in electives
        ],
    )


def set_student_electives(
    db: Session,
    student_id: UUID,
    data: StudentElectivesIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> StudentElectives:
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    cls = _current_class(db, student)
    if cls is None:
        raise field_error(
            "class_subject_ids",
            f"{student.full_name} is not in a class, so has no electives to choose.",
        )
    wanted: list[SchClassSubject] = []
    for i, cs_id in enumerate(dict.fromkeys(data.class_subject_ids)):
        wanted.append(_elective_of(db, cls, cs_id, f"class_subject_ids.{i}"))
    electives = _electives(cls)
    links = {
        link.class_subject_id: link
        for link in db.query(SchStudentSubject).filter(
            SchStudentSubject.student_id == student.id,
            SchStudentSubject.class_subject_id.in_(
                [cs.id for cs in electives] or [None]
            ),
        )
    }
    wanted_ids = {cs.id for cs in wanted}
    added = [cs for cs in wanted if cs.id not in links]
    removed = [cs for cs in electives if cs.id in links and cs.id not in wanted_ids]
    for cs in added:
        db.add(
            SchStudentSubject(
                company_id=company_id, student_id=student.id, class_subject_id=cs.id
            )
        )
    for cs in removed:
        db.delete(links[cs.id])
    if added or removed:
        safe_flush(db)
        parts = []
        if added:
            parts.append("added " + ", ".join(cs.subject.name for cs in added))
        if removed:
            parts.append("removed " + ", ".join(cs.subject.name for cs in removed))
        post_note(
            db,
            res_model=SchStudent.__chatter_model__,
            res_id=student.id,
            company_id=company_id,
            actor_id=actor_id,
            body=f"Electives in {cls.name}: {'; '.join(parts)}.",
        )
    else:
        safe_commit(db)
    return student_electives(db, student.id, company_id=company_id)
