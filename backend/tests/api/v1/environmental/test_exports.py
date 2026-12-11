"""CSV and PDF export of the numerical data.

The legacy's "Print Numerical Data" fetched `page=1&size=3000` and rendered
whatever came back, so any range over about two days produced a document
quietly missing its tail. A reader cannot tell a truncated GLP record from a
complete one, so the replacement refuses rather than truncates — and these
tests pin that, plus the timezone handling the legacy got wrong.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta

import pytest

from api.v1.environmental import report_contexts
from api.v1.environmental.domain.enums import Metric
from api.v1.environmental.services import exports, ingest
from api.v1.environmental.services import readings as reading_service
from api.v1.environmental.services.hobolink import VendorReading

BASE = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def device_with_readings(db, seeded_company, make_device):
    """One logger, 12 samples, three metrics at each timestamp."""
    device = make_device(seeded_company.id)
    rows = []
    for i in range(12):
        at = BASE + timedelta(minutes=5 * i)
        rows.extend(
            [
                VendorReading(device.serial_number, "", Metric.temperature, at, 21.5),
                VendorReading(
                    device.serial_number, "", Metric.relative_humidity, at, 45.25
                ),
                VendorReading(
                    device.serial_number, "", Metric.light_intensity, at, 310.7
                ),
            ]
        )
    ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=rows,
    )
    db.commit()
    return device


def _rows_for(db, company_id, device, metrics):
    return (
        reading_service.table_query(
            db,
            company_id=company_id,
            device_id=device.id,
            date_from=BASE - timedelta(hours=1),
            date_to=BASE + timedelta(hours=2),
            metrics=metrics,
        )
        .order_by(None)
        .all()
    )


# ── CSV ───────────────────────────────────────────────────────────────────


def test_csv_pivots_to_one_row_per_timestamp(db, seeded_company, device_with_readings):
    metrics = [Metric.temperature, Metric.relative_humidity, Metric.light_intensity]
    rows = _rows_for(db, seeded_company.id, device_with_readings, metrics)

    payload = exports.export_readings_csv(
        rows,
        serial_number=device_with_readings.serial_number,
        room_name="Room 105",
        metrics=metrics,
    )
    text = payload.decode("utf-8-sig")
    parsed = list(csv.reader(io.StringIO(text)))

    header, body = parsed[0], parsed[1:]
    assert header[:5] == [
        "timestamp_utc",
        "timestamp_local",
        "timezone",
        "logger_serial",
        "room",
    ]
    # One column per metric, each naming its unit so the file stands alone —
    # and by its label, not its code (QA ENV-BUG-08).
    assert header[5:] == [
        "Temperature (°C)",
        "Relative Humidity (%)",
        "Light Intensity (lux)",
    ]
    # 36 readings pivot to 12 rows, not 36.
    assert len(body) == 12


def test_csv_carries_identity_on_every_row(db, seeded_company, device_with_readings):
    """The file has to still mean something once detached from the screen."""
    metrics = [Metric.temperature]
    rows = _rows_for(db, seeded_company.id, device_with_readings, metrics)

    text = exports.export_readings_csv(
        rows,
        serial_number=device_with_readings.serial_number,
        room_name="Room 105",
        metrics=metrics,
    ).decode("utf-8-sig")
    body = list(csv.reader(io.StringIO(text)))[1:]

    assert all(r[3] == device_with_readings.serial_number for r in body)
    assert all(r[4] == "Room 105" for r in body)


def test_csv_timestamps_are_unambiguous(db, seeded_company, device_with_readings):
    """UTC instant, local wall-clock, and the zone named — in three columns.

    The legacy wrote one naive timestamp whose zone depended on whether a
    string-identity comparison happened to hit CPython's interning.
    """
    metrics = [Metric.temperature]
    rows = _rows_for(db, seeded_company.id, device_with_readings, metrics)

    text = exports.export_readings_csv(
        rows,
        serial_number=device_with_readings.serial_number,
        room_name=None,
        metrics=metrics,
        tz="America/Chicago",
    ).decode("utf-8-sig")
    body = list(csv.reader(io.StringIO(text)))[1:]

    first = body[0]
    assert first[0] == "2026-06-01T12:00:00+00:00"
    # June in Chicago is CDT, UTC-5.
    assert first[1] == "2026-06-01 07:00:00"
    assert first[2] == "America/Chicago"


def test_csv_is_oldest_first(db, seeded_company, device_with_readings):
    """A document is read forwards; the screen is newest-first because it
    answers a different question."""
    metrics = [Metric.temperature]
    rows = _rows_for(db, seeded_company.id, device_with_readings, metrics)

    text = exports.export_readings_csv(
        rows,
        serial_number=device_with_readings.serial_number,
        room_name=None,
        metrics=metrics,
    ).decode("utf-8-sig")
    body = list(csv.reader(io.StringIO(text)))[1:]

    stamps = [r[0] for r in body]
    assert stamps == sorted(stamps)


def test_csv_leaves_a_missing_metric_blank_not_zero(db, seeded_company, make_device):
    """A sensor that did not report is empty. Zero would be a reading."""
    device = make_device(seeded_company.id)
    ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=[
            VendorReading(device.serial_number, "", Metric.temperature, BASE, 21.0)
        ],
    )
    db.commit()

    metrics = [Metric.temperature, Metric.relative_humidity]
    rows = _rows_for(db, seeded_company.id, device, metrics)
    text = exports.export_readings_csv(
        rows,
        serial_number=device.serial_number,
        room_name=None,
        metrics=metrics,
    ).decode("utf-8-sig")
    body = list(csv.reader(io.StringIO(text)))[1:]

    assert body[0][5] == "21.00"
    assert body[0][6] == ""


def test_csv_carries_a_bom_for_excel(db, seeded_company, device_with_readings):
    """Without it Excel on Windows renders the degree sign as mojibake, and
    double-clicking the file is how it is actually opened."""
    rows = _rows_for(db, seeded_company.id, device_with_readings, [Metric.temperature])
    payload = exports.export_readings_csv(
        rows,
        serial_number=device_with_readings.serial_number,
        room_name=None,
        metrics=[Metric.temperature],
    )
    assert payload.startswith(b"\xef\xbb\xbf")


def test_an_unknown_timezone_falls_back_to_utc_and_says_so(
    db, seeded_company, device_with_readings
):
    """Silently labelling UTC times as local would be worse than refusing."""
    rows = _rows_for(db, seeded_company.id, device_with_readings, [Metric.temperature])
    text = exports.export_readings_csv(
        rows,
        serial_number=device_with_readings.serial_number,
        room_name=None,
        metrics=[Metric.temperature],
        tz="Mars/Olympus_Mons",
    ).decode("utf-8-sig")
    body = list(csv.reader(io.StringIO(text)))[1:]

    assert body[0][2] == "UTC"
    assert body[0][0].startswith(body[0][1].replace(" ", "T"))


# ── PDF ───────────────────────────────────────────────────────────────────


def test_pdf_context_resolves_the_room_for_the_reports_own_window(
    db, seeded_company, make_device, device_with_readings
):
    """Not the logger's room today.

    The legacy took the room name from a string the JS had split out of a
    dropdown value, so a report of last March was labelled with wherever the
    logger happens to sit now.
    """
    from api.v1.environmental.models import DeviceAssignment
    from api.v1.facility.models import Floor, Room

    floor = Floor(company_id=seeded_company.id, name="Export test floor")
    db.add(floor)
    db.flush()
    old_room = Room(
        company_id=seeded_company.id, name="Room OLD", floor_id=floor.id, capacity=1
    )
    new_room = Room(
        company_id=seeded_company.id, name="Room NEW", floor_id=floor.id, capacity=1
    )
    db.add_all([old_room, new_room])
    db.flush()

    # Lived in OLD across the reading window, moved to NEW afterwards.
    db.add(
        DeviceAssignment(
            company_id=seeded_company.id,
            device_id=device_with_readings.id,
            room_id=old_room.id,
            assigned_from=BASE - timedelta(days=1),
            assigned_to=BASE + timedelta(days=1),
        )
    )
    db.add(
        DeviceAssignment(
            company_id=seeded_company.id,
            device_id=device_with_readings.id,
            room_id=new_room.id,
            assigned_from=BASE + timedelta(days=1),
        )
    )
    db.commit()

    ctx = report_contexts.environmental_data_pdf_ctx(
        db,
        company_id=seeded_company.id,
        device_id=device_with_readings.id,
        date_from=BASE,
        date_to=BASE + timedelta(hours=1),
        metrics=[Metric.temperature],
    )

    assert ctx["report"]["device"]["room_name"] == "Room OLD"


def test_pdf_context_is_oldest_first_and_pivoted(
    db, seeded_company, device_with_readings
):
    ctx = report_contexts.environmental_data_pdf_ctx(
        db,
        company_id=seeded_company.id,
        device_id=device_with_readings.id,
        date_from=BASE,
        date_to=BASE + timedelta(hours=2),
        metrics=[Metric.temperature, Metric.relative_humidity],
        tz="America/Chicago",
    )
    report = ctx["report"]

    assert report["row_count"] == 12
    assert [c["unit"] for c in report["columns"]] == ["°C", "%"]
    times = [f"{r['date']} {r['time']}" for r in report["rows"]]
    assert times == sorted(times)
    # Rendered in the requested zone, and the zone is on the page.
    assert report["rows"][0]["time"] == "07:00:00"
    assert report["window"]["timezone"] == "America/Chicago"


def test_pdf_actually_renders(db, seeded_company, device_with_readings):
    """WeasyPrint end-to-end — a context that builds but will not render is
    not a working report."""
    from core.report_engine import render_pdf

    ctx = report_contexts.environmental_data_pdf_ctx(
        db,
        company_id=seeded_company.id,
        device_id=device_with_readings.id,
        date_from=BASE,
        date_to=BASE + timedelta(hours=2),
        metrics=[Metric.temperature, Metric.relative_humidity, Metric.light_intensity],
    )
    pdf = render_pdf("environmental/environmental_data.html", ctx)

    assert pdf.startswith(b"%PDF-")
    assert len(pdf) > 1000


def test_an_empty_range_still_renders_rather_than_erroring(
    db, seeded_company, make_device
):
    """A logger that reported nothing is a real answer, and the document has
    to say so rather than 500."""
    from core.report_engine import render_pdf

    device = make_device(seeded_company.id)
    ctx = report_contexts.environmental_data_pdf_ctx(
        db,
        company_id=seeded_company.id,
        device_id=device.id,
        date_from=BASE,
        date_to=BASE + timedelta(hours=1),
        metrics=[Metric.temperature],
    )
    assert ctx["report"]["row_count"] == 0
    assert render_pdf("environmental/environmental_data.html", ctx).startswith(b"%PDF-")


def test_an_oversized_range_is_refused_before_anything_renders(
    db, seeded_company, device_with_readings, monkeypatch
):
    """The headline fix: 422 with the real count, not a short document."""
    from fastapi import HTTPException

    monkeypatch.setattr(reading_service, "MAX_REPORT_ROWS", 5)

    with pytest.raises(HTTPException) as exc:
        report_contexts.environmental_data_pdf_ctx(
            db,
            company_id=seeded_company.id,
            device_id=device_with_readings.id,
            date_from=BASE,
            date_to=BASE + timedelta(hours=2),
            metrics=[Metric.temperature, Metric.relative_humidity],
        )

    assert exc.value.status_code == 422
    assert exc.value.detail["rows"] == 24
    assert exc.value.detail["limit"] == 5


# ── HTTP surface ──────────────────────────────────────────────────────────


def test_csv_endpoint_returns_a_downloadable_file(
    client, seeded_company, device_with_readings, env_technician_headers
):
    """Technician holds `export`. Verifies the route is reachable, the guard
    passes, and the headers mark it as a download."""
    response = client.get(
        "/environmental/readings/export",
        headers=env_technician_headers,
        params={
            "device_id": str(device_with_readings.id),
            "date_from": BASE.isoformat(),
            "date_to": (BASE + timedelta(hours=2)).isoformat(),
            "tz": "America/Chicago",
        },
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    assert device_with_readings.serial_number in response.headers["content-disposition"]
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert b"timestamp_utc" in response.content


def test_pdf_endpoint_returns_a_pdf(
    client, seeded_company, device_with_readings, env_technician_headers
):
    response = client.get(
        "/environmental/readings/report",
        headers=env_technician_headers,
        params={
            "device_id": str(device_with_readings.id),
            "date_from": BASE.isoformat(),
            "date_to": (BASE + timedelta(hours=2)).isoformat(),
        },
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF-")
    # inline=True by default, so no filename is advertised — download managers
    # hijack any response that names one. See core/report_engine.pdf_response.
    assert "content-disposition" not in response.headers


def test_a_viewer_cannot_export(client, device_with_readings, env_viewer_headers):
    """`export` is its own verb: the legacy gated "Print Numerical Data" behind
    a super-user group, not behind plain read."""
    params = {
        "device_id": str(device_with_readings.id),
        "date_from": BASE.isoformat(),
        "date_to": (BASE + timedelta(hours=2)).isoformat(),
    }
    assert (
        client.get(
            "/environmental/readings/export",
            headers=env_viewer_headers,
            params=params,
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/environmental/readings/report",
            headers=env_viewer_headers,
            params=params,
        ).status_code
        == 403
    )


def test_a_naive_timestamp_is_refused(
    client, device_with_readings, env_technician_headers
):
    """Every timestamp crossing the boundary carries an offset — the legacy
    stored naive datetimes and guessed at their zone."""
    response = client.get(
        "/environmental/readings/export",
        headers=env_technician_headers,
        params={
            "device_id": str(device_with_readings.id),
            "date_from": "2026-06-01T12:00:00",
            "date_to": "2026-06-01T14:00:00",
        },
    )
    assert response.status_code == 422
    assert "offset" in response.text


def test_another_tenants_device_cannot_be_exported(
    client, other_company, make_device, env_technician_headers
):
    theirs = make_device(other_company.id, serial="THEIRS-EXPORT")
    response = client.get(
        "/environmental/readings/export",
        headers=env_technician_headers,
        params={
            "device_id": str(theirs.id),
            "date_from": BASE.isoformat(),
            "date_to": (BASE + timedelta(hours=2)).isoformat(),
        },
    )
    assert response.status_code == 404


# ── Chart report ──────────────────────────────────────────────────────────


def test_chart_report_renders_one_svg_per_metric(
    db, seeded_company, device_with_readings
):
    from core.report_engine import render_pdf

    ctx = report_contexts.environmental_chart_pdf_ctx(
        db,
        company_id=seeded_company.id,
        device_id=device_with_readings.id,
        date_from=BASE,
        date_to=BASE + timedelta(hours=2),
        metrics=[Metric.temperature, Metric.relative_humidity],
    )
    charts = ctx["report"]["charts"]
    assert [c["label"] for c in charts] == ["Temperature", "Relative Humidity"]
    assert all(c["svg"]["avg_path"] for c in charts)
    assert all(c["svg"]["band_path"] for c in charts)

    pdf = render_pdf("environmental/environmental_charts.html", ctx)
    assert pdf.startswith(b"%PDF-")


def test_chart_report_states_that_values_are_aggregates(
    db, seeded_company, device_with_readings
):
    """A GLP reader must not have to guess whether a line is raw data or an
    average. The template prints the bucket alongside the window."""
    ctx = report_contexts.environmental_chart_pdf_ctx(
        db,
        company_id=seeded_company.id,
        device_id=device_with_readings.id,
        date_from=BASE,
        date_to=BASE + timedelta(hours=2),
        metrics=[Metric.temperature],
    )
    assert ctx["report"]["bucket_label"]
    assert ctx["report"]["bucket_seconds"] > 0


def test_chart_report_cost_does_not_grow_with_the_window(
    db, seeded_company, device_with_readings
):
    """The point of the chart report: it downsamples to at most `max_points`,
    so a year costs about what a day does. The table report is O(rows)."""
    narrow = report_contexts.environmental_chart_pdf_ctx(
        db,
        company_id=seeded_company.id,
        device_id=device_with_readings.id,
        date_from=BASE,
        date_to=BASE + timedelta(hours=1),
        metrics=[Metric.temperature],
        max_points=50,
    )
    wide = report_contexts.environmental_chart_pdf_ctx(
        db,
        company_id=seeded_company.id,
        device_id=device_with_readings.id,
        date_from=BASE - timedelta(days=365),
        date_to=BASE + timedelta(days=365),
        metrics=[Metric.temperature],
        max_points=50,
    )
    for ctx in (narrow, wide):
        for chart in ctx["report"]["charts"]:
            assert len(chart["svg"]["avg_path"].split()) <= 50


def test_a_flat_series_does_not_divide_by_zero(db, seeded_company, make_device):
    """Every reading identical means max == min. Without a guard the y-scale
    collapses and the coordinate maths blows up."""
    from core.report_engine import render_pdf

    device = make_device(seeded_company.id)
    rows = [
        VendorReading(
            device.serial_number,
            "",
            Metric.temperature,
            BASE + timedelta(minutes=5 * i),
            21.0,
        )
        for i in range(10)
    ]
    ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=rows,
    )
    db.commit()

    ctx = report_contexts.environmental_chart_pdf_ctx(
        db,
        company_id=seeded_company.id,
        device_id=device.id,
        date_from=BASE,
        date_to=BASE + timedelta(hours=1),
        metrics=[Metric.temperature],
    )
    chart = ctx["report"]["charts"][0]
    ys = [float(pt.split(",")[1]) for pt in chart["svg"]["avg_path"].split()]
    assert all(0 <= y <= chart["svg"]["height"] for y in ys)
    assert render_pdf("environmental/environmental_charts.html", ctx).startswith(
        b"%PDF-"
    )


def test_threshold_limits_are_drawn_and_widen_the_scale(
    db, seeded_company, make_device
):
    """A limit the data never approaches must still be visible — otherwise the
    reader cannot see how much headroom there was."""
    from api.v1.environmental.domain.enums import ThresholdScope
    from api.v1.environmental.models import Threshold

    device = make_device(seeded_company.id)
    rows = [
        VendorReading(
            device.serial_number,
            "",
            Metric.temperature,
            BASE + timedelta(minutes=5 * i),
            21.0 + i * 0.1,
        )
        for i in range(10)
    ]
    ingest.upsert_readings(
        db,
        company_id=seeded_company.id,
        device_ids_by_serial={device.serial_number: device.id},
        readings=rows,
    )
    threshold = Threshold(
        company_id=seeded_company.id,
        name="Band",
        metric=Metric.temperature,
        scope=ThresholdScope.device,
        device_id=device.id,
        min_value=10.0,
        max_value=30.0,
    )
    db.add(threshold)
    db.commit()

    ctx = report_contexts.environmental_chart_pdf_ctx(
        db,
        company_id=seeded_company.id,
        device_id=device.id,
        date_from=BASE,
        date_to=BASE + timedelta(hours=1),
        metrics=[Metric.temperature],
    )
    limits = ctx["report"]["charts"][0]["svg"]["limit_lines"]
    assert len(limits) == 2
    assert {line["label"] for line in limits} == {"min 10", "max 30"}

    db.delete(threshold)
    db.commit()


def test_an_empty_chart_range_still_renders(db, seeded_company, make_device):
    from core.report_engine import render_pdf

    device = make_device(seeded_company.id)
    ctx = report_contexts.environmental_chart_pdf_ctx(
        db,
        company_id=seeded_company.id,
        device_id=device.id,
        date_from=BASE,
        date_to=BASE + timedelta(hours=1),
        metrics=[Metric.temperature],
    )
    assert ctx["report"]["charts"] == []
    assert render_pdf("environmental/environmental_charts.html", ctx).startswith(
        b"%PDF-"
    )


def test_report_endpoint_honours_the_view_param(
    client, device_with_readings, env_technician_headers
):
    params = {
        "device_id": str(device_with_readings.id),
        "date_from": BASE.isoformat(),
        "date_to": (BASE + timedelta(hours=2)).isoformat(),
    }
    for view in ("table", "charts"):
        response = client.get(
            "/environmental/readings/report",
            headers=env_technician_headers,
            params={**params, "view": view},
        )
        assert response.status_code == 200, f"{view}: {response.text}"
        assert response.content.startswith(b"%PDF-")

    bad = client.get(
        "/environmental/readings/report",
        headers=env_technician_headers,
        params={**params, "view": "sideways"},
    )
    assert bad.status_code == 422
