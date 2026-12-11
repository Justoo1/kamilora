"""CSV export of the numerical data.

Replaces the legacy's "Print Numerical Data" button, which fetched
``?page=1&size=3000`` and silently cut whatever came after — so every report
over about two days was wrong in a way that still looked plausible. Here the
row cap is enforced before a byte is written (see
``readings.assert_exportable``), and an over-large range is refused with its
real row count rather than truncated.

Two properties a GLP export needs that the legacy file did not have:

**It is self-describing.** The logger serial and the room are on every row, so
the file still means something after it has been detached from the screen that
produced it. Redundant, and worth the bytes.

**Timestamps are unambiguous.** Each row carries the UTC instant *and* the
local wall-clock, with the zone named in its own column. The legacy wrote one
naive timestamp whose zone depended on whether a string-identity comparison
happened to hit CPython's interning.
"""

from __future__ import annotations

import csv
import io
from datetime import datetime
from zoneinfo import ZoneInfo

from ..domain.enums import CANONICAL_UNITS, METRIC_LABELS, Metric
from ..models import Reading

#: Column order. Metrics follow in CHART_METRICS order, each as one column
#: headed with its canonical unit.
_BASE_COLUMNS = (
    "timestamp_utc",
    "timestamp_local",
    "timezone",
    "logger_serial",
    "room",
)


def _decimals(metric: Metric) -> int:
    # Lux is reported as whole units; everything else carries two decimals.
    return 0 if metric is Metric.light_intensity else 2


def export_readings_csv(
    rows: list[Reading],
    *,
    serial_number: str,
    room_name: str | None,
    metrics: list[Metric],
    tz: str = "UTC",
) -> bytes:
    """One row per timestamp, one column per metric.

    ``rows`` is the raw reading set; this pivots it. Pivoting here rather than
    in SQL keeps the column set identical to the on-screen table and the PDF —
    three views of one shape, defined once.
    """
    try:
        zone = ZoneInfo(tz)
    except Exception:
        # An unknown zone must not fail the export silently into UTC-labelled
        # local times. Fall back to UTC and say so in the column.
        zone = ZoneInfo("UTC")
        tz = "UTC"

    grouped: dict[datetime, dict[Metric, float]] = {}
    for row in rows:
        grouped.setdefault(row.reading_at, {})[row.metric] = float(row.value)

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")

    header = list(_BASE_COLUMNS) + [
        # Labels, not codes (CB-17): "Relative Humidity (%)", not
        # "relative_humidity (%)".
        f"{METRIC_LABELS[metric]} ({CANONICAL_UNITS[metric]})"
        for metric in metrics
    ]
    writer.writerow(header)

    # Oldest first. A reader scanning an environmental record is following time
    # forwards; the on-screen table is newest-first because it answers "what is
    # it doing now", which a file does not.
    for reading_at in sorted(grouped):
        measurements = grouped[reading_at]
        local = reading_at.astimezone(zone)
        writer.writerow(
            [
                reading_at.isoformat(),
                local.strftime("%Y-%m-%d %H:%M:%S"),
                tz,
                serial_number,
                room_name or "",
                *(
                    f"{measurements[m]:.{_decimals(m)}f}" if m in measurements else ""
                    for m in metrics
                ),
            ]
        )

    # utf-8-sig: Excel on Windows reads a plain UTF-8 CSV as cp1252 and renders
    # the degree sign in the headers as mojibake. The BOM is what makes it
    # open correctly by double-click, which is how this file is actually used.
    return buffer.getvalue().encode("utf-8-sig")
