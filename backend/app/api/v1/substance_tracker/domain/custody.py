"""Chain of custody for test articles, reagents and controlled substances.

The legacy ``substance_tracker`` module tracked four structurally identical
entities (test substance, reagent, controlled substance, veterinary medicine),
each with a flat usage log recording a checkout by weight difference. The
arithmetic below is that log's arithmetic, with the things it got wrong fixed:

* **The negative-stock guard was commented out** in all four models, so a
  substance's remaining amount could silently go below zero. Here overdrawing
  is refused.
* **Remaining amount depended on the study link.** The legacy compute was
  ``@api.depends('study_ids')``, so usage entered before a substance was
  attached to a study was invisible to reconciliation. Nothing here reads a
  study at all.
* **An open checkout counted as zero.** A row with no ending weight contributed
  nothing and looked identical to a completed return. It is now a distinct
  state, reported separately, because "out on the bench" and "back on the
  shelf" are different answers to an inspector's question.

Weights are ``Decimal``. The legacy fields were floats, which is how a
reconciliation ends up out by 0.0001 g with nobody able to say where.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from uuid import UUID

from .errors import DomainError

#: Weights are recorded to four places — the legacy test-substance field used
#: ``digits=(12, 4)``, and milligram work needs them.
WEIGHT_PLACES = Decimal("0.0001")
ZERO = Decimal("0")


def weight(value: Decimal) -> Decimal:
    return value.quantize(WEIGHT_PLACES, rounding=ROUND_HALF_UP)


class SubstanceKind(str, Enum):
    """The four registers, which were four near-identical models.

    They are one table with a discriminator because every field, every pick
    list and every custody rule was shared; only the numbering prefix and the
    controlled-substance extras actually differ.
    """

    test_article = "test_article"
    reagent = "reagent"
    controlled = "controlled"
    veterinary = "veterinary"


class DeaSchedule(str, Enum):
    """DEA schedules. New — the legacy model had no schedule field at all."""

    i = "i"
    ii = "ii"
    iii = "iii"
    iv = "iv"
    v = "v"


@dataclass(frozen=True)
class UsageFact:
    """One checkout, as the ledger sees it."""

    usage_id: UUID
    datetime_out: datetime
    starting_weight: Decimal
    ending_weight: Decimal | None
    datetime_in: datetime | None

    @property
    def is_open(self) -> bool:
        """Still out. Distinct from "returned having used nothing"."""
        return self.ending_weight is None

    @property
    def amount_removed(self) -> Decimal:
        """How much left the container on this checkout.

        Zero while the checkout is open: nothing is known to have been consumed
        until the container comes back and is weighed.
        """
        if self.ending_weight is None:
            return ZERO
        return weight(self.starting_weight - self.ending_weight)


@dataclass(frozen=True)
class CustodyBalance:
    amount_received: Decimal
    total_removed: Decimal
    amount_remaining: Decimal
    open_checkouts: int
    #: True when the ledger says more left the container than ever entered it.
    #: Surfaced rather than clamped: a negative balance is a real discrepancy
    #: somebody has to explain, and hiding it is how it stays unexplained.
    is_overdrawn: bool


def compute_balance(
    *, amount_received: Decimal | None, usages: Sequence[UsageFact]
) -> CustodyBalance:
    """Reconcile a substance from its usage log.

    Deliberately takes no study: usage recorded before the substance was linked
    to one still counts, which is the legacy bug this signature prevents.
    """
    received = weight(amount_received or ZERO)
    removed = weight(sum((u.amount_removed for u in usages), ZERO))
    remaining = weight(received - removed)

    return CustodyBalance(
        amount_received=received,
        total_removed=removed,
        amount_remaining=remaining,
        open_checkouts=sum(1 for u in usages if u.is_open),
        is_overdrawn=remaining < ZERO,
    )


def validate_checkout(
    *,
    datetime_out: datetime,
    datetime_in: datetime | None,
    starting_weight: Decimal,
    ending_weight: Decimal | None,
) -> None:
    """Check one usage row is internally coherent.

    The database carries the same two rules as CHECK constraints. They are
    repeated here so the pure layer can be tested without one, and so the
    caller gets a sentence rather than a constraint name.
    """
    if starting_weight < ZERO:
        raise DomainError(
            "custody.negative_weight",
            "starting weight cannot be negative",
            status_hint=422,
        )
    if ending_weight is not None and ending_weight < ZERO:
        raise DomainError(
            "custody.negative_weight",
            "ending weight cannot be negative",
            status_hint=422,
        )
    if ending_weight is not None and ending_weight > starting_weight:
        raise DomainError(
            "custody.weight_increased",
            (
                f"ending weight ({ending_weight}) is greater than the starting "
                f"weight ({starting_weight}); a container cannot gain material "
                "on the bench"
            ),
            status_hint=422,
        )
    if datetime_in is not None and datetime_in < datetime_out:
        raise DomainError(
            "custody.returned_before_removed",
            "the container cannot be returned before it was taken out",
            status_hint=422,
        )


def validate_withdrawal_against_balance(
    *, balance: CustodyBalance, amount_removed: Decimal
) -> None:
    """Refuse a withdrawal the container cannot cover.

    This is the guard that was commented out in every one of the four legacy
    models, which is why their remaining amounts could go negative in silence.
    """
    if amount_removed <= ZERO:
        return
    if amount_removed > balance.amount_remaining:
        raise DomainError(
            "custody.insufficient_quantity",
            (
                f"only {balance.amount_remaining} remains, but {amount_removed} "
                "was recorded as removed; correct the weights or record a receipt"
            ),
            status_hint=409,
            remaining=str(balance.amount_remaining),
            requested=str(amount_removed),
        )


def validate_not_expired(*, expiration_date: date | None, today: date) -> None:
    """Refuse a new withdrawal from a substance past its expiration date.

    Scoped to taking material *out*: ``update_usage`` (closing out or
    correcting an already-open checkout) does not call this, because a
    container validly withdrawn before expiry must still be returnable and
    its weights still correctable after that date passes.
    """
    if expiration_date is not None and expiration_date < today:
        raise DomainError(
            "custody.substance_expired",
            (
                f"This substance expired on {expiration_date.isoformat()} and "
                "cannot be withdrawn."
            ),
            status_hint=409,
        )


def validate_dea_schedule(
    *, kind: SubstanceKind, dea_schedule: DeaSchedule | None
) -> None:
    """A controlled substance has a schedule; nothing else does."""
    if kind is SubstanceKind.controlled and dea_schedule is None:
        raise DomainError(
            "custody.dea_schedule_required",
            "a controlled substance must record its DEA schedule",
            status_hint=422,
        )
    if kind is not SubstanceKind.controlled and dea_schedule is not None:
        raise DomainError(
            "custody.dea_schedule_not_applicable",
            f"a {kind.value} does not carry a DEA schedule",
            status_hint=422,
        )
