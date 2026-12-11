"""Server-side downsampling: choosing a time bucket for a chart window.

The read contract is "give me at most N points for this window", never "give
me every row". One month of 5-minute samples is ~8,640 points per sensor; a
chart is ~1,100 CSS px wide, so at 2x DPR everything past ~2,000 points is
drawn on top of itself and is literally invisible. The legacy dashboard shipped
all 8,640 and the microservice papered over it with a hardcoded ``size=3000``
that silently truncated instead.
"""

from __future__ import annotations

from datetime import datetime, timedelta

#: Buckets we will snap to, ascending. Round numbers only — a 7-minute bucket
#: is arithmetically fine and reads as a bug on an axis label.
BUCKET_LADDER: tuple[timedelta, ...] = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=15),
    timedelta(minutes=30),
    timedelta(hours=1),
    timedelta(hours=3),
    timedelta(hours=6),
    timedelta(hours=12),
    timedelta(days=1),
    timedelta(days=7),
)

DEFAULT_MAX_POINTS = 500
MIN_MAX_POINTS = 1
MAX_MAX_POINTS = 2000

#: Windows wider than this are served from the hourly rollup rather than raw
#: readings (Phase 6). Below it, raw ``date_bin`` answers in single-digit ms.
ROLLUP_THRESHOLD = timedelta(days=14)


def choose_bucket(
    date_from: datetime, date_to: datetime, max_points: int = DEFAULT_MAX_POINTS
) -> timedelta:
    """Smallest ladder bucket that keeps the window under ``max_points``.

    Falls off the top of the ladder for absurd windows (a decade at 500 points
    needs ~7-day buckets, which is the last rung) — in that case we return the
    largest rung and the caller reports ``truncated``.
    """
    max_points = max(MIN_MAX_POINTS, min(max_points, MAX_MAX_POINTS))
    span = date_to - date_from
    if span <= timedelta(0):
        return BUCKET_LADDER[0]

    ideal = span / max_points
    for bucket in BUCKET_LADDER:
        if bucket >= ideal:
            return bucket
    return BUCKET_LADDER[-1]


def point_count(date_from: datetime, date_to: datetime, bucket: timedelta) -> int:
    """How many buckets the window spans — used to flag a truncated response."""
    span = date_to - date_from
    if span <= timedelta(0) or bucket <= timedelta(0):
        return 0
    return int(span / bucket) + 1


def use_rollup(date_from: datetime, date_to: datetime) -> bool:
    """Whether this window should read the hourly rollup instead of raw rows.

    Phase 6. Until the rollup table exists the readings service ignores this
    and always reads raw; the threshold lives here so both sides agree on one
    number when it lands.
    """
    return (date_to - date_from) > ROLLUP_THRESHOLD
