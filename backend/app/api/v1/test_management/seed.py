"""Structural defaults the module needs before anyone can record anything.

The physical-exam part list, the colony statuses and the two vaccines the
addon knew. Species policies, strains
and locations are deliberately NOT seeded: a rest period invented by the
seeder would be indistinguishable from one a vet decided on, and an invented
cage is a cage nobody can find.

Idempotent — runs on every boot, creates only what is missing, and never
touches a row a tenant has renamed or deactivated.
"""

import logging

from sqlalchemy.orm import Session

from api.v1.company.models import Company

from .models import ColonyStatus, ExamPart

logger = logging.getLogger(__name__)

# The addon's `data/parts_data.xml`, in its own order. (`data/organ_data.xml`
# is byte-identical to it, carries the same XML ids, and is not even in the
# manifest — not ported.)
DEFAULT_EXAM_PARTS = [
    "General Appearance",
    "Eyes",
    "Ears",
    "Oral Cavity",
    "Skin",
    "Thorax/Heart",
    "Lung Auscultation",
    "Abdomen",
]


# What an animal is kept FOR. A catalogue rather than an enum because every
# breeding colony names these differently — these are a starting point, not a
# closed set, and a tenant is free to rename or retire any of them.
DEFAULT_COLONY_STATUSES = [
    "Breeder",
    "Breeder — Pregnant",
    "Breeder — With Litter",
    "Retired Breeder",
    "Stud",
    "Stock",
    "Reserved",
]


def seed_test_management_defaults(db: Session) -> None:
    """Entry point — top up every tenant's exam parts and colony statuses."""
    for company in db.query(Company).all():
        _seed_exam_parts(db, company.id)
        _seed_colony_statuses(db, company.id)
        _seed_vaccines(db, company.id)
    db.commit()


def seed_test_management_for_company(db: Session, company_id) -> None:
    _seed_exam_parts(db, company_id)
    _seed_colony_statuses(db, company_id)
    _seed_vaccines(db, company_id)
    db.commit()


def _seed_colony_statuses(db: Session, company_id) -> int:
    """Give one company any default colony statuses it is missing. Idempotent,
    and never touches one a tenant has renamed or deactivated."""
    existing = {
        name
        for (name,) in db.query(ColonyStatus.name).filter(
            ColonyStatus.company_id == company_id
        )
    }
    created = 0
    for index, name in enumerate(DEFAULT_COLONY_STATUSES):
        if name in existing:
            continue
        db.add(
            ColonyStatus(
                company_id=company_id,
                name=name,
                sequence=(index + 1) * 10,
                is_active=True,
            )
        )
        created += 1
    return created


def _seed_vaccines(db: Session, company_id) -> None:
    """The addon's two vaccines, so the Vaccine picker is never empty. Found
    by what they are, not by name: a tenant may rename either."""
    from .models import VaccineType
    from .services import vaccine_for_legacy_type

    for kind in VaccineType:
        vaccine_for_legacy_type(db, kind, company_id=company_id)


def _seed_exam_parts(db: Session, company_id) -> int:
    """Give one company any default exam parts it is missing. Returns how many
    were created. Does not commit — the caller owns the transaction."""
    existing = {
        name
        for (name,) in db.query(ExamPart.name).filter(ExamPart.company_id == company_id)
    }

    created = 0
    for index, name in enumerate(DEFAULT_EXAM_PARTS):
        if name in existing:
            continue
        db.add(
            ExamPart(
                company_id=company_id,
                name=name,
                sequence=(index + 1) * 10,
                is_active=True,
            )
        )
        created += 1
    return created
