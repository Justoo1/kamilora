"""UoM seed fidelity (§4.15 / PROD-101d) — 5 categories, 22 UoMs from
`modules/uom/data/uom_data.xml`, correct factor semantics, undeletable.
"""

from decimal import Decimal

import pytest
from fastapi import HTTPException

from api.v1.products.models import UoM, UoMCategory
from api.v1.products.seed import seed_products_defaults
from api.v1.products.services import convert_quantity, delete_uom


def test_seed_creates_5_categories_and_22_uoms(db, fresh_company):
    cid = fresh_company.id
    seed_products_defaults(db)

    assert db.query(UoMCategory).filter_by(company_id=cid).count() == 5
    assert db.query(UoM).filter_by(company_id=cid).count() == 22


def test_seed_is_idempotent(db, fresh_company):
    cid = fresh_company.id
    seed_products_defaults(db)
    seed_products_defaults(db)  # second run must not duplicate

    assert db.query(UoMCategory).filter_by(company_id=cid).count() == 5
    assert db.query(UoM).filter_by(company_id=cid).count() == 22


def test_each_category_has_exactly_one_active_reference(db, fresh_company):
    cid = fresh_company.id
    seed_products_defaults(db)

    for cat in db.query(UoMCategory).filter_by(company_id=cid).all():
        refs = (
            db.query(UoM)
            .filter_by(
                company_id=cid, category_id=cat.id, uom_type="reference", active=True
            )
            .count()
        )
        assert refs == 1, f"category {cat.name} must have exactly one active reference"


def test_seeded_dozen_is_exactly_twelve_units(db, fresh_company):
    cid = fresh_company.id
    seed_products_defaults(db)

    units = db.query(UoM).filter_by(company_id=cid, name="Units").first()
    dozen = db.query(UoM).filter_by(company_id=cid, name="Dozens").first()
    assert dozen.factor_inv == Decimal(12)
    assert convert_quantity(Decimal(1), dozen, units) == Decimal(12)


def test_seeded_uom_cannot_be_deleted(db, fresh_company):
    cid = fresh_company.id
    seed_products_defaults(db)

    kg = db.query(UoM).filter_by(company_id=cid, name="kg").first()
    with pytest.raises(HTTPException) as exc:
        delete_uom(db, cid, kg.id)
    assert exc.value.status_code == 409
