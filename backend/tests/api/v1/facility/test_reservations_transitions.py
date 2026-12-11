"""Reservation state transitions & shared-room capacity enforcement (ERP-506).

Rooms are no longer booked exclusively: overlapping reservations share a room
while their test systems fit, and only a full room blocks another booking."""

from datetime import date, timedelta

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
)


def test_full_happy_path_lifecycle(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    r = client.post(
        f"/facility/reservations/{reservation.id}/set-tentative",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "tentative"
    assert r.json()["lines"][0]["line_state"] == "tentative"

    r = client.post(
        f"/facility/reservations/{reservation.id}/confirm",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "confirm"
    assert r.json()["lines"][0]["line_state"] == "assigned"

    # 20 test systems in a 100-place room: still room for others, so the
    # room must not read as occupied.
    room_resp = client.get(
        f"/facility/rooms/{room.id}", headers=facility_coordinator_headers
    )
    assert room_resp.json()["status"] == "available"

    r = client.post(
        f"/facility/reservations/{reservation.id}/complete",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "done"

    room_resp = client.get(
        f"/facility/rooms/{room.id}", headers=facility_coordinator_headers
    )
    assert room_resp.json()["status"] == "available"


def test_cancel_releases_room_when_uncontested(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    client.post(
        f"/facility/reservations/{reservation.id}/set-tentative",
        headers=facility_coordinator_headers,
    )
    client.post(
        f"/facility/reservations/{reservation.id}/confirm",
        headers=facility_coordinator_headers,
    )
    r = client.post(
        f"/facility/reservations/{reservation.id}/cancel",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "cancel"
    assert r.json()["lines"][0]["line_state"] == "unassigned"

    room_resp = client.get(
        f"/facility/rooms/{room.id}", headers=facility_coordinator_headers
    )
    assert room_resp.json()["status"] == "available"


def _today_window():
    today = date.today()
    return {
        "checkin_date": today - timedelta(days=1),
        "checkout_date": today + timedelta(days=3),
    }


def _advance(client, headers, reservation_id, *steps):
    for step in steps:
        r = client.post(
            f"/facility/reservations/{reservation_id}/{step}", headers=headers
        )
        assert r.status_code == 200, r.text


def test_room_occupied_only_when_full_and_freed_by_cancel(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company, capacity=40)
    window = _today_window()
    first = _make_reservation(db, seeded_company, partner, **window)
    _make_reservation_line(db, seeded_company, first, room)
    second = _make_reservation(db, seeded_company, partner, **window)
    _make_reservation_line(db, seeded_company, second, room)

    def status():
        return client.get(
            f"/facility/rooms/{room.id}", headers=facility_coordinator_headers
        ).json()["status"]

    _advance(client, facility_coordinator_headers, first.id, "set-tentative", "confirm")
    assert status() == "available"  # 20 of 40 used

    _advance(
        client, facility_coordinator_headers, second.id, "set-tentative", "confirm"
    )
    assert status() == "occupied"  # 40 of 40 used

    _advance(client, facility_coordinator_headers, first.id, "cancel")
    assert status() == "available"


def test_room_shared_by_overlapping_reservations_within_capacity(
    client, db, seeded_company, facility_coordinator_headers
):
    """The user's own example: a 100-place room, client one books 30 for the
    week, client two books 40 for most of the same week — both fit."""
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company, capacity=100)
    one = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2031, 10, 14),
        checkout_date=date(2031, 10, 21),
        no_of_test_systems=30,
    )
    _make_reservation_line(db, seeded_company, one, room)
    two = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2031, 10, 14),
        checkout_date=date(2031, 10, 19),
        no_of_test_systems=40,
    )
    _make_reservation_line(db, seeded_company, two, room)
    three = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2031, 10, 18),
        checkout_date=date(2031, 10, 20),
        no_of_test_systems=31,
    )
    _make_reservation_line(db, seeded_company, three, room)

    _advance(client, facility_coordinator_headers, one.id, "set-tentative", "confirm")
    _advance(client, facility_coordinator_headers, two.id, "set-tentative", "confirm")

    # 30 + 40 leaves 30 on the 18th; 31 does not fit.
    r = client.post(
        f"/facility/reservations/{three.id}/set-tentative",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 409, r.text
    assert "2031-10-18" in r.text and "30 left" in r.text


def test_species_capacity_applies_while_booked_then_reverts(
    client, db, seeded_company, facility_coordinator_headers
):
    """A dog booking caps the 100-place room at its dog capacity (60) for the
    booked period only; once the booking is completed the room is back to 100."""
    from api.v1.facility.models import RoomSpeciesCapacity

    from .conftest import _make_species

    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company, capacity=100)
    dog = _make_species(db, seeded_company)
    db.add(
        RoomSpeciesCapacity(
            company_id=seeded_company.id,
            room_id=room.id,
            species_id=dog.id,
            capacity=60,
        )
    )
    db.commit()
    today = date.today()
    window = {"checkin_date": today, "checkout_date": today + timedelta(days=5)}

    dogs = _make_reservation(
        db,
        seeded_company,
        partner,
        species_id=dog.id,
        no_of_test_systems=30,
        **window,
    )
    _make_reservation_line(db, seeded_company, dogs, room)
    more = _make_reservation(
        db, seeded_company, partner, no_of_test_systems=40, **window
    )
    _make_reservation_line(db, seeded_company, more, room)

    _advance(client, facility_coordinator_headers, dogs.id, "set-tentative", "confirm")

    # 30 + 40 = 70 > 60 while the dogs are in the room.
    r = client.post(
        f"/facility/reservations/{more.id}/set-tentative",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 409, r.text
    assert "capacity is 60" in r.text

    # Completing the dog booking frees its remaining days: back to 100.
    _advance(client, facility_coordinator_headers, dogs.id, "complete")
    r = client.post(
        f"/facility/reservations/{more.id}/set-tentative",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 200, r.text


def test_set_draft_only_valid_from_tentative(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    r = client.post(
        f"/facility/reservations/{reservation.id}/set-draft",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 409, r.text

    client.post(
        f"/facility/reservations/{reservation.id}/set-tentative",
        headers=facility_coordinator_headers,
    )
    r = client.post(
        f"/facility/reservations/{reservation.id}/set-draft",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "draft"
    assert r.json()["lines"][0]["line_state"] == "unassigned"


def test_capacity_exceeded_rejected_at_set_tentative(
    client, db, seeded_company, facility_coordinator_headers
):
    """Two 20-test-system bookings cannot share a 30-place room. A booking
    that is still draft holds no space, so only tentative/confirm/done count."""
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company, capacity=30)
    reservation_a = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date="2026-10-01",
        checkout_date="2026-10-05",
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation_a,
        room,
        check_in="2026-10-01",
        check_out="2026-10-05",
    )
    reservation_b = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date="2026-10-02",
        checkout_date="2026-10-06",
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation_b,
        room,
        check_in="2026-10-02",
        check_out="2026-10-06",
    )

    # Both still draft — b's set-tentative is NOT blocked by a's still-draft line.
    r = client.post(
        f"/facility/reservations/{reservation_b.id}/set-tentative",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 200, r.text

    # Now a is draft, b is tentative — a's set-tentative IS blocked by b.
    r = client.post(
        f"/facility/reservations/{reservation_a.id}/set-tentative",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 409, r.text
    assert reservation_b.reservation_no in r.text


def test_capacity_exceeded_rejected_at_confirm(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company, capacity=30)
    reservation_a = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date="2026-11-01",
        checkout_date="2026-11-05",
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation_a,
        room,
        check_in="2026-11-01",
        check_out="2026-11-05",
    )
    reservation_b = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date="2026-11-02",
        checkout_date="2026-11-06",
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation_b,
        room,
        check_in="2026-11-02",
        check_out="2026-11-06",
    )

    client.post(
        f"/facility/reservations/{reservation_a.id}/set-tentative",
        headers=facility_coordinator_headers,
    )
    client.post(
        f"/facility/reservations/{reservation_a.id}/confirm",
        headers=facility_coordinator_headers,
    )

    # reservation_b never went through set-tentative in this test — force its
    # line state directly to simulate reaching /confirm's precondition check
    # order (state) without tripping over the earlier tentative-only overlap.
    from api.v1.facility.models import ReservationState

    reservation_b.state = ReservationState.tentative
    db.commit()

    r = client.post(
        f"/facility/reservations/{reservation_b.id}/confirm",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 409, r.text
    assert reservation_a.reservation_no in r.text


def test_capacity_not_consumed_by_cancelled_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation_a = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date="2026-12-01",
        checkout_date="2026-12-05",
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation_a,
        room,
        check_in="2026-12-01",
        check_out="2026-12-05",
    )
    client.post(
        f"/facility/reservations/{reservation_a.id}/set-tentative",
        headers=facility_coordinator_headers,
    )
    client.post(
        f"/facility/reservations/{reservation_a.id}/cancel",
        headers=facility_coordinator_headers,
    )

    reservation_b = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date="2026-12-01",
        checkout_date="2026-12-05",
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation_b,
        room,
        check_in="2026-12-01",
        check_out="2026-12-05",
    )
    r = client.post(
        f"/facility/reservations/{reservation_b.id}/set-tentative",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 200, r.text


def test_invalid_transition_draft_to_confirm_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    r = client.post(
        f"/facility/reservations/{reservation.id}/confirm",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 409, r.text
    assert "'Draft'" in r.text  # a label, not the stored code (CB-17)


def test_invalid_transition_draft_to_done_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    r = client.post(
        f"/facility/reservations/{reservation.id}/complete",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 409, r.text


def test_cancel_already_cancelled_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    r = client.post(
        f"/facility/reservations/{reservation.id}/cancel",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 200, r.text

    r = client.post(
        f"/facility/reservations/{reservation.id}/cancel",
        headers=facility_coordinator_headers,
    )
    assert r.status_code == 409, r.text


def test_chatter_tracking_message_after_transition(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    client.post(
        f"/facility/reservations/{reservation.id}/set-tentative",
        headers=facility_coordinator_headers,
    )

    from api.v1.chatter.models import Message

    messages = (
        db.query(Message)
        .filter(
            Message.res_model == "facility.reservation",
            Message.res_id == reservation.id,
        )
        .all()
    )
    assert len(messages) >= 1
