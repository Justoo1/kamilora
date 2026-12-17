"""Whose children a sign-in may see: the one rule every family route follows.

A guardian (a portal account, or a staff sign-in that is also a parent) sees
the students linked in ``sch_guardian_links`` to an *active* contact whose
``partners.user_id`` is this user. A student account sees itself
(``sch_students.user_id``). Either way only students still at the school
(status active): a child who left shows nothing, and nothing is deleted.

Every family route takes a student id and calls :func:`student_or_404`, so
one family can never open another's child by guessing an id.
"""

from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.partners.models import Partner
from api.v1.school.models import SchGuardianLink, SchStudent, StudentStatus
from api.v1.users.models import PortalKind, User


@dataclass(frozen=True)
class MyStudent:
    student: SchStudent
    #: The caller is this student's primary guardian (the bill-to contact):
    #: only they see fees.
    is_primary: bool
    #: The caller is the student themselves.
    is_self: bool

    @property
    def sees_fees(self) -> bool:
        return self.is_primary and not self.is_self


def my_students(db: Session, user: User) -> list[MyStudent]:
    """The caller's children (or themselves), by surname then first name."""
    if user.company_id is None or not user.active:
        return []
    found: dict[UUID, MyStudent] = {}
    if user.portal_kind == PortalKind.student:
        rows = (
            db.query(SchStudent)
            .filter(
                SchStudent.user_id == user.id,
                SchStudent.company_id == user.company_id,
                SchStudent.status == StudentStatus.active,
            )
            .all()
        )
        for s in rows:
            found[s.id] = MyStudent(student=s, is_primary=False, is_self=True)
    else:
        rows = (
            db.query(SchStudent, SchGuardianLink.is_primary)
            .join(SchGuardianLink, SchGuardianLink.student_id == SchStudent.id)
            .join(Partner, Partner.id == SchGuardianLink.partner_id)
            .filter(
                Partner.user_id == user.id,
                Partner.company_id == user.company_id,
                Partner.is_active.is_(True),
                SchStudent.company_id == user.company_id,
                SchStudent.status == StudentStatus.active,
            )
            .all()
        )
        for s, primary in rows:
            prior = found.get(s.id)
            found[s.id] = MyStudent(
                student=s,
                is_primary=bool(primary) or (prior.is_primary if prior else False),
                is_self=False,
            )
    return sorted(
        found.values(),
        key=lambda m: (
            (m.student.last_name or "").lower(),
            (m.student.first_name or "").lower(),
        ),
    )


def student_or_404(db: Session, user: User, student_id: UUID) -> MyStudent:
    for mine in my_students(db, user):
        if mine.student.id == student_id:
            return mine
    raise HTTPException(status.HTTP_404_NOT_FOUND, "Student not found.")


def fees_or_404(db: Session, user: User, student_id: UUID) -> MyStudent:
    """The student, when the caller sees their fees (primary guardian);
    404 otherwise, the same as a child who isn't theirs."""
    mine = student_or_404(db, user, student_id)
    if not mine.sees_fees:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fees not found.")
    return mine
