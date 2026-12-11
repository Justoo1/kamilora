"""Seed the activity types a company starts with: Odoo's four — Call, Email,
Meeting, To-do — with the lucide icon the panel draws for each. Seeded only
while a company has none at all, so a manager's renames and retirements
survive the next boot (as ``sales/seed.py`` does for its lists).
"""

from uuid import UUID

from sqlalchemy.orm import Session

from .models import ChatterActivityType

ACTIVITY_TYPE_DEFAULTS: tuple[tuple[str, str], ...] = (
    ("Call", "phone"),
    ("Email", "mail"),
    ("Meeting", "calendar"),
    ("To-do", "check"),
)


def seed_chatter_for_company(db: Session, company_id: UUID) -> dict[str, int]:
    """Does not commit — the caller owns the transaction."""
    if (
        db.query(ChatterActivityType.id)
        .filter(ChatterActivityType.company_id == company_id)
        .first()
    ):
        return {"activity_types": 0}
    for sequence, (name, icon) in enumerate(ACTIVITY_TYPE_DEFAULTS):
        db.add(
            ChatterActivityType(
                company_id=company_id,
                name=name,
                icon=icon,
                sequence=sequence,
                is_active=True,
            )
        )
    return {"activity_types": len(ACTIVITY_TYPE_DEFAULTS)}


def seed_chatter_defaults(db: Session) -> None:
    """Entry point for startup — every company. Safe to run repeatedly."""
    from api.v1.company.models import Company

    for company in db.query(Company).all():
        seed_chatter_for_company(db, company.id)
    db.commit()
