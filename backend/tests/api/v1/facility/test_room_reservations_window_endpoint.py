"""GET /facility/rooms/{room_id}/reservations — the availability grid's
room-name click. Scoped to the given window, not all-time history."""

from datetime import date

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
)


def test_returns_only_reservations_touching_the_room_within_the_window(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company, name="Acme Labs")
    room = _make_room(db, seeded_company, name="Vivarium 5")

    in_window = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 4, 1),
        checkout_date=date(2026, 4, 5),
    )
    _make_reservation_line(db, seeded_company, in_window, room)

    out_of_window = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 1, 1),
        checkout_date=date(2026, 1, 5),
    )
    _make_reservation_line(db, seeded_company, out_of_window, room)

    resp = client.get(
        f"/facility/rooms/{room.id}/reservations",
        params={"date_from": "2026-04-01", "date_to": "2026-04-10"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["room_name"] == "Vivarium 5"
    ids = [r["id"] for r in body["reservations"]]
    assert str(in_window.id) in ids
    assert str(out_of_window.id) not in ids


def test_excludes_cancelled_reservations(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.facility.models import ReservationState

    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    cancelled = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 4, 1),
        checkout_date=date(2026, 4, 5),
        state=ReservationState.cancel,
    )
    _make_reservation_line(db, seeded_company, cancelled, room)

    resp = client.get(
        f"/facility/rooms/{room.id}/reservations",
        params={"date_from": "2026-04-01", "date_to": "2026-04-10"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["reservations"] == []


def test_scoped_to_the_callers_company(
    client, db, seeded_company, fresh_company, facility_coordinator_headers
):
    room = _make_room(db, fresh_company)
    resp = client.get(
        f"/facility/rooms/{room.id}/reservations",
        params={"date_from": "2026-04-01", "date_to": "2026-04-10"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 404, resp.text
