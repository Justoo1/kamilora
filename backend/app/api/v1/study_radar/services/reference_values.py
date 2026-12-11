"""Reference-value CRUD — the collapsed pick-lists (spec 4.3).

One service for thirty-odd legacy models. The ``domain`` column is what makes
that work, and it is why every read here takes a domain: a caller asking for
"species" must never be handed a storage condition.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.delete_guard import assert_not_referenced

from ..models import ReferenceDomain, ReferenceValue, SpeciesStrain
from ..schemas import (
    ReferenceValueCreate,
    ReferenceValueUpdate,
    SpeciesStrainCreate,
    SpeciesStrainUpdate,
)
from ._scope import get_or_404, scoped

# ── Reference values ──────────────────────────────────────────────────────────


def list_reference_values(
    db: Session,
    *,
    company_id: UUID,
    domain: ReferenceDomain | str | None = None,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[ReferenceValue]:
    query = scoped(db, ReferenceValue, company_id)
    if domain is not None:
        query = query.filter(
            ReferenceValue.domain
            == (domain.value if isinstance(domain, ReferenceDomain) else domain)
        )
    if not include_inactive:
        query = query.filter(ReferenceValue.is_active.is_(True))
    if q:
        needle = f"%{q.strip().lower()}%"
        query = query.filter(ReferenceValue.label.ilike(needle))
    return query.order_by(
        ReferenceValue.domain, ReferenceValue.sequence, ReferenceValue.label
    ).all()


def get_reference_value(
    db: Session, value_id: UUID, *, company_id: UUID
) -> ReferenceValue:
    return get_or_404(db, ReferenceValue, value_id, company_id, label="Reference value")


def resolve_by_code(
    db: Session, *, company_id: UUID, domain: ReferenceDomain | str, code: str
) -> ReferenceValue | None:
    """Look a value up the way business logic does — by domain and code.

    Returns ``None`` rather than raising: a caller resolving an optional
    configuration value should decide for itself whether absence is an error.
    """
    return (
        scoped(db, ReferenceValue, company_id)
        .filter(
            ReferenceValue.domain
            == (domain.value if isinstance(domain, ReferenceDomain) else domain),
            ReferenceValue.code == code,
        )
        .first()
    )


def _assert_parent_is_usable(
    db: Session, *, company_id: UUID, parent_id: UUID | None, self_id: UUID | None
) -> None:
    if parent_id is None:
        return
    if self_id is not None and parent_id == self_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "reference_value.self_parent",
                "message": "a reference value cannot be its own parent",
            },
        )
    get_or_404(db, ReferenceValue, parent_id, company_id, label="Parent value")


def create_reference_value(
    db: Session, data: ReferenceValueCreate, *, company_id: UUID
) -> ReferenceValue:
    _assert_parent_is_usable(
        db, company_id=company_id, parent_id=data.parent_id, self_id=None
    )
    record = ReferenceValue(
        company_id=company_id,
        domain=data.domain.value,
        code=data.code,
        label=data.label,
        sequence=data.sequence,
        is_active=data.is_active,
        parent_id=data.parent_id,
        extra=data.extra,
    )
    db.add(record)
    # The unique index on (company_id, domain, code) turns a duplicate into a
    # 409 here rather than a 500 later.
    safe_commit(db)
    db.refresh(record)
    return record


def update_reference_value(
    db: Session, value_id: UUID, data: ReferenceValueUpdate, *, company_id: UUID
) -> ReferenceValue:
    record = get_reference_value(db, value_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)
    if "parent_id" in payload:
        _assert_parent_is_usable(
            db,
            company_id=company_id,
            parent_id=payload["parent_id"],
            self_id=record.id,
        )
    for field, value in payload.items():
        setattr(record, field, value)
    safe_commit(db)
    db.refresh(record)
    return record


def delete_reference_value(db: Session, value_id: UUID, *, company_id: UUID) -> None:
    """Hard-delete a reference value.

    Most FKs into this table are ``RESTRICT`` or ``SET NULL``, so a value
    still in use by a study cannot be destroyed that way — the resulting
    IntegrityError surfaces as a 409 through ``safe_commit``. Two are
    ``CASCADE`` though, and both reach real data rather than this value's own
    composition: ``SpeciesStrain.species_id`` (deleting a species would
    silently take its strains with it, which can ripple into
    ``StudyDesign.strain_id``) and
    ``InvoiceScheduleTemplateStudyType.study_type_id`` (deleting a study-type
    value would silently drop a billing template's pin to it — and per that
    table's own docstring, no rows left means the template re-widens to apply
    to every study type). ``assert_not_referenced`` below treats both as
    blocking rather than disposable. Deactivating (``is_active = false``) is
    the normal way to retire a value, which is why the legacy data keeps
    retired species around as comments.
    """
    record = get_reference_value(db, value_id, company_id=company_id)
    assert_not_referenced(
        db,
        "sr_reference_value",
        record.id,
        label="This reference value",
        include_cascade=(
            "sr_species_strain",
            "sr_invoice_schedule_template_study_type",
        ),
    )
    db.delete(record)
    safe_commit(db)


# ── Species strains ───────────────────────────────────────────────────────────


def list_species_strains(
    db: Session,
    *,
    company_id: UUID,
    species_id: UUID | None = None,
    include_inactive: bool = False,
) -> list[SpeciesStrain]:
    query = scoped(db, SpeciesStrain, company_id)
    if species_id is not None:
        query = query.filter(SpeciesStrain.species_id == species_id)
    if not include_inactive:
        query = query.filter(SpeciesStrain.is_active.is_(True))
    return query.order_by(SpeciesStrain.sequence, SpeciesStrain.label).all()


def _assert_is_a_species(db: Session, *, company_id: UUID, species_id: UUID) -> None:
    species = get_or_404(db, ReferenceValue, species_id, company_id, label="Species")
    if species.domain != ReferenceDomain.species.value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "species_strain.parent_not_a_species",
                "message": (
                    f"species_id must reference a 'species' value, "
                    f"got '{species.domain}'"
                ),
            },
        )


def create_species_strain(
    db: Session, data: SpeciesStrainCreate, *, company_id: UUID
) -> SpeciesStrain:
    _assert_is_a_species(db, company_id=company_id, species_id=data.species_id)
    record = SpeciesStrain(
        company_id=company_id,
        species_id=data.species_id,
        code=data.code,
        label=data.label,
        sequence=data.sequence,
        is_active=data.is_active,
    )
    db.add(record)
    safe_commit(db)
    db.refresh(record)
    return record


def update_species_strain(
    db: Session, strain_id: UUID, data: SpeciesStrainUpdate, *, company_id: UUID
) -> SpeciesStrain:
    record = get_or_404(db, SpeciesStrain, strain_id, company_id, label="Strain")
    payload = data.model_dump(exclude_unset=True)
    if payload.get("species_id") is not None:
        _assert_is_a_species(
            db, company_id=company_id, species_id=payload["species_id"]
        )
    for field, value in payload.items():
        setattr(record, field, value)
    safe_commit(db)
    db.refresh(record)
    return record


def delete_species_strain(db: Session, strain_id: UUID, *, company_id: UUID) -> None:
    record = get_or_404(db, SpeciesStrain, strain_id, company_id, label="Strain")
    db.delete(record)
    safe_commit(db)
