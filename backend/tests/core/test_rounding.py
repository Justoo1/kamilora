"""D-9 `float_round` — round-to-arbitrary-multiple, rounding-method aware.

Pins the semantics product-context.md §10 D-9 requires (and that both UoM
conversion — §4.15 / PROD-101c — and the Phase-2 pricing engine depend on).
Naive `round()` is NOT acceptable: the multiple is arbitrary (0.5, 20, 1.0),
not a power of ten.
"""

from decimal import Decimal

from core.rounding import float_round


def test_half_up_is_the_default_method():
    # D-9 pinned case: 4500 - 42.328745867% = 2595.206435985 → round 1.00 = 2595
    result = float_round(Decimal("2595.206435985"), precision_rounding=Decimal("1.00"))
    assert result == Decimal("2595")


def test_half_up_ties_round_away_from_zero():
    assert float_round(Decimal("2.5"), precision_rounding=Decimal("1")) == Decimal("3")
    assert float_round(Decimal("-2.5"), precision_rounding=Decimal("1")) == Decimal(
        "-3"
    )


def test_up_rounds_away_from_zero_to_multiple():
    # 2 Units → a 20-pack ("Score", rounding 1.0): 0.1 packs rounds UP to 1, not 0.
    assert float_round(
        Decimal("0.1"), precision_rounding=Decimal("1.0"), rounding_method="UP"
    ) == Decimal("1")


def test_up_respects_non_integer_multiple():
    # 1234 g → 1.234 kg, rounded UP to kg rounding 0.01 → 1.24 kg.
    assert float_round(
        Decimal("1.234"), precision_rounding=Decimal("0.01"), rounding_method="UP"
    ) == Decimal("1.24")


def test_up_leaves_exact_multiples_untouched():
    # An exact multiple must NOT be bumped up (no spurious 2 → 3).
    assert float_round(
        Decimal("2"), precision_rounding=Decimal("1.0"), rounding_method="UP"
    ) == Decimal("2")


def test_zero_precision_returns_value_unchanged():
    assert float_round(Decimal("1.23"), precision_rounding=Decimal("0")) == Decimal(
        "1.23"
    )
