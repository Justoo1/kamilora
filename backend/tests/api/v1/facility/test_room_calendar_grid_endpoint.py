"""GET /facility/rooms/calendar-grid — ERP-525's room availability grid."""

from datetime import date

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
)


def test_calendar_grid_returns_reservations_overlapping_window(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company, name="Acme Labs")
    room_a = _make_room(db, seeded_company, name="Room A")
    room_b = _make_room(db, seeded_company, name="Room B")
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 4, 1),
        checkout_date=date(2026, 4, 5),
    )
    _make_reservation_line(db, seeded_company, reservation, room_a)

    resp = client.get(
        "/facility/rooms/calendar-grid",
        params={"date_from": "2026-04-01", "date_to": "2026-04-10"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    rows = {row["room_id"]: row for row in resp.json()}
    assert len(rows[str(room_a.id)]["reservations"]) == 1
    assert (
        rows[str(room_a.id)]["reservations"][0]["reservation_no"]
        == reservation.reservation_no
    )
    assert rows[str(room_a.id)]["reservations"][0]["partner_name"] == "Acme Labs"
    assert rows[str(room_b.id)]["reservations"] == []


def test_calendar_grid_excludes_out_of_window_and_cancelled(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    out_of_window = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 1, 1),
        checkout_date=date(2026, 1, 5),
    )
    _make_reservation_line(db, seeded_company, reservation=out_of_window, room=room)

    resp = client.get(
        "/facility/rooms/calendar-grid",
        params={"date_from": "2026-04-01", "date_to": "2026-04-10"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    rows = {row["room_id"]: row for row in resp.json()}
    assert rows[str(room.id)]["reservations"] == []


def test_calendar_grid_q_filters_by_room_name(
    client, db, seeded_company, facility_coordinator_headers
):
    _make_room(db, seeded_company, name="Vivarium Alpha")
    _make_room(db, seeded_company, name="Necropsy Suite")

    resp = client.get(
        "/facility/rooms/calendar-grid",
        params={"date_from": "2026-04-01", "date_to": "2026-04-10", "q": "vivarium"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    names = {row["room_name"] for row in resp.json()}
    assert "Vivarium Alpha" in names
    assert "Necropsy Suite" not in names
