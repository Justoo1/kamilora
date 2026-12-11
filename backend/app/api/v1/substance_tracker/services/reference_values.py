"""This module's own pick lists.

Substance Tracker configures itself. The legacy module declared eighteen of
these as separate Odoo models, then abandoned the per-register split and shared
six — leaving twelve orphaned classes and a ``backup.csv`` of access rules for
models that no longer existed. One table, keyed by ``(domain, code)``.

Study Radar has a table of the same shape for study classification. They are
separate on purpose: an app that cannot configure its own units is not
separable from the one that can.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import ReferenceDomain, SubstanceReferenceValue
from ..schemas import ReferenceValueCreate, ReferenceValueUpdate
from ._scope import get_or_404, scoped


def list_values(
    db: Session,
    *,
    company_id: UUID,
    domain: ReferenceDomain | str | None = None,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[SubstanceReferenceValue]:
    query = scoped(db, SubstanceReferenceValue, company_id)
    if domain is not None:
        query = query.filter(
            SubstanceReferenceValue.domain
            == (domain.value if isinstance(domain, ReferenceDomain) else domain)
        )
    if not include_inactive:
        query = query.filter(SubstanceReferenceValue.is_active.is_(True))
    if q:
        query = query.filter(SubstanceReferenceValue.label.ilike(f"%{q.strip()}%"))
    return query.order_by(
        SubstanceReferenceValue.domain,
        SubstanceReferenceValue.sequence,
        SubstanceReferenceValue.label,
    ).all()


def get_value(
    db: Session, value_id: UUID, *, company_id: UUID
) -> SubstanceReferenceValue:
    return get_or_404(
        db, SubstanceReferenceValue, value_id, company_id, label="Reference value"
    )


def resolve_by_code(
    db: Session, *, company_id: UUID, domain: ReferenceDomain, code: str
) -> SubstanceReferenceValue | None:
    """Look a value up the way business logic does — by domain and code."""
    return (
        scoped(db, SubstanceReferenceValue, company_id)
        .filter(
            SubstanceReferenceValue.domain == domain.value,
            SubstanceReferenceValue.code == code,
        )
        .first()
    )


def assert_in_domain(
    db: Session,
    *,
    company_id: UUID,
    value_id: UUID | None,
    domain: ReferenceDomain,
    label: str,
) -> None:
    """Keep a pick-list field pointing at its own list.

    The cost of collapsing eighteen tables into one is that nothing stops a
    storage condition being used as a container; this is where that is paid.
    """
    if value_id is None:
        return
    value = get_or_404(db, SubstanceReferenceValue, value_id, company_id, label=label)
    if value.domain != domain.value:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "substance.reference_wrong_domain",
                "message": (
                    f"{label} must reference a '{domain.value}' value, "
                    f"got '{value.domain}'"
                ),
            },
        )


def create_value(
    db: Session, data: ReferenceValueCreate, *, company_id: UUID
) -> SubstanceReferenceValue:
    record = SubstanceReferenceValue(
        company_id=company_id,
        domain=data.domain.value,
        code=data.code,
        label=data.label,
        sequence=data.sequence,
        is_active=data.is_active,
        description=data.description,
        extra=data.extra,
    )
    db.add(record)
    # The unique index on (company_id, domain, code) turns a duplicate into a
    # 409 here rather than a 500 later.
    safe_commit(db)
    db.refresh(record)
    return record


def update_value(
    db: Session, value_id: UUID, data: ReferenceValueUpdate, *, company_id: UUID
) -> SubstanceReferenceValue:
    record = get_value(db, value_id, company_id=company_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(record, field, value)
    safe_commit(db)
    db.refresh(record)
    return record


def delete_value(db: Session, value_id: UUID, *, company_id: UUID) -> None:
    """Hard-delete a pick-list entry.

    Every FK into this table is RESTRICT or SET NULL, so a value a substance
    still uses cannot be destroyed — the IntegrityError surfaces as a 409
    through ``safe_commit``. Deactivating is the normal way to retire one that
    has history behind it.
    """
    record = get_value(db, value_id, company_id=company_id)
    db.delete(record)
    safe_commit(db)
