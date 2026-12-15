"""Turning an offered application into a School student.

Everything goes through School's own services, so the student gets the same
number, checks and audit entries as one admitted in School, and the person
enrolling needs no School group of their own.

School's services commit as they go (each writes its audit entry). So the
order here is: check everything that can be checked, create the student and
at once mark the application enrolled, then add guardians and documents one
by one, reporting any that could not be added instead of failing: the
student exists by then, and the rest can be finished on their record.
"""

import hashlib
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.v1.attachments.models import Attachment
from api.v1.partners.models import Partner
from api.v1.school.models import GuardianRelationship, SchStudent
from api.v1.school.schemas import GuardianLinkCreate, NewGuardianContact, StudentCreate
from api.v1.school.services import guardians as school_guardians
from api.v1.school.services import students as school_students
from api.v1.school.services.common import post_note as school_note
from api.v1.school.services.enrollments import check_can_enroll, load_class
from core.db import safe_commit, safe_flush
from core.validators import field_error

from ..models import AdmApplication, ApplicationStatus
from ..schemas import Enrol, EnrolResult, Ref
from .applications import (
    application_out,
    conflict,
    fmt_date,
    get_application,
    note,
    now,
    open_document,
)

STUDENT_RES_MODEL = "sch_students"


def _digits(value: str | None) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


def find_contact(db: Session, company_id: UUID, guardian: dict) -> Partner | None:
    """A contact the guardian already is: the same email, or else the same
    phone number (digits only, so spacing does not matter). A sibling's
    guardian is found this way and shared instead of entered twice."""
    base = db.query(Partner).filter(
        Partner.company_id == company_id, Partner.is_active.is_(True)
    )
    email = (guardian.get("email") or "").lower()
    if email:
        found = (
            base.filter(func.lower(Partner.email) == email)
            .order_by(Partner.created_at)
            .first()
        )
        if found is not None:
            return found
    digits = _digits(guardian.get("phone"))
    if len(digits) >= 7:
        strip = lambda col: func.regexp_replace(func.coalesce(col, ""), r"\D", "", "g")  # noqa: E731
        return (
            base.filter(
                or_(strip(Partner.phone) == digits, strip(Partner.mobile) == digits)
            )
            .order_by(Partner.created_at)
            .first()
        )
    return None


def _message(exc: Exception) -> str:
    if isinstance(exc, HTTPException):
        detail = exc.detail
        if isinstance(detail, dict):
            fields = detail.get("fields") or {}
            return next(iter(fields.values()), None) or str(detail.get("message", ""))
        return str(detail)
    if isinstance(exc, ValidationError):
        return exc.errors()[0].get("msg", "not valid")
    return str(exc)


def _link_guardians(
    db: Session, student_id: UUID, row: AdmApplication, *, actor_id: UUID
) -> list[str]:
    done: list[str] = []
    for i, guardian in enumerate(row.guardians or []):
        name = guardian.get("name") or "Guardian"
        try:
            relationship = GuardianRelationship(
                guardian.get("relationship") or "guardian"
            )
            existing = find_contact(db, row.company_id, guardian)
            if existing is not None:
                link = GuardianLinkCreate(
                    partner_id=existing.id,
                    relationship_type=relationship,
                    is_primary=i == 0,
                )
            else:
                link = GuardianLinkCreate(
                    contact=NewGuardianContact(
                        name=name,
                        phone=guardian.get("phone"),
                        email=guardian.get("email"),
                        address_line1=guardian.get("address") or row.address,
                        city=row.city,
                        job_position=guardian.get("occupation"),
                    ),
                    relationship_type=relationship,
                    is_primary=i == 0,
                )
            school_guardians.add_guardian(
                db, student_id, link, company_id=row.company_id, actor_id=actor_id
            )
            done.append(
                f"{existing.name} (already a contact)"
                if existing
                else f"{name} (new contact)"
            )
        except (HTTPException, ValidationError) as exc:
            db.rollback()
            done.append(f"{name} could not be added: {_message(exc)}")
    return done


