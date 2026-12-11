"""The revenue engine (spec 5.3), including the three legacy defects.

Defect 1 (credit notes added rather than subtracted) is covered here at the pure
level by ``test_credit_note_subtracts``; the end-to-end version against real
``accounting`` records lands in Phase 3.

Defect 2 (non-invoice journal entries counted) has no test here on purpose:
``InvoiceFact`` cannot represent a payment or a transfer, so the defect is
excluded by the type rather than by a branch. It is tested at the query, in
``services/accounting_bridge.py``.

Defect 3 (stale cached totals) is structural -- nothing in this module caches --
and is tested at the service layer, where the caching used to live.
"""

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from api.v1.study_radar.domain.errors import DomainError
from api.v1.study_radar.domain.revenue import (
    ExperimentalWindow,
    InvoiceFact,
    StatusFact,
    compute_revenue,
    percent_complete,
    signed_invoiced_total,
)

# The seeded ladder, matching the legacy data: percentages sum to 100 across
# uninitiated -> draft_report_delivered.
LADDER = [
    StatusFact(uuid4(), "new", 1, Decimal("0")),
    StatusFact(uuid4(), "negotiation", 2, Decimal("0")),
    StatusFact(uuid4(), "uninitiated", 4, Decimal("10")),
    StatusFact(uuid4(), "protocol_issued", 5, Decimal("30")),
    StatusFact(uuid4(), "experimental", 6, Decimal("35")),
    StatusFact(uuid4(), "report_typing", 7, Decimal("10")),
    StatusFact(uuid4(), "unaudited_draft_report_delivered", 8, Decimal("10")),
    StatusFact(uuid4(), "draft_report_delivered", 9, Decimal("5")),
    StatusFact(uuid4(), "final_report_delivered", 10, Decimal("0")),
]

AS_OF = date(2026, 6, 15)


# ── percent_complete ──────────────────────────────────────────────────────────


def test_no_status_earns_nothing():
    assert percent_complete(
        LADDER, current_status_sequence=None, as_of=AS_OF
    ) == Decimal("0.00")


def test_earlier_statuses_count_in_full():
    """At report_typing (sequence 7): 10 + 30 + 35 earned, its own 10 not yet."""
    assert percent_complete(LADDER, current_status_sequence=7, as_of=AS_OF) == Decimal(
        "75.00"
    )


def test_experimental_with_no_window_earns_only_the_stages_before_it():
    assert percent_complete(LADDER, current_status_sequence=6, as_of=AS_OF) == Decimal(
        "40.00"
    )


def test_experimental_prorates_by_elapsed_days():
    """Half way through a 10-day in-life window, half of its 35% is earned."""
    window = ExperimentalWindow(
        estimated_start=date(2026, 6, 10), estimated_completion=date(2026, 6, 20)
    )
    # 40 already earned, plus 5/10 of 35 = 17.5
    assert percent_complete(
        LADDER,
        current_status_sequence=6,
        experimental_window=window,
        as_of=AS_OF,
    ) == Decimal("57.50")


def test_experimental_before_it_starts_earns_no_slice():
    window = ExperimentalWindow(
        estimated_start=date(2026, 7, 1), estimated_completion=date(2026, 7, 20)
    )
    assert percent_complete(
        LADDER, current_status_sequence=6, experimental_window=window, as_of=AS_OF
    ) == Decimal("40.00")


def test_experimental_past_its_window_earns_the_whole_slice_not_more():
    window = ExperimentalWindow(
        estimated_start=date(2026, 1, 1), estimated_completion=date(2026, 2, 1)
    )
    assert percent_complete(
        LADDER, current_status_sequence=6, experimental_window=window, as_of=AS_OF
    ) == Decimal("75.00")


def test_actual_start_overrides_estimated_start_as_the_clock_origin():
    """A stage that started late has earned less than the plan implies."""
    window = ExperimentalWindow(
        estimated_start=date(2026, 6, 1),
        estimated_completion=date(2026, 6, 21),
        actual_start=date(2026, 6, 11),
    )
    # span 20 days, elapsed from the actual start is 4 -> 4/20 of 35 = 7
    assert percent_complete(
        LADDER, current_status_sequence=6, experimental_window=window, as_of=AS_OF
    ) == Decimal("47.00")


