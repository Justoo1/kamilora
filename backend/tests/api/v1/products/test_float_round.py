"""PROD-302: `float_round` (D-9) — the §5.3 step-7 rounding primitive.

The pricing engine imports the SHARED foundations helper
(`core.rounding.float_round`, PROD-101c) rather than re-landing a second
implementation; these are the pricing-specific pins, headlined by the D-9
2595 case: 450 × rate 10 = 4500, −42.328745867%, round to multiple 1.00 →
exactly 2595 (naive banker's rounding gives 2594).
"""

from decimal import Decimal

from core.rounding import float_round


def test_pinned_2595_case():
    base = Decimal("450") * Decimal("10")  # 4500 after the ×10 FX rate
    price = base - base * Decimal("42.328745867") / Decimal("100")
    rounded = float_round(price, precision_rounding=Decimal("1.00"))
    assert rounded == Decimal("2595")


def test_half_up_not_bankers():
    # Python's round(2.5) == 2 (banker's); Odoo float_round gives 3.
    assert float_round(Decimal("2.5"), precision_rounding=Decimal("1")) == Decimal("3")
    assert float_round(Decimal("3.5"), precision_rounding=Decimal("1")) == Decimal("4")


def test_arbitrary_multiple():
    assert float_round(Decimal("1.13"), precision_rounding=Decimal("0.05")) == Decimal(
        "1.15"
    )
    assert float_round(Decimal("12.4"), precision_rounding=Decimal("5.0")) == Decimal(
        "10.0"
    )
    assert float_round(Decimal("12.6"), precision_rounding=Decimal("0.5")) == Decimal(
        "12.5"
    )


def test_zero_rounding_is_noop():
    # The `if price_round:` falsy-skip of §5.3 step 7.
    assert float_round(
        Decimal("123.456789"), precision_rounding=Decimal("0")
    ) == Decimal("123.456789")


def test_negative_value_rounding():
    # Decimal ROUND_HALF_UP resolves ties AWAY FROM ZERO (Odoo's epsilon is
    # sign-aware the same way): -2.5 → -3.
    assert float_round(Decimal("-2.5"), precision_rounding=Decimal("1")) == Decimal(
        "-3"
    )
    assert float_round(Decimal("-2.4"), precision_rounding=Decimal("1")) == Decimal(
        "-2"
    )