def _move_documents(
    db: Session, student: SchStudent, row: AdmApplication, *, actor_id: UUID
) -> int:
    """The application's files become the student's attachments: the same
    stored bytes under a new row, so nothing is copied or lost."""
    moved: list[str] = []
    for doc in list(row.documents):
        try:
            stream = open_document(doc)
            try:
                checksum = hashlib.sha256(stream.read()).hexdigest()
            finally:
                stream.close()
        except HTTPException:
            # The file is gone from storage: leave the row where staff can
            # see it rather than attach something that can't be opened.
            continue
        db.add(
            Attachment(
                company_id=row.company_id,
                res_model=STUDENT_RES_MODEL,
                res_id=student.id,
                res_name=student.full_name,
                file_name=f"{doc.label} - {doc.file_name}"[:255],
                mime_type=doc.mime_type,
                size_bytes=doc.size_bytes,
                storage_backend=doc.storage_backend,
                storage_key=doc.storage_key,
                checksum_sha256=checksum,
                uploaded_by_id=actor_id,
            )
        )
        moved.append(doc.label)
        row.documents.remove(doc)
    if not moved:
        return 0
    safe_flush(db)
    school_note(
        db,
        res_model=STUDENT_RES_MODEL,
        res_id=student.id,
        company_id=row.company_id,
        actor_id=actor_id,
        body=f"Attached from application {row.reference}: {', '.join(moved)}.",
    )
    return len(moved)


def enrol(
    db: Session,
    application_id: UUID,
    data: Enrol,
    *,
    company_id: UUID,
    actor_id: UUID,
) -> EnrolResult:
    from .notices import tell_family

    row = get_application(db, application_id, company_id)
    if row.status == ApplicationStatus.enrolled or row.student_id is not None:
        raise conflict("This application has already been enrolled.")
    if row.status != ApplicationStatus.offered:
        raise conflict(
            "Only an application with an offer can be enrolled. Offer a place first."
        )
    target = None
    if data.class_id is not None:
        target = load_class(db, data.class_id, company_id=company_id, field="class_id")
        check_can_enroll(db, target, adding=1, field="class_id")
        if target.grade_level_id != row.grade_level_id:
            raise field_error(
                "class_id",
                f"{target.name} is not a {row.grade_level.name} class. Choose a "
                f"{row.grade_level.name} class, or change the application's grade "
                "level first.",
            )
    try:
        student_in = StudentCreate(
            student_number=data.student_number,
            first_name=row.first_name,
            middle_name=row.middle_name,
            last_name=row.last_name,
            gender=row.gender,
            date_of_birth=row.date_of_birth,
            admission_date=data.admission_date,
            address=row.address,
            city=row.city,
            previous_school=row.previous_school,
            medical_notes=row.medical_notes,
            class_id=data.class_id,
        )
    except ValidationError as exc:
        error = exc.errors()[0]
        # A whole-form rule names its field on the error it raised.
        cause = (error.get("ctx") or {}).get("error")
        loc = error.get("loc") or ()
        field = getattr(cause, "field", None) or (str(loc[-1]) if loc else "")
        known = {"student_number", "admission_date", "class_id"}
        message = _message(exc).removeprefix("Value error, ")
        raise field_error(
            field if field in known else "student_number", message
        ) from exc

    created = school_students.create_student(
        db, student_in, company_id=company_id, actor_id=actor_id
    )
    # The student exists from here on: tie the application to it before
    # anything else can go wrong.
    student = db.get(SchStudent, created.id)
    row.student_id = student.id
    row.status = ApplicationStatus.enrolled
    row.status_changed_at = now()
    safe_commit(db)

    guardians = _link_guardians(db, student.id, row, actor_id=actor_id)
    db.refresh(row)
    student = db.get(SchStudent, created.id)
    moved = _move_documents(db, student, row, actor_id=actor_id)

    body = (
        f"Enrolled as student {student.student_number} ({student.full_name}), "
        f"admitted {fmt_date(student.admission_date)}."
    )
    if target is not None:
        body += f" Class: {target.name} ({target.academic_year.name})."
    if guardians:
        body += " Guardians: " + "; ".join(guardians) + "."
    if moved:
        body += f" {moved} document{'' if moved == 1 else 's'} moved to the student."
    note(db, row, actor_id, body)
    school_note(
        db,
        res_model=STUDENT_RES_MODEL,
        res_id=student.id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Admitted from application {row.reference}.",
    )
    db.refresh(row)
    if tell_family(db, row):
        note(db, row, None, f"The family was emailed at {row.contact_email}.")
        db.refresh(row)
    return EnrolResult(
        application=application_out(db, row),
        student=Ref(id=student.id, name=student.full_name),
        student_number=student.student_number,
        class_name=target.name if target is not None else None,
        guardians=guardians,
        documents_moved=moved,
    )
