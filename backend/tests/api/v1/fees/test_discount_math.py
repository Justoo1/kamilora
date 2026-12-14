"""The discount maths (services.billing.apply_discounts) and structure
matching: pure functions, no database."""

import uuid
from decimal import Decimal
from types import SimpleNamespace

from api.v1.fees.models import DiscountKind
from api.v1.fees.services.billing import (
    BaseLine,
    DiscountRule,
    apply_discounts,
    matching_structure,
)

TUITION = uuid.uuid4()
FEEDING = uuid.uuid4()
D = Decimal


def lines():
    return [
        BaseLine(TUITION, "Tuition", D("1000")),
        BaseLine(FEEDING, "Feeding", D("500")),
    ]


def pct(name, value, item=None):
    return DiscountRule(name, DiscountKind.percent, D(value), item)


def fixed(name, value, item=None):
    return DiscountRule(name, DiscountKind.fixed, D(value), item)


def test_no_discount_is_the_structure():
    out = apply_discounts(lines(), [])
    assert [(ln.price_unit, ln.discount, ln.net) for ln in out] == [
        (D("1000"), D("0"), D("1000")),
        (D("500"), D("0"), D("500")),
    ]
    assert [ln.description for ln in out] == ["Tuition", "Feeding"]


def test_percents_on_the_same_line_add_up_and_go_on_the_invoice_line():
    out = apply_discounts(
        lines(), [pct("Scholarship", "25", TUITION), pct("Sibling", "10")]
    )
    tuition, feeding = out
    assert tuition.discount == D("35") and tuition.net == D("650")
    assert tuition.price_unit == D("1000"), "the price stays; the percent is the line's"
    assert feeding.discount == D("10") and feeding.net == D("450")


def test_percents_are_capped_at_100():
    out = apply_discounts(lines(), [pct("Full", "80"), pct("Staff", "50", TUITION)])
    assert out[0].discount == D("100") and out[0].net == D("0")
    assert out[1].discount == D("80") and out[1].net == D("100")


def test_fixed_on_an_item_lowers_the_price_and_is_named():
    out = apply_discounts(lines(), [fixed("Staff child", "200", TUITION)])
    assert out[0].price_unit == D("800") and out[0].fixed == D("200")
    assert out[0].description == "Tuition — Staff child −200.00"
    assert out[1].price_unit == D("500")


def test_fixed_never_below_zero():
    out = apply_discounts(lines(), [fixed("Bursary", "5000", FEEDING)])
    assert out[1].price_unit == D("0") and out[1].fixed == D("500")
    assert out[0].price_unit == D("1000"), "an item's discount stays on that item"


def test_whole_bill_fixed_is_taken_from_lines_in_order():
    out = apply_discounts(lines(), [fixed("Bursary", "1200")])
    assert [ln.price_unit for ln in out] == [D("0"), D("300")]
    assert out[0].description == "Tuition — Bursary −1000.00"
    assert out[1].description == "Feeding — Bursary −200.00"
    out = apply_discounts(lines(), [fixed("Bursary", "9999")])
    assert sum(ln.net for ln in out) == 0


def test_fixed_then_percent():
    out = apply_discounts(
        lines(),
        [pct("Scholarship", "50", TUITION), fixed("Staff child", "200", TUITION)],
    )
    assert out[0].price_unit == D("800") and out[0].discount == D("50")
    assert out[0].net == D("400")


def test_a_percent_that_leaves_a_fraction_of_a_cent_goes_into_the_price():
    base = [BaseLine(TUITION, "Tuition", D("333.33"))]
    out = apply_discounts(base, [pct("Sibling", "10")])
    assert out[0].discount == D("0")
    assert out[0].price_unit == D("300.00")
    assert out[0].net == D("300.00")
    assert out[0].description == "Tuition — Sibling 10%"


def _structure(level, programme=None):
    return SimpleNamespace(grade_level_id=level, programme_id=programme)


def test_most_specific_structure_wins():
    level, sci, arts = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    general = _structure(level)
    science = _structure(level, sci)
    rows = [general, science]
    assert matching_structure(rows, level, sci) is science
    assert matching_structure(rows, level, arts) is general
    assert matching_structure(rows, level, None) is general
    assert matching_structure([science], level, None) is None
    assert matching_structure(rows, uuid.uuid4(), None) is None
