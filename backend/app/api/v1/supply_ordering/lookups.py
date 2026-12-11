"""The pickers of the request and animal-order forms — products, vendors,
studies, species, strains, durations, rooms, people — served by this module
under its own `read` right.

Found in stage 9 testing (2026-10-08): the shared pickers call
`/products/search`, `/partners/` and `/facility/...` directly, and a plain
Supply Ordering User holds none of those apps' rights, so the New Request form could
not find a product or a vendor for the very people who raise requests. A
requester should not need a Products or Contacts role to ask for gloves.

These endpoints read the other modules' data through their public services or
models, one way, and return only what the picker shows. Products come from
`products.services.search_products` (Odoo's name_search cascade: code →
barcode → name → supplier code) narrowed to purchasable variants.
"""

import re
from datetime import date
from uuid import UUID

from fastapi import HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from api.v1.facility.models import Room
from api.v1.partners.models import Partner
from api.v1.products.models import ProductTemplate, ProductVariant
from api.v1.products.schemas import ProductSearchResult
from api.v1.products.services import search_products
from api.v1.study_radar.models import ReferenceValue, SpeciesStrain, Study
from api.v1.study_radar.schemas import SpeciesStrainCreate
from api.v1.study_radar.services.reference_values import create_species_strain
from api.v1.user_profiles.models import UserProfile
from api.v1.users.models import User


class VendorOption(BaseModel):
    id: UUID
    name: str


class StudyOption(BaseModel):
    id: UUID
    study_number: str | None
    title: str


def lookup_products(
    db: Session, *, company_id: UUID, q: str, limit: int = 20
) -> list[ProductSearchResult]:
    """Purchasable variants matching `q`. Template-only hits (a template with
    no active variant) are dropped: a request needs a concrete variant."""
    hits = search_products(db, company_id, q=q, limit=limit * 2)
    variant_ids = [h.variant_id for h in hits if h.variant_id is not None]
    if not variant_ids:
        return []
    purchasable = {
        variant_id
        for (variant_id,) in db.query(ProductVariant.id)
        .join(ProductTemplate, ProductTemplate.id == ProductVariant.product_tmpl_id)
        .filter(
            ProductVariant.id.in_(variant_ids),
            ProductVariant.active.is_(True),
            ProductTemplate.active.is_(True),
            ProductTemplate.purchase_ok.is_(True),
        )
        .all()
    }
    return [h for h in hits if h.variant_id in purchasable][:limit]


def lookup_vendors(
    db: Session, *, company_id: UUID, q: str | None, limit: int = 20
) -> list[VendorOption]:
    query = db.query(Partner).filter(
        Partner.company_id == company_id,
        Partner.is_vendor.is_(True),
        Partner.is_active.is_(True),
    )
    if q:
        query = query.filter(Partner.name.ilike(f"%{q.strip()}%"))
    rows = query.order_by(Partner.name).limit(limit).all()
    return [VendorOption(id=p.id, name=p.name) for p in rows]


def lookup_studies(
    db: Session, *, company_id: UUID, q: str | None, limit: int = 20
) -> list[StudyOption]:
    query = db.query(Study).filter(Study.company_id == company_id)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(Study.study_number.ilike(like), Study.title.ilike(like))
        )
    rows = (
        query.order_by(Study.study_number.desc().nullslast(), Study.title)
        .limit(limit)
        .all()
    )
    return [
        StudyOption(id=s.id, study_number=s.study_number, title=s.title) for s in rows
    ]


# ── Animal orders ─────────────────────────────────────────────────────────────
# Study Radar's species, strain and duration lists and Facility's rooms, under
# this module's `read` right: whoever raises an animal order needs no Study
# Radar or Facility role, the same reason as the request form's pickers.


class RefOption(BaseModel):
    id: UUID
    label: str


class StudyAnimalDefaults(BaseModel):
    """What picking a study fills on a new animal order, as Odoo's
    `study_id_on_change` did: species, strain, duration and director, plus GLP
    and the study start, which Odoo read from the study too."""

    study_id: UUID
    study_number: str | None
    title: str
    is_glp: bool
    study_director: RefOption | None
    species: RefOption | None
    strain: RefOption | None
    duration: RefOption | None
    date_study_start: date | None


def _reference_options(
    db: Session, *, company_id: UUID, domain: str, q: str | None, limit: int
) -> list[RefOption]:
    query = db.query(ReferenceValue).filter(
        ReferenceValue.company_id == company_id,
        ReferenceValue.domain == domain,
        ReferenceValue.is_active.is_(True),
    )
    if q:
        query = query.filter(ReferenceValue.label.ilike(f"%{q.strip()}%"))
    rows = query.order_by(ReferenceValue.sequence, ReferenceValue.label).limit(limit)
    return [RefOption(id=r.id, label=r.label) for r in rows]


def lookup_species(
    db: Session, *, company_id: UUID, q: str | None, limit: int = 50
) -> list[RefOption]:
    return _reference_options(
        db, company_id=company_id, domain="species", q=q, limit=limit
    )


