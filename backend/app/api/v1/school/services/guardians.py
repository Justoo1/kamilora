"""Guardians: the contacts responsible for a student.

A guardian is a ``partners`` contact, so one parent with three children is
one contact linked three times, and the fees app (Phase 5) can invoice them.
A new guardian typed on the student page becomes a contact marked as a
customer, in the school's currency. At most one guardian per student is
primary: the first one called and the one bills go to.
"""

from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.partners.models import Partner, PartnerType
from api.v1.partners.schemas import PartnerCreate
from api.v1.partners.services import create_partner
from core.db import safe_commit
from core.search import ilike_any
from core.validators import field_error

from ..models import SchGuardianLink, SchStudent
from ..schemas import (
    GuardianLinkCreate,
    GuardianLinkUpdate,
    GuardianListItem,
    GuardianSummary,
    Ref,
)
from .common import RELATIONSHIP_LABELS, conflict, get_or_404, get_or_422, post_note
from .students import guardian_summaries

RES_MODEL = SchStudent.__chatter_model__


def _clear_primary(db: Session, student_id: UUID, keep_id: UUID | None) -> None:
    q = db.query(SchGuardianLink).filter(
        SchGuardianLink.student_id == student_id, SchGuardianLink.is_primary.is_(True)
    )
    if keep_id is not None:
        q = q.filter(SchGuardianLink.id != keep_id)
    for link in q.all():
        link.is_primary = False
    db.flush()


def _describe(link: SchGuardianLink) -> str:
    flags = []
    if link.is_primary:
        flags.append("primary")
    if link.is_emergency_contact:
        flags.append("emergency contact")
    extra = f", {', '.join(flags)}" if flags else ""
    return f"{link.partner.name} ({RELATIONSHIP_LABELS[link.relationship_type]}{extra})"


def add_guardian(
    db: Session,
    student_id: UUID,
    data: GuardianLinkCreate,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> list[GuardianSummary]:
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    if data.partner_id is not None:
        partner = get_or_422(
            db,
            Partner,
            data.partner_id,
            company_id=company_id,
            label="Contact",
            field="partner_id",
        )
        if any(link.partner_id == partner.id for link in student.guardian_links):
            raise field_error(
                "partner_id",
                f"{partner.name} is already a guardian of {student.full_name}.",
                409,
            )
    else:
        contact = data.contact
        currency = (
            db.query(Company.default_currency).filter(Company.id == company_id).scalar()
            or "USD"
        )
        partner = create_partner(
            db,
            PartnerCreate(
                partner_type=PartnerType.individual,
                name=contact.name,
                phone=contact.phone,
                mobile=contact.mobile,
                email=contact.email,
                address_line1=contact.address_line1,
                city=contact.city,
                job_position=contact.job_position,
                is_customer=True,
                currency=currency,
            ),
            company_id=company_id,
        )

    # The first guardian is primary whatever the form said: a student always
    # has someone to call and someone to bill.
    is_primary = data.is_primary or not student.guardian_links
    if is_primary:
        _clear_primary(db, student.id, None)
    link = SchGuardianLink(
        company_id=company_id,
        student_id=student.id,
        partner_id=partner.id,
        relationship_type=data.relationship_type,
        is_primary=is_primary,
        is_emergency_contact=data.is_emergency_contact,
    )
    db.add(link)
    db.flush()
    db.refresh(link)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=student.id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Guardian added: {_describe(link)}.",
    )
    db.refresh(student)
    return guardian_summaries(student)


def _get_link(
    db: Session, student_id: UUID, link_id: UUID, company_id: UUID
) -> SchGuardianLink:
    link = (
        db.query(SchGuardianLink)
        .filter(
            SchGuardianLink.id == link_id,
            SchGuardianLink.student_id == student_id,
            SchGuardianLink.company_id == company_id,
        )
        .first()
    )
    if link is None:
        from fastapi import HTTPException

        raise HTTPException(
            status_code=404, detail="Guardian not found on this student."
        )
    return link


