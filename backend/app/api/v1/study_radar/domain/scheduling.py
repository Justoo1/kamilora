"""Business-day date arithmetic for the milestone date cascade.

A milestone template line says "this activity finishes N business days after the
previous one, and takes D business days" (spec 4.1). Turning that into real
dates means skipping weekends and company holidays.

Holidays are passed in rather than looked up: the platform has no holiday table
yet, so today every caller passes an empty set, and when one is added only
``services/milestones.py`` changes. That also keeps this module pure and its
tests free of fixtures.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta

from .errors import DomainError

#: Monday is 0 and Sunday is 6, per ``date.weekday()``.
_WEEKEND = frozenset({5, 6})

#: Guards the walk loops below. A single milestone offset in the tens of
#: thousands of days is a data-entry error, not a schedule; without this an
#: unreachable target (every day a holiday) would loop forever.
_MAX_WALK_DAYS = 20_000


def is_business_day(day: date, holidays: frozenset[date] = frozenset()) -> bool:
    return day.weekday() not in _WEEKEND and day not in holidays


def next_business_day(day: date, holidays: frozenset[date] = frozenset()) -> date:
    """The first business day on or after ``day``."""
    cursor = day
    for _ in range(_MAX_WALK_DAYS):
        if is_business_day(cursor, holidays):
            return cursor
        cursor += timedelta(days=1)
    raise DomainError(
        "scheduling.no_business_day",
        f"no business day found within {_MAX_WALK_DAYS} days of {day.isoformat()}",
        status_hint=422,
    )


def add_business_days(start: date, days: int, holidays: Iterable[date] = ()) -> date:
    """Move ``days`` business days from ``start``, in either direction.

    ``days == 0`` returns ``start`` unchanged even if it is a weekend -- the
    caller asked for no movement, and silently snapping to Monday would shift a
    schedule nobody asked to shift. Use :func:`next_business_day` to normalise
    deliberately.
    """
    holiday_set = frozenset(holidays)
    if days == 0:
        return start

    step = timedelta(days=1 if days > 0 else -1)
    remaining = abs(days)
    cursor = start
    walked = 0

    while remaining:
        cursor += step
        walked += 1
        if walked > _MAX_WALK_DAYS:
            raise DomainError(
                "scheduling.walk_exceeded",
                f"could not find {abs(days)} business days from {start.isoformat()} "
                f"within {_MAX_WALK_DAYS} calendar days",
                status_hint=422,
            )
        if is_business_day(cursor, holiday_set):
            remaining -= 1

    return cursor


def business_days_between(start: date, end: date, holidays: Iterable[date] = ()) -> int:
    """Count business days in ``[start, end)``. Negative when ``end < start``."""
    if start == end:
        return 0
    holiday_set = frozenset(holidays)
    sign = 1 if end > start else -1
    lo, hi = (start, end) if sign == 1 else (end, start)

    count = 0
    cursor = lo
    while cursor < hi:
        if is_business_day(cursor, holiday_set):
            count += 1
        cursor += timedelta(days=1)
    return count * sign


def derive_window(
    *,
    previous_completion: date,
    offset_days_from_previous: int,
    duration_days: int,
    holidays: Iterable[date] = (),
) -> tuple[date, date]:
    """The ``(start, completion)`` pair for one cascaded milestone.

    Mirrors the legacy cascade: completion is ``offset`` business days after the
    previous milestone's estimated completion, and start is ``duration`` business
    days before that -- so a duration of 0 makes it a same-day milestone, not an
    inverted one.
    """
    if offset_days_from_previous < 0:
        raise DomainError(
            "scheduling.negative_offset",
            "offset_days_from_previous must be >= 0",
            status_hint=422,
        )
    if duration_days < 0:
        raise DomainError(
            "scheduling.negative_duration",
            "duration_days must be >= 0",
            status_hint=422,
        )

    holiday_set = frozenset(holidays)
    completion = add_business_days(
        previous_completion, offset_days_from_previous, holiday_set
    )
    completion = next_business_day(completion, holiday_set)
    start = add_business_days(completion, -duration_days, holiday_set)
    return start, completion
