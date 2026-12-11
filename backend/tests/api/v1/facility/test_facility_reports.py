"""PDF Reports — Sprint 10 (ERP-531).

Automated coverage is deliberately shallow: status, content type, a
non-trivial byte length and company scoping. Visual review of the rendered
PDFs is a separate manual subtask on the ticket.
"""

from datetime import UTC, date, datetime, timedelta

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
    _make_task_type,
)

_PARAMS = {"date_from": "2026-02-01", "date_to": "2026-02-28"}


def _assert_pdf(resp):
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.content.startswith(b"%PDF")
    # A real rendered page, not an empty stub.
    assert len(resp.content) > 1000


def _seed_reservation(db, company, **overrides):
    partner = _make_partner(db, company)
    room = _make_room(db, company)
    defaults = {
        "checkin_date": date(2026, 2, 10),
        "checkout_date": date(2026, 2, 14),
        "study_number": "STU-PDF",
    }
    defaults.update(overrides)
    reservation = _make_reservation(db, company, partner, **defaults)
    _make_reservation_line(db, company, reservation, room)
    return reservation, room


def test_checkin_detail_pdf(client, db, seeded_company, facility_user_headers):
    _seed_reservation(db, seeded_company)
    resp = client.get(
        "/facility/reports/check-in-detail",
        params=_PARAMS,
        headers=facility_user_headers,
    )
    _assert_pdf(resp)
    # Inline PDFs name no file — download managers abort fetches that do.
    assert "content-disposition" not in resp.headers


def test_checkout_detail_pdf(client, db, seeded_company, facility_user_headers):
    _seed_reservation(db, seeded_company)
    resp = client.get(
        "/facility/reports/check-out-detail",
        params=_PARAMS,
        headers=facility_user_headers,
    )
    _assert_pdf(resp)
    assert "content-disposition" not in resp.headers


def test_report_renders_with_no_rows_in_range(client, facility_user_headers):
    resp = client.get(
        "/facility/reports/check-in-detail",
        params={"date_from": "1999-01-01", "date_to": "1999-01-31"},
        headers=facility_user_headers,
    )
    _assert_pdf(resp)


def test_room_detail_pdf(client, db, seeded_company, facility_user_headers):
    _, room = _seed_reservation(db, seeded_company)
    resp = client.get(
        "/facility/reports/room-detail",
        params={**_PARAMS, "room_id": str(room.id)},
        headers=facility_user_headers,
    )
    _assert_pdf(resp)


def test_room_detail_pdf_is_company_scoped(
    client, db, seeded_company, other_tenant_headers
):
    _, room = _seed_reservation(db, seeded_company)
    resp = client.get(
        "/facility/reports/room-detail",
        params={**_PARAMS, "room_id": str(room.id)},
        headers=other_tenant_headers,
    )
    assert resp.status_code == 404, resp.text


def test_calendar_print_pdf(
    client, db, seeded_company, facility_coordinator_headers, facility_user_headers
):
    from api.v1.facility.models import FacilityTask

    reservation, room = _seed_reservation(db, seeded_company)
    task_type = _make_task_type(db, seeded_company)
    start = datetime(2026, 2, 11, 9, tzinfo=UTC)
    db.add(
        FacilityTask(
            company_id=seeded_company.id,
            reservation_id=reservation.id,
            task_type_id=task_type.id,
            room_id=room.id,
            scheduled_start=start,
            scheduled_end=start + timedelta(hours=1),
        )
    )
    db.commit()

    resp = client.get(
        "/facility/reports/calendar-print",
        params=_PARAMS,
        headers=facility_user_headers,
    )
    _assert_pdf(resp)

    # Narrowed to one room — still a valid render.
    resp = client.get(
        "/facility/reports/calendar-print",
        params={**_PARAMS, "room_id": str(room.id)},
        headers=facility_user_headers,
    )
    _assert_pdf(resp)


def test_reports_reject_anonymous_callers(client):
    resp = client.get("/facility/reports/check-in-detail", params=_PARAMS)
    assert resp.status_code in (401, 403), resp.text


def test_reports_reject_a_reversed_date_range(client, facility_user_headers):
    """QA: To before From used to render an empty report with no message."""
    reversed_range = {"date_from": "2026-10-31", "date_to": "2026-10-01"}
    for path in (
        "check-in-detail",
        "check-out-detail",
        "room-usage",
        "calendar-print",
        "activity-analytics",
        "activity-analytics/detail",
    ):
        resp = client.get(
            f"/facility/reports/{path}",
            params=reversed_range,
            headers=facility_user_headers,
        )
        assert resp.status_code == 422, (path, resp.text)
        assert "End date must be on or after the start date" in resp.text
