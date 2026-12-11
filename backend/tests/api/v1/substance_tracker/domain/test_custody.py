"""Chain-of-custody arithmetic (spec 4.3).

Each test names the legacy behaviour it changes, because the legacy module's
guards were not merely absent — several were written and then commented out,
which means somebody already knew they were needed.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from api.v1.substance_tracker.domain.custody import (
    DeaSchedule,
    SubstanceKind,
    UsageFact,
    compute_balance,
    validate_checkout,
    validate_dea_schedule,
    validate_withdrawal_against_balance,
)
from api.v1.substance_tracker.domain.errors import DomainError

OUT = datetime(2026, 5, 4, 9, 0)
BACK = OUT + timedelta(hours=2)


def usage(start: str, end: str | None, *, returned: bool = True) -> UsageFact:
    return UsageFact(
        usage_id=uuid4(),
        datetime_out=OUT,
        starting_weight=Decimal(start),
        ending_weight=Decimal(end) if end is not None else None,
        datetime_in=BACK if returned and end is not None else None,
    )


# ── The ledger ────────────────────────────────────────────────────────────────


def test_a_substance_with_no_usage_has_everything_left():
    balance = compute_balance(amount_received=Decimal("100"), usages=[])
    assert balance.amount_remaining == Decimal("100.0000")
    assert balance.total_removed == Decimal("0.0000")
    assert balance.open_checkouts == 0


def test_removal_is_the_weight_difference():
    balance = compute_balance(
        amount_received=Decimal("100"), usages=[usage("50", "42.5")]
    )
    assert balance.total_removed == Decimal("7.5000")
    assert balance.amount_remaining == Decimal("92.5000")


def test_removals_accumulate():
    balance = compute_balance(
        amount_received=Decimal("100"),
        usages=[usage("50", "45"), usage("45", "40"), usage("40", "38.25")],
    )
    assert balance.total_removed == Decimal("11.7500")
    assert balance.amount_remaining == Decimal("88.2500")


def test_an_open_checkout_removes_nothing_yet():
    """Nothing is known to have been consumed until the container comes back
    and is weighed."""
    balance = compute_balance(
        amount_received=Decimal("100"), usages=[usage("50", None)]
    )
    assert balance.total_removed == Decimal("0.0000")
    assert balance.amount_remaining == Decimal("100.0000")


def test_an_open_checkout_is_counted_and_reported():
    """The legacy log could not tell "still out" from "returned having used
    nothing" — both contributed zero and looked identical."""
    balance = compute_balance(
        amount_received=Decimal("100"),
        usages=[usage("50", None), usage("50", "50"), usage("50", None)],
    )
    assert balance.open_checkouts == 2


def test_the_balance_does_not_depend_on_a_study():
    """The legacy compute was `@api.depends('study_ids')`, so usage recorded
    before a substance was attached to a study was invisible to it — and the
    substance reported its full received amount however much had been used.
    `compute_balance` cannot make that mistake: it takes no study at all."""
    balance = compute_balance(amount_received=Decimal("10"), usages=[usage("10", "4")])
    assert balance.amount_remaining == Decimal("4.0000")


def test_an_overdrawn_ledger_is_reported_not_clamped():
    """A negative balance is a real discrepancy somebody has to explain.
    Clamping it to zero is how it stays unexplained."""
    balance = compute_balance(amount_received=Decimal("5"), usages=[usage("10", "2")])
    assert balance.amount_remaining == Decimal("-3.0000")
    assert balance.is_overdrawn is True


def test_a_healthy_ledger_is_not_flagged():
    balance = compute_balance(amount_received=Decimal("5"), usages=[usage("5", "4")])
    assert balance.is_overdrawn is False


def test_no_received_amount_is_treated_as_zero():
    balance = compute_balance(amount_received=None, usages=[])
    assert balance.amount_received == Decimal("0.0000")


