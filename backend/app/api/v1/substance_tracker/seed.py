"""Seed Substance Tracker's pick lists, one set per company.

The legacy module shipped these lists **empty** — ``substance.fate``,
``storage_condition``, ``storage_option``, ``receipt_condition``, ``container``,
``storage_location`` and ``controlled_subs.name`` all had zero seed rows, so
every tenant typed its own and no two agreed. The values below are the ones the
sibling ``study_tracker`` module did seed, plus the units and locations a
pharmacy needs on day one.

Idempotent and additive: an existing code is left exactly as it is, so a tenant
that has renamed a label or retired a value keeps both.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from .models import ReferenceDomain, SubstanceReferenceValue

logger = logging.getLogger(__name__)

#: Fine-grained mass/volume units a pharmacy needs that products' own UoM
#: seed does not carry (`products/seed.py` is a faithful, locked port of
#: Odoo's 22-unit catalogue — it stops at "g" and "L"). Topped up onto the
#: EXISTING Weight/Volume categories rather than touching that file, the
#: same way a user would add their own UoM row through the product's own
#: config screen; `is_seed=False` so they stay ordinary, deletable rows.
#: category name -> [(uom name, factor relative to the category's reference
#: unit)]. Reference units: Weight=kg, Volume=L (products/seed.py:45,73).
_EXTRA_UOMS: dict[str, list[tuple[str, Decimal]]] = {
    "Weight": [
        ("mg", Decimal("1000000")),  # 1 kg = 1,000,000 mg
        ("µg", Decimal("1000000000")),  # 1 kg = 1,000,000,000 µg
    ],
    "Volume": [
        ("mL", Decimal("1000")),  # 1 L = 1,000 mL
        ("µL", Decimal("1000000")),  # 1 L = 1,000,000 µL
    ],
}


def _top_up_uoms(db: Session, company_id: UUID) -> int:
    """Add the extra mass/volume units above to this company's Weight/Volume
    UoM categories, if missing. A no-op (not an error) if products' own
    defaults have not been seeded yet for this company — the categories
    simply are not there to top up, and a later run (products seeds before
    this module at real startup, `core/app.py`) fills them in.
    """
    from api.v1.products.models import UoM, UoMCategory

    created = 0
    for category_name, extra_uoms in _EXTRA_UOMS.items():
        category = (
            db.query(UoMCategory)
            .filter(
                UoMCategory.company_id == company_id, UoMCategory.name == category_name
            )
            .first()
        )
        if category is None:
            continue
        existing = {
            name
            for (name,) in db.query(UoM.name).filter(
                UoM.company_id == company_id, UoM.category_id == category.id
            )
        }
        for name, factor in extra_uoms:
            if name in existing:
                continue
            db.add(
                UoM(
                    company_id=company_id,
                    category_id=category.id,
                    name=name,
                    factor=factor,
                    uom_type="smaller",
                    active=True,
                    is_seed=False,
                )
            )
            created += 1
    if created:
        db.flush()
    return created


# domain -> [(code, label, sequence, extra)]
REFERENCE_VALUES: dict[ReferenceDomain, list[tuple[str, str, int, dict[str, Any]]]] = {
    # Concentration readings only now (`mg/mL`, `%`) -- `Substance`'s plain
    # amount/weight fields point at the real `products.UoM` table instead
    # (`_top_up_uoms` above), since those are actual convertible units of
    # mass/volume and `uoms` is where every other module keeps those. A
    # concentration ratio has no home in `uoms`' single-factor-per-category
    # model, so it stays here. The plain mass/volume codes below (mg, g,
    # kg, ...) are kept for existing concentration rows and any still
    # pointing at them; new concentration entries should prefer `mg/mL`/`%`.
    ReferenceDomain.unit: [
        ("mg", "mg", 10, {}),
        ("g", "g", 20, {}),
        ("kg", "kg", 30, {}),
        ("ug", "µg", 40, {}),
        ("ml", "mL", 50, {}),
        ("l", "L", 60, {}),
        ("ul", "µL", 70, {}),
        ("mg_ml", "mg/mL", 80, {}),
        ("percent", "%", 90, {}),
    ],
    ReferenceDomain.container: [
        ("amber_vial", "Amber Vial", 10, {}),
        ("clear_vial", "Clear Vial", 20, {}),
        ("bottle", "Bottle", 30, {}),
        ("jar", "Jar", 40, {}),
        ("ampoule", "Ampoule", 50, {}),
        ("bag", "Bag", 60, {}),
        ("drum", "Drum", 70, {}),
    ],
    ReferenceDomain.storage_location: [
        ("pharmacy", "Pharmacy", 10, {}),
        ("cold_room", "Cold Room", 20, {}),
        ("freezer_minus_20", "Freezer (-20 C)", 30, {}),
        ("freezer_minus_70", "Freezer (-70 C)", 40, {}),
        ("controlled_safe", "Controlled Substance Safe", 50, {}),
        ("formulation_lab", "Formulation Lab", 60, {}),
    ],
    # These four are the values study_tracker seeded for its own parallel
    # substance model, carried across so a migration does not have to invent
    # them.
    ReferenceDomain.storage_condition: [
        ("room_temp", "Room Temp", 10, {}),
        ("refrigerate", "Refrigerate", 20, {}),
        ("minus_20", "Minus 20 C", 30, {}),
        ("minus_70", "Minus 70 C", 40, {}),
    ],
    ReferenceDomain.storage_option: [
        ("light_protect", "Light Protect", 10, {}),
        ("desiccate", "Desiccate", 20, {}),
        ("purge_nitrogen", "Purge with Nitrogen", 30, {}),
        ("light_protection_applied", "Light Protection Applied to Container", 40, {}),
    ],
    ReferenceDomain.receipt_condition: [
        ("ambient", "Ambient", 10, {}),
        ("dry_ice", "Dry Ice", 20, {}),
        ("wet_ice", "Wet Ice", 30, {}),
    ],
    ReferenceDomain.fate: [
        ("return", "Return", 10, {}),
        ("dispose", "Dispose", 20, {}),
    ],
    # Controlled substances pick their name from this list rather than typing
    # it, so every DEA log entry names the drug identically and the number
    # prefix stays stable. The legacy `controlled_subs.name` model did the same
    # and shipped empty; these are the common ones, and the list is editable.
    ReferenceDomain.controlled_substance_name: [
        ("ketamine", "Ketamine", 10, {}),
        ("buprenorphine", "Buprenorphine", 20, {}),
        ("butorphanol", "Butorphanol", 30, {}),
        ("diazepam", "Diazepam", 40, {}),
        ("fentanyl", "Fentanyl", 50, {}),
        ("midazolam", "Midazolam", 60, {}),
        ("pentobarbital", "Pentobarbital", 70, {}),
        ("phenobarbital", "Phenobarbital", 80, {}),
    ],
}


def seed_substance_tracker_for_company(db: Session, company_id: UUID) -> int:
    """Give one company any pick-list values it is missing.

    Idempotent and additive. Does not commit — the caller owns the transaction,
    matching ``sequences/seed.py``.
    """
    existing = {
        (domain, code)
        for (domain, code) in db.query(
            SubstanceReferenceValue.domain, SubstanceReferenceValue.code
        ).filter(SubstanceReferenceValue.company_id == company_id)
    }

    created = 0
    for domain, rows in REFERENCE_VALUES.items():
        for code, label, sequence, extra in rows:
            if (domain.value, code) in existing:
                continue
            db.add(
                SubstanceReferenceValue(
                    company_id=company_id,
                    domain=domain.value,
                    code=code,
                    label=label,
                    sequence=sequence,
                    extra=extra,
                    is_active=True,
                )
            )
            created += 1
    if created:
        db.flush()
    created += _top_up_uoms(db, company_id)
    return created


def seed_substance_tracker_defaults(db: Session) -> None:
    """Entry point — top up every company. Safe to run repeatedly."""
    from api.v1.company.models import Company

    for company in db.query(Company).all():
        seed_substance_tracker_for_company(db, company.id)
    db.commit()
