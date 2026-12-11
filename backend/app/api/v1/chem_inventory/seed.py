"""Seed Chemical Inventory's five pick-lists, one set per company.

The Odoo module ships these empty, the same way Substance Tracker's own
lookups did — every tenant typed its own and no two agreed. Deliberately
separate from Substance Tracker's same-named lists (fate, storage condition,
storage option, receipt condition) rather than sharing them: the two modules
are different registers with different people stocking them (§2.1 of the
port spec), and Odoo itself never merged the two vocabularies either — only
storage location is actually shared, and this module reuses that table
directly rather than seeding a second copy of it.

Idempotent and additive: an existing name is left exactly as it is, so a
tenant that has renamed or retired a value keeps both.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from .models import (
    ChemContainer,
    ChemFate,
    ChemReceiptCondition,
    ChemStorageCondition,
    ChemStorageOption,
)

FATES: tuple[str, ...] = ("Return", "Dispose")
STORAGE_CONDITIONS: tuple[str, ...] = (
    "Room Temp",
    "Refrigerate",
    "Minus 20 C",
    "Minus 70 C",
)
STORAGE_OPTIONS: tuple[str, ...] = ("Light Protect", "Desiccate", "Purge with Nitrogen")
RECEIPT_CONDITIONS: tuple[str, ...] = ("Ambient", "Dry Ice", "Wet Ice")
CONTAINERS: tuple[str, ...] = ("Amber Bottle", "Clear Bottle", "Jar", "Drum", "Bag")


def _top_up(db: Session, model, names: tuple[str, ...], *, company_id: UUID) -> int:
    existing = {
        name for (name,) in db.query(model.name).filter(model.company_id == company_id)
    }
    created = 0
    for name in names:
        if name in existing:
            continue
        db.add(model(company_id=company_id, name=name))
        created += 1
    return created


def seed_chem_inventory_for_company(db: Session, company_id: UUID) -> int:
    """Give one company any pick-list values it is missing.

    Idempotent and additive. Does not commit — the caller owns the
    transaction, matching `substance_tracker/seed.py`.
    """
    created = 0
    created += _top_up(db, ChemFate, FATES, company_id=company_id)
    created += _top_up(
        db, ChemStorageCondition, STORAGE_CONDITIONS, company_id=company_id
    )
    created += _top_up(db, ChemStorageOption, STORAGE_OPTIONS, company_id=company_id)
    created += _top_up(
        db, ChemReceiptCondition, RECEIPT_CONDITIONS, company_id=company_id
    )
    created += _top_up(db, ChemContainer, CONTAINERS, company_id=company_id)
    if created:
        db.flush()
    return created


def seed_chem_inventory_defaults(db: Session) -> None:
    """Entry point — top up every company. Safe to run repeatedly."""
    from api.v1.company.models import Company

    for company in db.query(Company).all():
        seed_chem_inventory_for_company(db, company.id)
    db.commit()
