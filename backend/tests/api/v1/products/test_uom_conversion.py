"""UoM conversion services — the load-bearing algorithms of the port (§4.15).

Ports the exact semantics of `modules/uom/models/uom_uom.py:143-182`
(`_compute_quantity` / `_compute_price`) and the §14 conversion pins. UoM
inputs are represented as plain value objects here so the math/precision is
pinned independently of the ORM model + migration (which get DB-level tests).

CRITICAL precision pin: 1 Dozen must convert to EXACTLY 12 Units. This only
holds when `factor` carries unconstrained precision (Dozen factor = 1/12) and
`float_round` normalises FP noise before rounding UP — with `Numeric(20,6)` the
factor truncates and 1 Dozen rounds up to 13 (`test_uom.py:27-38`).
"""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.v1.products.services import convert_price, convert_quantity


def _uom(name, factor, *, rounding="0.01", category="unit"):
    return SimpleNamespace(
        id=name,
        name=name,
        factor=factor if isinstance(factor, Decimal) else Decimal(str(factor)),
        rounding=Decimal(rounding),
        category_id=category,
    )


# Reference units: factor = 1. Bigger units: factor = 1/factor_inv. Smaller: factor > 1.
UNITS = _uom("Units", Decimal(1), rounding="1.0")
DOZEN = _uom(
    "Dozens", Decimal(1) / Decimal(12), rounding="1.0"
)  # bigger, factor_inv 12
SCORE = _uom("Score", Decimal(1) / Decimal(20), rounding="1.0")  # bigger, 20-pack
KG = _uom("kg", Decimal(1), rounding="0.01", category="weight")
GRAM = _uom(
    "g", Decimal(1000), rounding="1", category="weight"
)  # smaller, gram rounding 1


def test_dozen_is_exactly_twelve_units():
    assert convert_quantity(Decimal(1), DOZEN, UNITS) == Decimal(12)


def test_convert_quantity_rounds_up():
    # 2 Units into 20-packs = 0.1 packs, which must round UP to 1 (not 0).
    assert convert_quantity(Decimal(2), UNITS, SCORE) == Decimal(1)


def test_grams_to_kg_rounds_up():
    # 1234 g = 1.234 kg → round UP to the TARGET (kg) rounding 0.01 → 1.24.
    assert convert_quantity(Decimal(1234), GRAM, KG) == Decimal("1.24")


def test_convert_quantity_same_uom_is_identity():
    assert convert_quantity(Decimal(5), UNITS, UNITS) == Decimal(5)


def test_convert_quantity_zero_returns_zero():
    assert convert_quantity(Decimal(0), DOZEN, UNITS) == Decimal(0)


def test_convert_cross_category_raises():
    with pytest.raises(HTTPException) as exc:
        convert_quantity(Decimal(1), UNITS, KG)
    assert exc.value.status_code == 422


def test_convert_quantity_raise_if_failure_false_returns_input():
    assert convert_quantity(Decimal(5), UNITS, KG, raise_if_failure=False) == Decimal(5)


def test_convert_price_never_rounds():
    # 10 per Dozen → per Unit = 10/12, kept unrounded (not 0.83).
    result = convert_price(Decimal(10), DOZEN, UNITS)
    assert result == Decimal(10) * (Decimal(1) / Decimal(12))
    assert result != Decimal("0.83")


def test_convert_price_cross_category_returns_input():
    assert convert_price(Decimal(5), UNITS, KG) == Decimal(5)
