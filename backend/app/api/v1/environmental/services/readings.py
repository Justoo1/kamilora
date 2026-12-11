"""Reading the time series.

Nothing here ships raw rows to a client. ``series()`` aggregates with Postgres
``date_bin`` into a server-chosen bucket; the table and export paths refuse an
over-large window rather than truncating it.

The legacy did the opposite on both counts. Its chart endpoint returned every
row as parallel ``data``/``labels`` arrays — one month at 5-minute sampling is
~8,640 points per sensor, ~1 MB of JSON, drawn onto a canvas ~1,100 px wide,
so everything past ~2,000 points was painted on top of itself. And its PDF
asked for ``page=1&size=3000`` and silently cut whatever came after, which
made every report over about two days wrong in a way that still looked
plausible.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Float, and_, func, literal_column, select
from sqlalchemy.orm import Query, Session

from core.validators import field_error

from ..domain.buckets import (
    DEFAULT_MAX_POINTS,
    MAX_MAX_POINTS,
    MIN_MAX_POINTS,
    choose_bucket,
    point_count,
)
from ..domain.enums import CANONICAL_UNITS, DEFAULT_CHART_METRICS, Metric
from ..models import Reading

#: Hard ceiling on rows a tabular or exported view will assemble. Past this we
#: answer 422 with the real count and a suggestion, because a truncated GLP
#: record is worse than a refused one — the reader cannot tell it is partial.
MAX_REPORT_ROWS = 20_000

#: date_bin needs a fixed origin so buckets line up across requests. Any
#: constant works; this one is a Monday at midnight UTC, which makes weekly
#: buckets fall on week boundaries people recognise.
BUCKET_ORIGIN = "1900-01-01 00:00:00+00"


def _validate_window(date_from: datetime, date_to: datetime) -> None:
    if date_from >= date_to:
        raise field_error("date_to", "Range end must be after Range start.")


def series(
    db: Session,
    *,
    company_id: UUID,
    device_id: UUID,
    date_from: datetime,
    date_to: datetime,
    metrics: list[Metric] | None = None,
    max_points: int = DEFAULT_MAX_POINTS,
) -> dict:
    """Downsampled series, one entry per metric.

    Returns ``min``/``max``/``avg`` per bucket, not just ``avg``. That is not
    decoration: an excursion is a spike, and averaging a 5-minute spike into a
    6-hour bucket is exactly how you would lose the one reading the chart
    exists to show. The alarm overlay draws the min/max band.
    """
    _validate_window(date_from, date_to)
    max_points = max(MIN_MAX_POINTS, min(max_points, MAX_MAX_POINTS))

    bucket = choose_bucket(date_from, date_to, max_points)
    buckets_in_window = point_count(date_from, date_to, bucket)

    bucket_expr = func.date_bin(
        bucket, Reading.reading_at, literal_column(f"TIMESTAMPTZ '{BUCKET_ORIGIN}'")
    ).label("bucket")

    conditions = [
        Reading.company_id == company_id,
        Reading.device_id == device_id,
        Reading.reading_at >= date_from,
        Reading.reading_at < date_to,
    ]
    if metrics:
        conditions.append(Reading.metric.in_(metrics))

    stmt = (
        select(
            Reading.metric,
            bucket_expr,
            func.avg(Reading.value).cast(Float).label("avg"),
            func.min(Reading.value).label("min"),
            func.max(Reading.value).label("max"),
            func.count().label("n"),
        )
        .where(and_(*conditions))
        .group_by(Reading.metric, bucket_expr)
        .order_by(Reading.metric, bucket_expr)
    )

    by_metric: dict[Metric, list[dict]] = {}
    for metric, bucket_at, avg, minimum, maximum, n in db.execute(stmt):
        by_metric.setdefault(metric, []).append(
            {
                "t": bucket_at,
                "avg": float(avg) if avg is not None else None,
                "min": float(minimum) if minimum is not None else None,
                "max": float(maximum) if maximum is not None else None,
                "n": n,
            }
        )

    return {
        "bucket_seconds": int(bucket.total_seconds()),
        # Always "raw" today. The hourly rollup (Phase 6) will flip this for
        # wide windows; the shape stays identical so the frontend never
        # branches, but a support question stays answerable.
        "source": "raw",
        # True when even the widest bucket could not get under max_points — the
        # client is seeing a coarser view than it asked for, and should be told.
        "truncated": buckets_in_window > max_points,
        # Ordered by what the caller asked for, falling back to the module's
        # own display order — NOT alphabetically. Temperature is the metric
        # anyone opens this page for; sorting by name buried it under
        # "Light intensity" and "Relative humidity", on screen and in the PDF.
        "series": [
            {
                "metric": metric,
                "unit": CANONICAL_UNITS[metric],
                "points": by_metric[metric],
            }
            for metric in (metrics or list(DEFAULT_CHART_METRICS))
            if metric in by_metric
        ]
        # Anything present but not in the requested order (a caller passing an
        # explicit subset, say) still gets returned rather than dropped.
        + [
            {
                "metric": metric,
                "unit": CANONICAL_UNITS[metric],
                "points": points,
            }
            for metric, points in by_metric.items()
            if metric not in (metrics or list(DEFAULT_CHART_METRICS))
        ],
    }


def latest(
    db: Session, *, company_id: UUID, device_ids: list[UUID]
) -> dict[UUID, list[dict]]:
    """Most recent reading per (device, metric).

    One query with a window function rather than one per device — the dashboard
    asks this for every device on the page at once. ``DISTINCT ON`` is the
    Postgres-native form and reads the composite index's prefix directly.
    """
    if not device_ids:
        return {}

    stmt = (
        select(Reading.device_id, Reading.metric, Reading.reading_at, Reading.value)
        .where(
            Reading.company_id == company_id,
            Reading.device_id.in_(device_ids),
        )
        .distinct(Reading.device_id, Reading.metric)
        .order_by(
            Reading.device_id,
            Reading.metric,
            Reading.reading_at.desc(),
        )
    )

    out: dict[UUID, list[dict]] = {}
    for device_id, metric, reading_at, value in db.execute(stmt):
        out.setdefault(device_id, []).append(
            {
                "metric": metric,
                "unit": CANONICAL_UNITS[metric],
                "reading_at": reading_at,
                "value": float(value),
            }
        )
    return out


def table_query(
    db: Session,
    *,
    company_id: UUID,
    device_id: UUID,
    date_from: datetime,
    date_to: datetime,
    metrics: list[Metric] | None = None,
) -> Query:
    """Raw rows for the numerical table, newest first.

    Returned as a query so the controller paginates in Postgres. The legacy
    fetched up to 3,000 rows and paginated in Python after the fact.

    **Do not paginate this for the table view** — see
    :func:`table_timestamps_query`. One displayed row is one *timestamp*
    carrying every metric, so a LIMIT over these rows cuts through the middle
    of a row.
    """
    _validate_window(date_from, date_to)
    query = db.query(Reading).filter(
        Reading.company_id == company_id,
        Reading.device_id == device_id,
        Reading.reading_at >= date_from,
        Reading.reading_at < date_to,
    )
    if metrics:
        query = query.filter(Reading.metric.in_(metrics))
    return query.order_by(Reading.reading_at.desc(), Reading.metric)


def table_timestamps_query(
    db: Session,
    *,
    company_id: UUID,
    device_id: UUID,
    date_from: datetime,
    date_to: datetime,
    metrics: list[Metric] | None = None,
    ascending: bool = False,
) -> Query:
    """Distinct reading instants in the window, newest first (or oldest first
    with ``ascending``) — the unit the numerical table actually paginates in.

    The table shows one row per timestamp with a column per metric, so the
    page's unit has to be the timestamp. Paginating the underlying
    :func:`table_query` rows instead was wrong in two compounding ways, both
    observed on live data before this existed:

    * ``total`` counted readings while the page rendered timestamps, so a
      3-metric logger reported three times as many rows as the reader could
      ever see — "Showing 1–50 of 288" above 17 rows.
    * A LIMIT landing inside a timestamp split it across the boundary. The
      instant appeared on *both* pages, each time missing the metrics that fell
      on the other side, with nothing marking either row as partial. At the
      shipped page size of 50 this happened on every boundary for any logger
      reporting a number of metrics that does not divide 50 — which was 14,962
      of the 16,023 timestamps recorded in the two days before this was found.

    Grouping rather than ``DISTINCT`` so the count fastapi-pagination wraps
    around this stays a plain cardinality over the composite index's prefix.
    """
    _validate_window(date_from, date_to)
    query = db.query(Reading.reading_at).filter(
        Reading.company_id == company_id,
        Reading.device_id == device_id,
        Reading.reading_at >= date_from,
        Reading.reading_at < date_to,
    )
    if metrics:
        query = query.filter(Reading.metric.in_(metrics))
    order = Reading.reading_at.asc() if ascending else Reading.reading_at.desc()
    return query.group_by(Reading.reading_at).order_by(order)


def rows_at_timestamps(
    db: Session,
    *,
    company_id: UUID,
    device_id: UUID,
    timestamps: list[datetime],
    metrics: list[Metric] | None = None,
) -> list[Reading]:
    """Every reading at the given instants — one page's worth, in full.

    The second half of the paginate-by-timestamp pair: the page decides *which*
    instants, this fetches *all* metrics for each of them, so a rendered row is
    always complete. Bounded by the page size, not by the window.
    """
    if not timestamps:
        return []
    conditions = [
        Reading.company_id == company_id,
        Reading.device_id == device_id,
        Reading.reading_at.in_(timestamps),
    ]
    if metrics:
        conditions.append(Reading.metric.in_(metrics))
    return (
        db.query(Reading)
        .filter(and_(*conditions))
        .order_by(Reading.reading_at.desc(), Reading.metric)
        .all()
    )


def count_in_window(
    db: Session,
    *,
    company_id: UUID,
    device_id: UUID,
    date_from: datetime,
    date_to: datetime,
    metrics: list[Metric] | None = None,
) -> int:
    conditions = [
        Reading.company_id == company_id,
        Reading.device_id == device_id,
        Reading.reading_at >= date_from,
        Reading.reading_at < date_to,
    ]
    if metrics:
        conditions.append(Reading.metric.in_(metrics))
    return db.execute(
        select(func.count()).select_from(Reading).where(and_(*conditions))
    ).scalar_one()


def assert_exportable(
    db: Session,
    *,
    company_id: UUID,
    device_id: UUID,
    date_from: datetime,
    date_to: datetime,
    metrics: list[Metric] | None = None,
) -> int:
    """Refuse an over-large export instead of truncating it.

    An explicit refusal naming the row count and a workable narrower range is
    strictly better than a document that is quietly missing its tail: the
    reader of a truncated GLP report has no way to know it is incomplete.
    """
    _validate_window(date_from, date_to)
    total = count_in_window(
        db,
        company_id=company_id,
        device_id=device_id,
        date_from=date_from,
        date_to=date_to,
        metrics=metrics,
    )
    if total > MAX_REPORT_ROWS:
        span = date_to - date_from
        suggested = max(
            timedelta(hours=1),
            timedelta(seconds=span.total_seconds() * MAX_REPORT_ROWS / total),
        )
        raise HTTPException(
            status_code=422,
            detail={
                "code": "export.too_large",
                "message": (
                    f"That range holds {total:,} readings; the limit is "
                    f"{MAX_REPORT_ROWS:,}. Try a window of about "
                    f"{_humanise(suggested)} or fewer metrics."
                ),
                "rows": total,
                "limit": MAX_REPORT_ROWS,
            },
        )
    return total


def pivot_rows(rows: list[Reading]) -> list[dict]:
    """Group readings into one entry per timestamp, metrics alongside.

    The shape the numerical table and the PDF both render. Grouping here rather
    than in the template keeps it O(rows) — the legacy QWeb template did a
    nested ``t-foreach`` with a ``t-set`` per column, i.e. O(rows x metrics)
    inside the renderer.
    """
    grouped: dict[datetime, dict] = {}
    for row in rows:
        entry = grouped.setdefault(
            row.reading_at,
            {"reading_at": row.reading_at, "measurements": {}},
        )
        entry["measurements"][row.metric.value] = {
            "value": float(row.value),
            "unit": CANONICAL_UNITS[row.metric],
        }
    return sorted(grouped.values(), key=lambda e: e["reading_at"], reverse=True)


def _humanise(delta: timedelta) -> str:
    hours = delta.total_seconds() / 3600
    if hours < 48:
        return f"{hours:.0f} hours"
    return f"{hours / 24:.0f} days"
