"""Helpers every school service uses: tenant-scoped lookups, audit notes,
labels and the "current academic year"."""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.chatter.models import MessageType
from api.v1.chatter.schemas import MessageCreate
from api.v1.chatter.services import post_message

from ..models import (
    EnrollmentStatus,
    GuardianRelationship,
    SchAcademicYear,
    StudentStatus,
)

STUDENT_STATUS_LABELS = {
    StudentStatus.active: "Active",
    StudentStatus.graduated: "Graduated",
    StudentStatus.transferred: "Transferred",
    StudentStatus.withdrawn: "Withdrawn",
}

ENROLLMENT_STATUS_LABELS = {
    EnrollmentStatus.active: "Active",
    EnrollmentStatus.promoted: "Promoted",
    EnrollmentStatus.repeated: "Repeated",
    EnrollmentStatus.moved: "Moved class",
    EnrollmentStatus.left: "Left school",
    EnrollmentStatus.completed: "Completed",
}

RELATIONSHIP_LABELS = {
    GuardianRelationship.father: "Father",
    GuardianRelationship.mother: "Mother",
    GuardianRelationship.guardian: "Guardian",
    GuardianRelationship.grandparent: "Grandparent",
    GuardianRelationship.sibling: "Sibling",
    GuardianRelationship.other: "Other",
}


def get_or_404(db: Session, model, record_id: UUID, *, company_id: UUID, label: str):
    row = (
        db.query(model)
        .filter(model.id == record_id, model.company_id == company_id)
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found."
        )
    return row


def get_or_422(
    db: Session, model, record_id: UUID, *, company_id: UUID, label: str, field: str
):
    """A linked record named in a request body: missing is the caller's input
    error, filed under the field that named it."""
    from core.validators import field_error

    row = (
        db.query(model)
        .filter(model.id == record_id, model.company_id == company_id)
        .first()
    )
    if row is None:
        raise field_error(field, f"{label} not found.")
    return row


def conflict(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def unprocessable(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


def post_note(
    db: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
    actor_id: UUID | None,
    body: str,
) -> None:
    """A system audit entry on a record's thread (undeletable, CB-26).
    ``post_message`` commits, so this also saves the change before it."""
    post_message(
        db,
        res_model=res_model,
        res_id=res_id,
        company_id=company_id,
        author_id=actor_id,
        data=MessageCreate(body=body, is_internal=True, message_type=MessageType.note),
        auto_follow=False,
        is_system=True,
    )


def current_year(db: Session, company_id: UUID) -> SchAcademicYear | None:
    return (
        db.query(SchAcademicYear)
        .filter(
            SchAcademicYear.company_id == company_id,
            SchAcademicYear.is_current.is_(True),
        )
        .first()
    )


def fmt_date(value) -> str:
    return value.isoformat() if value else "—"