def test_weights_keep_four_places():
    """Milligram work needs them, and the legacy fields were floats — which is
    how a reconciliation ends up out by 0.0001 g with nobody able to say why."""
    balance = compute_balance(
        amount_received=Decimal("1"), usages=[usage("0.5", "0.4999")]
    )
    assert balance.total_removed == Decimal("0.0001")


# ── Checkout validation ───────────────────────────────────────────────────────


def test_a_container_cannot_come_back_heavier():
    with pytest.raises(DomainError) as exc:
        validate_checkout(
            datetime_out=OUT,
            datetime_in=BACK,
            starting_weight=Decimal("10"),
            ending_weight=Decimal("11"),
        )
    assert exc.value.code == "custody.weight_increased"


def test_a_container_cannot_be_returned_before_it_left():
    with pytest.raises(DomainError) as exc:
        validate_checkout(
            datetime_out=BACK,
            datetime_in=OUT,
            starting_weight=Decimal("10"),
            ending_weight=Decimal("9"),
        )
    assert exc.value.code == "custody.returned_before_removed"


def test_negative_weights_are_rejected():
    with pytest.raises(DomainError) as exc:
        validate_checkout(
            datetime_out=OUT,
            datetime_in=None,
            starting_weight=Decimal("-1"),
            ending_weight=None,
        )
    assert exc.value.code == "custody.negative_weight"


def test_an_open_checkout_is_valid():
    validate_checkout(
        datetime_out=OUT,
        datetime_in=None,
        starting_weight=Decimal("10"),
        ending_weight=None,
    )


def test_returning_the_full_weight_is_valid():
    """Taking a container out and putting it back untouched is ordinary."""
    validate_checkout(
        datetime_out=OUT,
        datetime_in=BACK,
        starting_weight=Decimal("10"),
        ending_weight=Decimal("10"),
    )


# ── The guard the legacy module commented out ─────────────────────────────────


def test_a_withdrawal_beyond_the_remaining_amount_is_refused():
    """This guard exists in the legacy source, commented out, in all four
    models — which is why their remaining amounts could go negative in
    silence."""
    balance = compute_balance(amount_received=Decimal("10"), usages=[])
    with pytest.raises(DomainError) as exc:
        validate_withdrawal_against_balance(
            balance=balance, amount_removed=Decimal("11")
        )
    assert exc.value.code == "custody.insufficient_quantity"
    assert exc.value.status_hint == 409


def test_a_withdrawal_of_exactly_the_remainder_is_allowed():
    balance = compute_balance(amount_received=Decimal("10"), usages=[])
    validate_withdrawal_against_balance(balance=balance, amount_removed=Decimal("10"))


def test_a_zero_withdrawal_is_always_allowed():
    """Returning a container untouched must not be blocked by an already
    overdrawn ledger, or the discrepancy can never be worked through."""
    balance = compute_balance(amount_received=Decimal("1"), usages=[usage("5", "0")])
    validate_withdrawal_against_balance(balance=balance, amount_removed=Decimal("0"))


# ── Controlled substances ─────────────────────────────────────────────────────


def test_a_controlled_substance_must_have_a_schedule():
    with pytest.raises(DomainError) as exc:
        validate_dea_schedule(kind=SubstanceKind.controlled, dea_schedule=None)
    assert exc.value.code == "custody.dea_schedule_required"


def test_nothing_else_may_have_a_schedule():
    """A reagent with a DEA schedule is a data-entry error that would put it in
    the wrong regulatory bucket."""
    with pytest.raises(DomainError) as exc:
        validate_dea_schedule(kind=SubstanceKind.reagent, dea_schedule=DeaSchedule.ii)
    assert exc.value.code == "custody.dea_schedule_not_applicable"


def test_a_scheduled_controlled_substance_is_valid():
    validate_dea_schedule(kind=SubstanceKind.controlled, dea_schedule=DeaSchedule.ii)
