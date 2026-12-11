"""Context builder for the environmental data PDF.

Replaces the legacy QWeb report (`report/hobo_data_report_template.xml`), with
three corrections:

* **The row cap is enforced, not applied.** The legacy asked the microservice
  for `page=1&size=3000` and rendered whatever came back, so any range over
  about two days produced a document that was quietly missing its tail. A
  reader has no way to tell a truncated GLP record from a complete one, so an
  over-large range is refused instead (``readings.assert_exportable``).
* **The room is resolved for the report's own window**, through
  ``env_device_assignments`` — not the logger's room today. The legacy took the
  room name from a string the JS had split out of a dropdown value, so a report
  of last March was labelled with wherever the logger happens to sit now.
* **Pivoting happens in Python, once.** The QWeb template did a nested
  ``t-foreach`` with a ``t-set`` per column, i.e. O(rows x metrics) inside the
  renderer.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.facility.models import Room
from core.report_engine import fetch_logo_as_base64

from .domain.enums import CANONICAL_UNITS, DEVICE_VENDOR_LABELS, METRIC_LABELS, Metric
from .models import Device
from .services import devices as device_service
from .services import readings as reading_service


def _company_ctx(db: Session, company_id: UUID) -> dict:
    """Same shape every report template expects — copied from
    ``sop_tracker/report_contexts.py`` rather than imported, so this module
    does not take a dependency on SOP Tracker for a layout concern."""
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return {
            "name": "Company",
            "address": "",
            "tax_id": None,
            "logo_b64": None,
            "primary_color": "#ef5425",
            "date_format": "MM/DD/YYYY",
            "decimal_accuracy": 2,
            "currency": "USD",
        }
    address_parts = filter(
        None,
        [
            company.address_line1,
            company.city,
            company.state,
            company.postal_code,
            company.country,
        ],
    )
    return {
        "name": company.company_name or "Company",
        "address": ", ".join(address_parts),
        "tax_id": company.tax_id,
        "logo_b64": fetch_logo_as_base64(company.logo),
        "primary_color": company.primary_color or "#ef5425",
        "date_format": company.date_format or "MM/DD/YYYY",
        "decimal_accuracy": company.decimal_accuracy
        if company.decimal_accuracy is not None
        else 2,
        "currency": company.default_currency or "USD",
    }


def _decimals(metric: Metric) -> int:
    return 0 if metric is Metric.light_intensity else 2


def environmental_data_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    device_id: UUID,
    date_from: datetime,
    date_to: datetime,
    metrics: list[Metric],
    tz: str = "UTC",
) -> dict:
    """Build the PDF context. Raises 404/422 through the services it calls."""
    device: Device = device_service.get_device(db, device_id, company_id=company_id)

    # Refuses an over-large range with the real row count and a suggested
    # narrower one. Must run before anything is loaded into memory.
    reading_service.assert_exportable(
        db,
        company_id=company_id,
        device_id=device_id,
        date_from=date_from,
        date_to=date_to,
        metrics=metrics,
    )

    try:
        zone = ZoneInfo(tz)
    except Exception:
        zone = ZoneInfo("UTC")
        tz = "UTC"

    rows = (
        reading_service.table_query(
            db,
            company_id=company_id,
            device_id=device_id,
            date_from=date_from,
            date_to=date_to,
            metrics=metrics,
        )
        # Oldest first for a document: a reader follows an environmental record
        # forwards. The screen is newest-first because it answers a different
        # question ("what is it doing now").
        .order_by(None)
        .order_by(reading_service.Reading.reading_at.asc())
        .all()
    )

    # The room as of the window, not today's. See the module docstring.
    room_id = device_service.room_at(
        db, company_id=company_id, device_id=device_id, moment=date_from
    )
    room_name = None
    if room_id:
        room = db.query(Room.name).filter(Room.id == room_id).first()
        room_name = room[0] if room else None

    pivoted = reading_service.pivot_rows(rows)
    # pivot_rows is newest-first for the table view; the document wants the
    # other order.
    pivoted.reverse()

    table_rows = []
    for entry in pivoted:
        local = entry["reading_at"].astimezone(zone)
        table_rows.append(
            {
                "date": local.strftime("%Y-%m-%d"),
                "time": local.strftime("%H:%M:%S"),
                # NOT "values": Jinja resolves `row.values` to dict.values,
                # the bound method, and the template dies with "'builtin_
                # function_or_method' object is not iterable". Same trap waits
                # on keys/items/get/copy.
                "cells": [
                    (
                        f"{entry['measurements'][m.value]['value']:.{_decimals(m)}f}"
                        if m.value in entry["measurements"]
                        else "N/A"
                    )
                    for m in metrics
                ],
            }
        )

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "Environmental Data",
            "subtitle": room_name or device.serial_number,
            # In the report's zone, not the server's (CB-04).
            "print_date": datetime.now(zone).strftime("%Y-%m-%d"),
            "device": {
                "serial_number": device.serial_number,
                "label": device.label,
                "room_name": room_name,
                "vendor": DEVICE_VENDOR_LABELS[device.vendor],
            },
            "window": {
                # `start`/`end`, not `from`/`to` — `from` is a Jinja keyword and
                # `report.window.from` is a parse hazard waiting on a future
                # template edit.
                "start": date_from.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S"),
                "end": date_to.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S"),
                "timezone": tz,
            },
            "columns": [
                {"label": METRIC_LABELS[m], "unit": CANONICAL_UNITS[m]} for m in metrics
            ],
            "rows": table_rows,
            "row_count": len(table_rows),
        },
    }


# ── Chart report ──────────────────────────────────────────────────────────
#
# WeasyPrint cannot run JavaScript, so the on-screen recharts output is not
# available here. Rather than shuttle a rasterised canvas up from the browser,
# the chart is drawn server-side as inline SVG from the same downsampled series
# the screen uses — so the document and the screen cannot drift, and the PDF
# stays a vector at any zoom.
#
# It is also much faster than the numerical report: a few hundred SVG points
# instead of a few thousand table rows, and WeasyPrint's cost is dominated by
# table layout.

#: Drawing area, in points. A4 at the base template's 1.5cm margins leaves
#: ~515pt of usable width.
_CHART_W = 470.0
_CHART_H = 110.0
_AXIS_PAD = 4.0


def _svg_series(
    points: list[dict],
    *,
    limits: tuple[float | None, float | None] | None = None,
) -> dict | None:
    """Turn downsampled points into ready-to-draw SVG geometry.

    All the arithmetic happens here rather than in the template: Jinja is a
    poor place to do coordinate maths, and keeping it in Python means it can be
    tested.
    """
    usable = [p for p in points if p.get("avg") is not None]
    if not usable:
        return None

    times = [p["t"].timestamp() for p in usable]
    t0, t1 = min(times), max(times)
    span = (t1 - t0) or 1.0

    lows = [p["min"] if p["min"] is not None else p["avg"] for p in usable]
    highs = [p["max"] if p["max"] is not None else p["avg"] for p in usable]
    vmin, vmax = min(lows), max(highs)

    # Include the threshold lines in the vertical range, otherwise a limit the
    # data never approaches is drawn off-canvas and the reader cannot see how
    # much headroom there was.
    if limits:
        for bound in limits:
            if bound is not None:
                vmin, vmax = min(vmin, bound), max(vmax, bound)

    # A flat series would divide by zero; give it a band to sit in the middle of.
    if vmax - vmin < 1e-9:
        vmin, vmax = vmin - 1.0, vmax + 1.0
    pad = (vmax - vmin) * 0.08
    vmin, vmax = vmin - pad, vmax + pad
    vspan = vmax - vmin

    def x_of(ts: float) -> float:
        return (ts - t0) / span * _CHART_W

    def y_of(v: float) -> float:
        return _CHART_H - (v - vmin) / vspan * _CHART_H

    avg_path = " ".join(
        f"{x_of(p['t'].timestamp()):.1f},{y_of(p['avg']):.1f}" for p in usable
    )
    # The band is the high edge forward, then the low edge back — one closed
    # polygon, the same shape the on-screen chart shades.
    band = [
        f"{x_of(p['t'].timestamp()):.1f},{y_of(h):.1f}"
        for p, h in zip(usable, highs, strict=False)
    ] + [
        f"{x_of(p['t'].timestamp()):.1f},{y_of(low):.1f}"
        for p, low in zip(reversed(usable), reversed(lows), strict=False)
    ]

    y_ticks = []
    for i in range(5):
        value = vmin + vspan * i / 4
        y_ticks.append({"y": round(y_of(value), 1), "label": f"{value:.1f}"})

    x_ticks = []
    for i in range(5):
        ts = t0 + span * i / 4
        moment = datetime.fromtimestamp(ts, tz=usable[0]["t"].tzinfo)
        # The first and last labels are anchored inward. Centred, they extend
        # half their width past the plot on each side and get clipped by the
        # viewBox — which is exactly what happened on the first render.
        anchor = "start" if i == 0 else "end" if i == 4 else "middle"
        x_ticks.append(
            {
                "x": round(x_of(ts), 1),
                "label": moment.strftime("%m/%d %H:%M"),
                "anchor": anchor,
            }
        )

    limit_lines = []
    if limits:
        for bound, kind in zip(limits, ("min", "max"), strict=False):
            if bound is not None and vmin <= bound <= vmax:
                limit_lines.append(
                    {"y": round(y_of(bound), 1), "label": f"{kind} {bound:g}"}
                )

    return {
        "avg_path": avg_path,
        "band_path": " ".join(band),
        "y_ticks": y_ticks,
        "x_ticks": x_ticks,
        "limit_lines": limit_lines,
        "width": _CHART_W,
        "height": _CHART_H,
        "pad": _AXIS_PAD,
        "sample_count": sum(p.get("n", 0) for p in usable),
    }


def environmental_chart_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    device_id: UUID,
    date_from: datetime,
    date_to: datetime,
    metrics: list[Metric],
    tz: str = "UTC",
    max_points: int = 500,
) -> dict:
    """Context for the chart report — one SVG chart per metric.

    Deliberately NOT row-capped the way the numerical report is: the series is
    downsampled server-side to at most ``max_points`` regardless of how wide
    the window is, so a year renders as fast as a day.
    """
    from .services import alarms as alarm_service

    device: Device = device_service.get_device(db, device_id, company_id=company_id)

    try:
        zone = ZoneInfo(tz)
    except Exception:
        zone = ZoneInfo("UTC")
        tz = "UTC"

    result = reading_service.series(
        db,
        company_id=company_id,
        device_id=device_id,
        date_from=date_from,
        date_to=date_to,
        metrics=metrics,
        max_points=max_points,
    )

    room_id = device_service.room_at(
        db, company_id=company_id, device_id=device_id, moment=date_from
    )
    room_name = None
    if room_id:
        room = db.query(Room.name).filter(Room.id == room_id).first()
        room_name = room[0] if room else None

    charts = []
    for entry in result["series"]:
        metric = entry["metric"]
        threshold = alarm_service.resolve_threshold(
            db,
            company_id=company_id,
            metric=metric,
            device_id=device_id,
            room_id=room_id,
        )
        limits = (
            (threshold.min_value, threshold.max_value)
            if threshold is not None
            else None
        )
        # Render the points in the requested zone so the axis labels match the
        # window stated in the header.
        localised = [{**p, "t": p["t"].astimezone(zone)} for p in entry["points"]]
        geometry = _svg_series(localised, limits=limits)
        if geometry is None:
            continue
        charts.append(
            {
                "label": METRIC_LABELS[metric],
                "unit": entry["unit"],
                "svg": geometry,
            }
        )

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "Environmental Charts",
            "subtitle": room_name or device.serial_number,
            # In the report's zone, not the server's (CB-04).
            "print_date": datetime.now(zone).strftime("%Y-%m-%d"),
            "device": {
                "serial_number": device.serial_number,
                "label": device.label,
                "room_name": room_name,
                "vendor": DEVICE_VENDOR_LABELS[device.vendor],
            },
            "window": {
                "start": date_from.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S"),
                "end": date_to.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S"),
                "timezone": tz,
            },
            "bucket_seconds": result["bucket_seconds"],
            "bucket_label": _describe_bucket(result["bucket_seconds"]),
            "charts": charts,
        },
    }


def _describe_bucket(seconds: int) -> str:
    if seconds < 3600:
        return f"{round(seconds / 60)}-minute"
    if seconds < 86400:
        return f"{round(seconds / 3600)}-hour"
    return f"{round(seconds / 86400)}-day"
