"""UoM model + service constraints (§4.15; source uom_uom.py:14-121).

Exercises the service layer directly (RBAC wiring is PROD-104). Pins the
fidelity-critical rules: unconstrained `factor` precision (via factor_inv
write-through) and one-active-reference-per-category.
"""

from decimal import Decimal

import pytest
from fastapi import HTTPException

from api.v1.products.models import UoM, UoMCategory
from api.v1.products.schemas import UoMCategoryBaseUnit, UoMCategoryCreate, UoMCreate
from api.v1.products.services import (
    convert_quantity,
    create_uom,
    create_uom_category,
)


def _category(db, company_id, name, base, rounding=Decimal("0.01")):
    return create_uom_category(
        db,
        company_id,
        UoMCategoryCreate(
            name=name, reference_uom=UoMCategoryBaseUnit(name=base, rounding=rounding)
        ),
    )


def _category_without_base(db, company_id, name):
    """A category as one could exist before a base unit was required with it."""
    cat = UoMCategory(company_id=company_id, name=name)
    db.add(cat)
    db.commit()
    return cat


def test_factor_inv_write_through_gives_exact_dozen(db, seeded_company):
    cid = seeded_company.id
    cat = _category(db, cid, "RW-Unit", "RW-Units", rounding=Decimal("1.0"))
    dozen = create_uom(
        db,
        cid,
        UoMCreate(
            category_id=cat.id,
            name="RW-Dozen",
            factor_inv=Decimal(12),
            uom_type="bigger",
            rounding=Decimal("1.0"),
        ),
    )
    # factor stored as the exact inverse 1/12 (unconstrained precision).
    assert dozen.factor == Decimal(1) / Decimal(12)

    units_row = db.query(UoM).filter_by(company_id=cid, name="RW-Units").first()
    dozen_row = db.query(UoM).filter_by(company_id=cid, name="RW-Dozen").first()
    assert convert_quantity(Decimal(1), dozen_row, units_row) == Decimal(12)


def test_a_new_category_comes_with_its_reference_unit(db, seeded_company):
    cid = seeded_company.id
    cat = _category(db, cid, "Ref1-Cat", "Ref1", rounding=Decimal("0.5"))

    units = db.query(UoM).filter_by(company_id=cid, category_id=cat.id).all()
    assert [(u.name, u.uom_type, u.factor, u.rounding, u.active) for u in units] == [
        ("Ref1", "reference", Decimal(1), Decimal("0.5"), True)
    ]


def test_reference_uom_forces_factor_one(db, seeded_company):
    cid = seeded_company.id
    cat = _category_without_base(db, cid, "Ref2-Cat")
    ref = create_uom(
        db,
        cid,
        UoMCreate(
            category_id=cat.id,
            name="Ref2",
            factor=Decimal(5),
            uom_type="reference",
            rounding=Decimal("0.01"),
        ),
    )
    assert ref.factor == Decimal(1)


def test_second_reference_in_category_rejected(db, seeded_company):
    cid = seeded_company.id
    cat = _category(db, cid, "OneRef-Cat", "RefA")
    with pytest.raises(HTTPException) as exc:
        create_uom(
            db,
            cid,
            UoMCreate(
                category_id=cat.id,
                name="RefB",
                factor=Decimal(1),
                uom_type="reference",
                rounding=Decimal("0.01"),
            ),
        )
    assert exc.value.status_code == 422


def test_non_reference_without_reference_rejected(db, seeded_company):
    cid = seeded_company.id
    cat = _category_without_base(db, cid, "NoRef-Cat")
    with pytest.raises(HTTPException) as exc:
        create_uom(
            db,
            cid,
            UoMCreate(
                category_id=cat.id,
                name="Smaller",
                factor=Decimal(1000),
                uom_type="smaller",
                rounding=Decimal("1"),
            ),
        )
    assert exc.value.status_code == 422
