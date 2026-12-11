"""Seed Cost Estimate's Study Type list, one set per company.

Only Pharmacokinetics changes behaviour (`is_pk=True` — see `models.py`'s
own note on why this is a real column rather than a name match); the rest
are plain labels. Idempotent and additive: an existing name is left exactly
as it is.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from .models import CostType

#: (name, is_pk)
COST_TYPES: tuple[tuple[str, bool], ...] = (
    ("Pharmacokinetics", True),
    ("Toxicology", False),
    ("Safety Pharmacology", False),
    ("Other", False),
)


def seed_pt_costing_for_company(db: Session, company_id: UUID) -> int:
    existing = {
        name
        for (name,) in db.query(CostType.name).filter(CostType.company_id == company_id)
    }
    created = 0
    for name, is_pk in COST_TYPES:
        if name in existing:
            continue
        db.add(CostType(company_id=company_id, name=name, is_pk=is_pk))
        created += 1
    if created:
        db.flush()
    return created


def seed_pt_costing_defaults(db: Session) -> None:
    """Entry point — top up every company. Safe to run repeatedly."""
    from api.v1.company.models import Company

    for company in db.query(Company).all():
        seed_pt_costing_for_company(db, company.id)
    db.commit()