def lookup_durations(
    db: Session, *, company_id: UUID, q: str | None, limit: int = 50
) -> list[RefOption]:
    return _reference_options(
        db, company_id=company_id, domain="duration", q=q, limit=limit
    )


def lookup_strains(
    db: Session,
    *,
    company_id: UUID,
    species_id: UUID | None,
    q: str | None,
    limit: int = 50,
) -> list[RefOption]:
    query = db.query(SpeciesStrain).filter(
        SpeciesStrain.company_id == company_id, SpeciesStrain.is_active.is_(True)
    )
    if species_id is not None:
        query = query.filter(SpeciesStrain.species_id == species_id)
    if q:
        query = query.filter(SpeciesStrain.label.ilike(f"%{q.strip()}%"))
    rows = query.order_by(SpeciesStrain.label).limit(limit)
    return [RefOption(id=r.id, label=r.label) for r in rows]


class StrainCreate(BaseModel):
    species_id: UUID
    label: str = Field(min_length=1, max_length=255)


def add_strain(db: Session, *, company_id: UUID, data: StrainCreate) -> RefOption:
    """The strain field's plus (Nii, 2026-10-11): Study Radar has no screen
    for strains, and Odoo let the order form create one. Saved through Study
    Radar's own service into its list, so every study sees it too. A strain
    of the same name under the same species is reused, not duplicated."""
    label = " ".join(data.label.split())
    if not label:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Name the strain.")
    species = (
        db.query(ReferenceValue)
        .filter(
            ReferenceValue.id == data.species_id,
            ReferenceValue.company_id == company_id,
            ReferenceValue.domain == "species",
        )
        .first()
    )
    if species is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown species.")
    existing = (
        db.query(SpeciesStrain)
        .filter(
            SpeciesStrain.company_id == company_id,
            SpeciesStrain.species_id == species.id,
            func.lower(SpeciesStrain.label) == label.lower(),
        )
        .first()
    )
    if existing is not None:
        if not existing.is_active:
            existing.is_active = True
            db.commit()
        return RefOption(id=existing.id, label=existing.label)

    # Study Radar's codes are unique per company and lower-case slugs.
    stem = (
        re.sub(r"[^a-z0-9]+", "-", f"{species.label} {label}".lower()).strip("-")[:56]
        or "strain"
    )
    code, n = stem, 1
    while (
        db.query(SpeciesStrain.id)
        .filter(SpeciesStrain.company_id == company_id, SpeciesStrain.code == code)
        .first()
    ):
        n += 1
        code = f"{stem}-{n}"
    record = create_species_strain(
        db,
        SpeciesStrainCreate(species_id=species.id, code=code, label=label),
        company_id=company_id,
    )
    return RefOption(id=record.id, label=record.label)


def lookup_rooms(
    db: Session, *, company_id: UUID, q: str | None, limit: int = 50
) -> list[RefOption]:
    query = db.query(Room).filter(
        Room.company_id == company_id, Room.is_active.is_(True)
    )
    if q:
        query = query.filter(Room.name.ilike(f"%{q.strip()}%"))
    rows = query.order_by(Room.name).limit(limit)
    return [RefOption(id=r.id, label=r.name) for r in rows]


def lookup_users(
    db: Session, *, company_id: UUID, q: str | None, limit: int = 20
) -> list[RefOption]:
    """Active people in the tenant, for the study director. Study Radar picks
    its director from the same list."""
    query = (
        db.query(User)
        .outerjoin(UserProfile, UserProfile.user_id == User.id)
        .filter(User.company_id == company_id, User.active.is_(True))
    )
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(UserProfile.full_name.ilike(like), User.email.ilike(like))
        )
    rows = query.order_by(func.coalesce(UserProfile.full_name, User.email)).limit(limit)
    return [
        RefOption(
            id=u.id, label=(u.profile.full_name if u.profile else None) or u.email
        )
        for u in rows
    ]


def study_animal_defaults(
    db: Session, *, company_id: UUID, study_id: UUID
) -> StudyAnimalDefaults:
    study = (
        db.query(Study)
        .filter(Study.id == study_id, Study.company_id == company_id)
        .first()
    )
    if study is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Study not found.")
    design = study.design
    schedule = study.schedule

    def ref(model, value_id) -> RefOption | None:
        if value_id is None:
            return None
        row = db.query(model).filter(model.id == value_id).first()
        return RefOption(id=row.id, label=row.label) if row is not None else None

    director = None
    if study.study_director_id is not None:
        user = db.query(User).filter(User.id == study.study_director_id).first()
        if user is not None:
            director = RefOption(
                id=user.id,
                label=(user.profile.full_name if user.profile else None) or user.email,
            )
    return StudyAnimalDefaults(
        study_id=study.id,
        study_number=study.study_number,
        title=study.title,
        is_glp=bool(study.is_glp),
        study_director=director,
        species=ref(ReferenceValue, design.species_id) if design else None,
        strain=ref(SpeciesStrain, design.species_strain_id) if design else None,
        duration=ref(ReferenceValue, design.duration_id) if design else None,
        date_study_start=(
            (schedule.date_initiated or schedule.date_estimated_initiated)
            if schedule
            else None
        ),
    )
