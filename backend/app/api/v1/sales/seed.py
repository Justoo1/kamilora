"""Seed the Sales configuration a company starts with.

Lost reasons: the seven the live Odoo (ATTSMAIN, export of 2026-10-07)
carries — the three stock ones plus the four the sales team added. Tags: the
single "GRANT" tag their quotation list filters on.

Seeded only while a company has *no* reasons / tags at all, rather than
topped up name by name on every boot: a manager who deletes "Not enough
stock" because nobody picks it must not find it back the next morning. That
makes this deliberately weaker than ``study_radar/seed.py``'s additive
top-up, and it is the right trade here — these are the team's own words,
not structural defaults.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from .models import SaleLostReason, SaleTag

LOST_REASON_DEFAULTS: tuple[str, ...] = (
    "Too expensive",
    "We don't have people/skills",
    "Not enough stock",
    "BioAnalytical cost from KCAS too high",
    "Timing - Vendor Test System delivery",
    "Import license delays from Canada",
    "Client Not Responding to Us",
)

TAG_DEFAULTS: tuple[tuple[str, str | None], ...] = (("GRANT", "#8b5cf6"),)


def _seed_lost_reasons(db: Session, company_id: UUID) -> int:
    has_any = (
        db.query(SaleLostReason.id)
        .filter(SaleLostReason.company_id == company_id)
        .first()
    )
    if has_any:
        return 0
    for name in LOST_REASON_DEFAULTS:
        db.add(SaleLostReason(company_id=company_id, name=name, is_active=True))
    return len(LOST_REASON_DEFAULTS)


def _seed_tags(db: Session, company_id: UUID) -> int:
    has_any = db.query(SaleTag.id).filter(SaleTag.company_id == company_id).first()
    if has_any:
        return 0
    for name, color in TAG_DEFAULTS:
        db.add(SaleTag(company_id=company_id, name=name, color=color))
    return len(TAG_DEFAULTS)


def seed_sales_for_company(db: Session, company_id: UUID) -> dict[str, int]:
    """Does not commit — the caller owns the transaction, as in ``sequences/seed.py``."""
    return {
        "lost_reasons": _seed_lost_reasons(db, company_id),
        "tags": _seed_tags(db, company_id),
    }


def seed_sales_defaults(db: Session) -> None:
    """Entry point for startup — every company. Safe to run repeatedly."""
    from api.v1.company.models import Company

    for company in db.query(Company).all():
        seed_sales_for_company(db, company.id)
    db.commit()
