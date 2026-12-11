"""Necropsy records — each one reduces a reservation's occupancy from its
own date through checkout (facility/services.py::record_necropsy), and
completing a reservation (facility/services.py::complete_reservation)
releases whatever occupancy remains from today through the original
checkout, even when completed before that date.
"""

import datetime as dt

from api.v1.facility.models import FacilityReservationLineOccupancy, ReservationState

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
)


def _necropsy_payload(**overrides):
    payload = {
        "date": "2026-01-02",
        "group": "main",
        "sex": "male",
        "count_removed": 5,
    }
    payload.update(overrides)
    return payload


def _reservation_with_line(db, company, partner, **overrides):
    defaults = {
        "checkin_date": dt.date(2026, 1, 1),
        "checkout_date": dt.date(2026, 1, 10),
        "no_of_test_systems": 20,
    }
    defaults.update(overrides)
    reservation = _make_reservation(db, company, partner, **defaults)
    room = _make_room(db, company)
    line = _make_reservation_line(db, company, reservation, room)
    return reservation, line


def _occupancy_by_date(db, line):
    rows = (
        db.query(FacilityReservationLineOccupancy)
        .filter(FacilityReservationLineOccupancy.reservation_line_id == line.id)
        .all()
    )
    return {row.date: row.test_system_count for row in rows}


# ── record_necropsy ──────────────────────────────────────────────────────


def test_recording_a_necropsy_reduces_occupancy_from_that_date_through_checkout(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation, line = _reservation_with_line(db, seeded_company, partner)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json=_necropsy_payload(date="2026-01-03", count_removed=5),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["count_removed"] == 5
    assert body["group"] == "main"
    assert body["sex"] == "male"

    occupancy = _occupancy_by_date(db, line)
    for d in (dt.date(2026, 1, 3), dt.date(2026, 1, 4), dt.date(2026, 1, 9)):
        assert occupancy[d] == 15, (
            f"{d} should be reduced to 15, got {occupancy.get(d)}"
        )


def test_two_sequential_necropsies_compound(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation, line = _reservation_with_line(db, seeded_company, partner)

    client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json=_necropsy_payload(date="2026-01-03", count_removed=5),
        headers=facility_coordinator_headers,
    )
    resp = client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json=_necropsy_payload(
            date="2026-01-05", group="recovery", sex="female", count_removed=3
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text

    occupancy = _occupancy_by_date(db, line)
    # Only reduced by the first event (5): day before the second necropsy.
    assert occupancy[dt.date(2026, 1, 4)] == 15
    # Reduced by both events (20 - 5 - 3 = 12): from the second necropsy on.
    assert occupancy[dt.date(2026, 1, 5)] == 12
    assert occupancy[dt.date(2026, 1, 9)] == 12


def test_cannot_remove_more_than_currently_remaining(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation, _line = _reservation_with_line(
        db, seeded_company, partner, no_of_test_systems=10
    )

    resp = client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json=_necropsy_payload(count_removed=15),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_cannot_record_on_a_done_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation, _line = _reservation_with_line(db, seeded_company, partner)
    reservation.state = ReservationState.done
    db.commit()

    resp = client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json=_necropsy_payload(),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text


def test_cannot_record_on_a_cancelled_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation, _line = _reservation_with_line(db, seeded_company, partner)
    reservation.state = ReservationState.cancel
    db.commit()

    resp = client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json=_necropsy_payload(),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text


def test_date_outside_the_reservation_s_booked_range_is_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation, _line = _reservation_with_line(db, seeded_company, partner)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json=_necropsy_payload(date="2026-02-01"),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_an_out_of_order_date_is_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation, _line = _reservation_with_line(db, seeded_company, partner)

    client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json=_necropsy_payload(date="2026-01-05", count_removed=2),
        headers=facility_coordinator_headers,
    )
    resp = client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json=_necropsy_payload(date="2026-01-03", count_removed=2),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_list_returns_records_ordered_by_date(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation, _line = _reservation_with_line(db, seeded_company, partner)

    client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json=_necropsy_payload(date="2026-01-03", count_removed=2),
        headers=facility_coordinator_headers,
    )
    client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json=_necropsy_payload(date="2026-01-06", count_removed=2),
        headers=facility_coordinator_headers,
    )

    resp = client.get(
        f"/facility/reservations/{reservation.id}/necropsies",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    dates = [item["date"] for item in resp.json()]
    assert dates == ["2026-01-03", "2026-01-06"]


def test_a_read_only_user_can_list_necropsies(
    client, db, seeded_company, facility_coordinator_headers, facility_user_headers
):
    partner = _make_partner(db, seeded_company)
    reservation, _line = _reservation_with_line(db, seeded_company, partner)
    client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json=_necropsy_payload(),
        headers=facility_coordinator_headers,
    )

    resp = client.get(
        f"/facility/reservations/{reservation.id}/necropsies",
        headers=facility_user_headers,
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()) == 1


# ── complete_reservation auto-release ────────────────────────────────────


def test_completing_a_reservation_early_releases_the_remaining_occupancy(
    client, db, seeded_company, facility_coordinator_headers
):
    today = dt.date.today()
    partner = _make_partner(db, seeded_company)
    reservation, line = _reservation_with_line(
        db,
        seeded_company,
        partner,
        checkin_date=today - dt.timedelta(days=2),
        checkout_date=today + dt.timedelta(days=5),
        no_of_test_systems=10,
    )
    reservation.state = ReservationState.confirm
    db.commit()

    resp = client.post(
        f"/facility/reservations/{reservation.id}/complete",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text

    occupancy = _occupancy_by_date(db, line)
    for offset in range(0, 5):
        d = today + dt.timedelta(days=offset)
        assert occupancy[d] == 0, f"{d} should be released to 0, got {occupancy.get(d)}"


def test_completing_a_reservation_on_or_after_checkout_is_a_no_op(
    client, db, seeded_company, facility_coordinator_headers
):
    today = dt.date.today()
    partner = _make_partner(db, seeded_company)
    reservation, line = _reservation_with_line(
        db,
        seeded_company,
        partner,
        checkin_date=today - dt.timedelta(days=5),
        checkout_date=today - dt.timedelta(days=1),
        no_of_test_systems=10,
    )
    reservation.state = ReservationState.confirm
    db.commit()

    resp = client.post(
        f"/facility/reservations/{reservation.id}/complete",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text

    occupancy = _occupancy_by_date(db, line)
    assert occupancy == {}