def update_guardian(
    db: Session,
    student_id: UUID,
    link_id: UUID,
    data: GuardianLinkUpdate,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> list[GuardianSummary]:
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    link = _get_link(db, student.id, link_id, company_id)
    fields = {
        k: v for k, v in data.model_dump(exclude_unset=True).items() if v is not None
    }
    if fields.get("is_primary") is False and link.is_primary:
        raise field_error(
            "is_primary",
            "Make another guardian primary instead; a student always has a primary guardian.",
        )
    before = _describe(link)
    if fields.get("is_primary"):
        _clear_primary(db, student.id, link.id)
    for key, value in fields.items():
        setattr(link, key, value)
    db.flush()
    after = _describe(link)
    if after != before:
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=student.id,
            company_id=company_id,
            actor_id=actor_id,
            body=f"Guardian changed: {before} → {after}.",
        )
    else:
        safe_commit(db)
    db.refresh(student)
    return guardian_summaries(student)


def remove_guardian(
    db: Session,
    student_id: UUID,
    link_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> list[GuardianSummary]:
    """Unlinks the guardian; the contact itself stays in Contacts."""
    student = get_or_404(
        db, SchStudent, student_id, company_id=company_id, label="Student"
    )
    link = _get_link(db, student.id, link_id, company_id)
    others = [g for g in student.guardian_links if g.id != link.id]
    if link.is_primary and others:
        raise conflict(
            f"{link.partner.name} is the primary guardian. Make another guardian primary first."
        )
    description = _describe(link)
    student.guardian_links.remove(link)
    db.flush()
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=student.id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Guardian removed: {description}.",
    )
    db.refresh(student)
    return guardian_summaries(student)


# ── Guardian register ─────────────────────────────────────────────────────────

GUARDIAN_SORT = {
    "name": func.lower(Partner.name),
    "phone": Partner.phone,
    "email": func.lower(Partner.email),
}


def guardians_query(db: Session, *, company_id: UUID, q: str | None, sort: str | None):
    """Contacts linked to at least one student, one row each."""
    from sqlalchemy import select

    from core.sorting import apply_sort

    linked = select(SchGuardianLink.partner_id).where(
        SchGuardianLink.company_id == company_id
    )
    query = db.query(Partner).filter(
        Partner.company_id == company_id, Partner.id.in_(linked)
    )
    student_match = select(SchGuardianLink.partner_id).join(
        SchStudent, SchStudent.id == SchGuardianLink.student_id
    )
    cond = ilike_any(q, Partner.name, Partner.phone, Partner.mobile, Partner.email)
    student_cond = ilike_any(
        q, SchStudent.first_name, SchStudent.last_name, SchStudent.student_number
    )
    if cond is not None:
        query = query.filter(cond | Partner.id.in_(student_match.where(student_cond)))
    return apply_sort(
        query,
        sort,
        GUARDIAN_SORT,
        default=func.lower(Partner.name),
        tiebreak=Partner.id,
    )


def decorate_guardians(db: Session, rows: list[Partner]) -> list[GuardianListItem]:
    ids = [p.id for p in rows]
    links = (
        db.query(SchGuardianLink)
        .join(SchStudent, SchStudent.id == SchGuardianLink.student_id)
        .filter(SchGuardianLink.partner_id.in_(ids))
        .order_by(func.lower(SchStudent.first_name))
        .all()
        if ids
        else []
    )
    by_partner: dict[UUID, list[Ref]] = {}
    for link in links:
        by_partner.setdefault(link.partner_id, []).append(
            Ref(id=link.student_id, name=link.student.full_name)
        )
    return [
        GuardianListItem(
            partner_id=p.id,
            name=p.name,
            phone=p.phone,
            mobile=p.mobile,
            email=p.email,
            students=by_partner.get(p.id, []),
        )
        for p in rows
    ]