def test_same_day_experimental_window_awards_in_full_once_started():
    window = ExperimentalWindow(
        estimated_start=date(2026, 6, 15), estimated_completion=date(2026, 6, 15)
    )
    assert percent_complete(
        LADDER, current_status_sequence=6, experimental_window=window, as_of=AS_OF
    ) == Decimal("75.00")


def test_percentages_summing_past_100_are_clamped():
    """A misconfigured ladder is a data-quality finding (spec 9.10), but it must
    not produce revenue above the study's value in the meantime."""
    broken = [
        StatusFact(uuid4(), "a", 1, Decimal("80")),
        StatusFact(uuid4(), "b", 2, Decimal("80")),
        StatusFact(uuid4(), "c", 3, Decimal("0")),
    ]
    assert percent_complete(broken, current_status_sequence=3, as_of=AS_OF) == Decimal(
        "100.00"
    )


# ── signed_invoiced_total ─────────────────────────────────────────────────────


def test_invoices_add():
    invoices = [
        InvoiceFact("out_invoice", Decimal("1000.00")),
        InvoiceFact("out_invoice", Decimal("250.50")),
    ]
    assert signed_invoiced_total(invoices) == Decimal("1250.50")


def test_credit_note_subtracts():
    """Legacy defect 1: check_payments() returned amount_total for every linked
    move, so a credit note *increased* revenue_invoiced."""
    invoices = [
        InvoiceFact("out_invoice", Decimal("1000.00")),
        InvoiceFact("out_refund", Decimal("400.00")),
    ]
    assert signed_invoiced_total(invoices) == Decimal("600.00")


def test_credit_notes_can_take_the_total_negative():
    """Over-crediting is unusual but real, and must not be clamped to zero --
    that would hide the error from the WIP report."""
    invoices = [
        InvoiceFact("out_invoice", Decimal("100.00")),
        InvoiceFact("out_refund", Decimal("250.00")),
    ]
    assert signed_invoiced_total(invoices) == Decimal("-150.00")


def test_no_invoices_totals_zero():
    assert signed_invoiced_total([]) == Decimal("0.00")


# ── compute_revenue ───────────────────────────────────────────────────────────


def test_recognition_and_variance():
    result = compute_revenue(
        study_value=Decimal("100000.00"),
        percent_complete=Decimal("75.00"),
        invoiced_total=Decimal("60000.00"),
    )
    assert result.revenue_recognized == Decimal("75000.00")
    assert result.revenue_invoiced == Decimal("60000.00")
    assert result.revenue_variance == Decimal("15000.00")


def test_positive_variance_is_wip_not_deferred():
    result = compute_revenue(
        study_value=Decimal("100.00"),
        percent_complete=Decimal("50.00"),
        invoiced_total=Decimal("10.00"),
    )
    assert result.wip == Decimal("40.00")
    assert result.deferred == Decimal("0")


def test_negative_variance_is_deferred_and_reported_positive():
    result = compute_revenue(
        study_value=Decimal("100.00"),
        percent_complete=Decimal("50.00"),
        invoiced_total=Decimal("90.00"),
    )
    assert result.revenue_variance == Decimal("-40.00")
    assert result.wip == Decimal("0")
    assert result.deferred == Decimal("40.00")


def test_rounding_is_half_up_at_two_places():
    """Money is Decimal end to end; the legacy system used floats for study
    value and revenue."""
    result = compute_revenue(
        study_value=Decimal("100.00"),
        percent_complete=Decimal("33.335"),
        invoiced_total=Decimal("0"),
    )
    assert result.revenue_recognized == Decimal("33.34")


def test_percent_outside_range_is_rejected():
    with pytest.raises(DomainError) as exc:
        compute_revenue(
            study_value=Decimal("1"),
            percent_complete=Decimal("101"),
            invoiced_total=Decimal("0"),
        )
    assert exc.value.code == "revenue.percent_out_of_range"
