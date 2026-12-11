"""Percent-complete and revenue recognition — the three legacy defects fixed.

Legacy formula (spec 5.3):

    percent_complete   = the percentage of every status sequenced before the
                         current one, plus a pro-rata slice of Experimental
                         by elapsed days between its estimated start and
                         estimated completion
    revenue_recognized = study_value * percent_complete / 100
    revenue_invoiced   = the sum of invoice totals for the study
    revenue_variance   = revenue_recognized - revenue_invoiced

and then ``variance > 0`` is WIP (earned, unbilled), ``variance < 0`` is
deferred revenue (billed, unearned).

The three defects this module exists to fix:

1. **Credit notes were added, not subtracted.** ``check_payments()`` returned
   ``amount_total`` for every move linked to the study, so a credit note
   *increased* ``revenue_invoiced``. Here ``InvoiceFact.signed_amount`` carries
   the sign, derived from the document type.
2. **Non-invoice journal entries were counted.** The legacy study-to-document
   link was a generic "any accounting document" relation, so payments and
   transfers inflated the total. There is no filtering branch in this module to
   get wrong: ``InvoiceFact`` can only be constructed for a customer invoice or
   credit note, and ``services/accounting_bridge.py`` is the single place that
   builds them.
3. **Cached totals went stale.** Nothing here is cached. Callers recompute on
   read; the only persistence is ``sr_recognition_snapshot``, written once per
   report run and never updated.

Everything is ``Decimal``. The legacy system used Python floats for study value
and revenue, and it shows.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from .errors import DomainError

TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0")
HUNDRED = Decimal("100")

# The status whose percentage is prorated by elapsed time rather than awarded
# all-at-once. Keyed on the stable code, never the display name — the legacy
# code matched `status.name like 'Experimental'`, which breaks under
# translation or a rename (spec 9.5).
EXPERIMENTAL_CODE = "experimental"


def money(value: Decimal) -> Decimal:
    """Quantize to 2dp, half-up. The one rounding rule in the module."""
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class StatusFact:
    """A status as the revenue engine sees it."""

    status_id: object
    code: str
    sequence: int
    percentage: Decimal


@dataclass(frozen=True)
class ExperimentalWindow:
    """The dates that prorate the Experimental stage.

    ``actual_start`` is preferred over ``estimated_start`` as the clock's
    origin when the stage has actually begun; the span it is measured against
    is always the estimated one, because that is the plan the percentage was
    agreed against.
    """

    estimated_start: date | None
    estimated_completion: date | None
    actual_start: date | None = None


@dataclass(frozen=True)
class InvoiceFact:
    """A posted customer invoice or credit note attached to a study.

    Only ``out_invoice`` and ``out_refund`` exist here by construction — the
    fix for defect 2 lives at the query, not in a branch below.
    """

    invoice_type: Literal["out_invoice", "out_refund"]
    amount_total: Decimal

    @property
    def sign(self) -> int:
        """+1 for an invoice, -1 for a credit note. Defect 1, fixed."""
        return -1 if self.invoice_type == "out_refund" else 1

    @property
    def signed_amount(self) -> Decimal:
        return self.amount_total * self.sign


@dataclass(frozen=True)
class RevenueResult:
    study_value: Decimal
    percent_complete: Decimal
    revenue_recognized: Decimal
    revenue_invoiced: Decimal
    revenue_variance: Decimal
    wip: Decimal
    deferred: Decimal


def _experimental_fraction(window: ExperimentalWindow, as_of: date) -> Decimal:
    """How much of the Experimental stage has elapsed, in [0, 1].

    Returns 0 when the window is unusable (either estimate missing) rather than
    raising: a study part-way through configuration should still report a
    percentage, it just gets no credit for the in-life stage yet.
    """
    if window.estimated_start is None or window.estimated_completion is None:
        return ZERO

    span_days = (window.estimated_completion - window.estimated_start).days
    if span_days <= 0:
        # A same-day or inverted window: the stage is either instantaneous or
        # misconfigured. Award it in full once it has started, nothing before.
        started = window.actual_start or window.estimated_start
        return Decimal(1) if as_of >= started else ZERO

    origin = window.actual_start or window.estimated_start
    elapsed_days = (as_of - origin).days
    if elapsed_days <= 0:
        return ZERO
    if elapsed_days >= span_days:
        return Decimal(1)
    return Decimal(elapsed_days) / Decimal(span_days)


def percent_complete(
    statuses: Sequence[StatusFact],
    *,
    current_status_sequence: int | None,
    experimental_window: ExperimentalWindow | None = None,
    as_of: date,
) -> Decimal:
    """Percentage of the study earned as of ``as_of``.

    Every status sequenced strictly before the current one counts in full. If
    the current status is Experimental, it additionally earns a pro-rata slice
    of its own percentage. A study with no derivable status earns nothing.
    """
    if current_status_sequence is None:
        return ZERO

    earned = sum(
        (s.percentage for s in statuses if s.sequence < current_status_sequence),
        ZERO,
    )

    current = next((s for s in statuses if s.sequence == current_status_sequence), None)
    if current is not None and current.code == EXPERIMENTAL_CODE:
        window = experimental_window or ExperimentalWindow(None, None)
        earned += current.percentage * _experimental_fraction(window, as_of)

    # Percentages that sum past 100 are a configuration error the data-quality
    # screen reports (spec 9.10); clamping here keeps revenue sane meanwhile.
    return min(earned, HUNDRED).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def signed_invoiced_total(invoices: Iterable[InvoiceFact]) -> Decimal:
    """Sum invoices and credit notes with their signs. Defect 1, fixed."""
    return money(sum((inv.signed_amount for inv in invoices), ZERO))


def compute_revenue(
    *,
    study_value: Decimal,
    percent_complete: Decimal,
    invoiced_total: Decimal,
) -> RevenueResult:
    """Combine the pieces into the numbers finance reads."""
    if percent_complete < ZERO or percent_complete > HUNDRED:
        raise DomainError(
            "revenue.percent_out_of_range",
            f"percent_complete must be within 0..100, got {percent_complete}",
            status_hint=422,
        )

    recognized = money(study_value * percent_complete / HUNDRED)
    invoiced = money(invoiced_total)
    variance = money(recognized - invoiced)

    return RevenueResult(
        study_value=money(study_value),
        percent_complete=percent_complete,
        revenue_recognized=recognized,
        revenue_invoiced=invoiced,
        revenue_variance=variance,
        wip=variance if variance > ZERO else ZERO,
        deferred=-variance if variance < ZERO else ZERO,
    )


@dataclass(frozen=True)
class WipPostingPlan:
    """What a WIP/deferred-revenue rebalance needs to post, in one combined
    entry — or nothing, if the ledger already matches.

    Deliberately single-account: this port has no "invoice to a liability
    account" feature anywhere in `sales`/`accounting` (every customer invoice
    is just a total, read uniformly by `accounting_bridge.py`), so there is
    only ever one WIP account and one deferred account in play, not the
    legacy system's per-account tracking. `wip`/`deferred` on `RevenueResult`
    are already the single source of truth the WIP & Deferred Revenue report
    shows (`services/reports/wip_deferred.py`) — this just targets the ledger
    at the same two numbers, so a posted entry and the report can never
    disagree by construction.
    """

    wip_delta: Decimal
    deferred_delta: Decimal
    #: Net amount CREDITED to revenue (negative means net debited — a
    #: reversal). This is always the balancing leg: it is derived from
    #: ``wip_delta``/``deferred_delta``, never set independently.
    revenue_delta: Decimal

    @property
    def is_noop(self) -> bool:
        return self.wip_delta == ZERO and self.deferred_delta == ZERO


def plan_wip_posting(
    *,
    target_wip: Decimal,
    booked_wip: Decimal,
    target_deferred: Decimal,
    booked_deferred: Decimal,
) -> WipPostingPlan:
    """What changed since the last posting, and what revenue amount balances
    it. ``booked_wip``/``booked_deferred`` are the net already posted for
    this study (summed from its own `sr_study_wip_entries` rows) — a rerun
    with nothing new to post returns a no-op plan, never a zero-amount entry.

    The invariant that makes this correct, worth having explicit rather than
    trusting the arithmetic by eye: ``revenue_delta`` always equals
    ``wip_delta − deferred_delta``. Summed over every entry ever posted for
    a study, the deltas telescope to ``target_wip − target_deferred``, which
    is exactly ``revenue_variance`` (`compute_revenue`'s own identity). Add
    the revenue account's balance from customer invoices themselves (which
    post the full invoiced amount there directly, outside this module) and
    the account's total reads ``revenue_variance + revenue_invoiced =
    revenue_recognized`` — the one number the whole report exists to show.
    This holds only when invoices actually post to this same
    ``default_revenue_account_id``; a study invoiced to a different income
    account would need its own reconciliation, which this module does not
    attempt.
    """
    wip_delta = money(target_wip - booked_wip)
    deferred_delta = money(target_deferred - booked_deferred)

    # WIP debited / deferred credited when a delta is positive (more earned,
    # unbilled work; more billed, unearned revenue); the opposite leg when
    # negative. Revenue is whichever side balances the other two.
    debit_total = (wip_delta if wip_delta > ZERO else ZERO) + (
        -deferred_delta if deferred_delta < ZERO else ZERO
    )
    credit_total = (-wip_delta if wip_delta < ZERO else ZERO) + (
        deferred_delta if deferred_delta > ZERO else ZERO
    )
    revenue_delta = money(debit_total - credit_total)

    return WipPostingPlan(
        wip_delta=wip_delta, deferred_delta=deferred_delta, revenue_delta=revenue_delta
    )
