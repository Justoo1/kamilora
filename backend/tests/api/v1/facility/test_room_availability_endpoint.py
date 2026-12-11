"""GET /facility/rooms/availability — ERP-523's room-picker support endpoint."""

from datetime import date

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
)


def test_room_availability_flags_full_room_unavailable(
    client, db, seeded_company, facility_coordinator_headers
):
    """Rooms are shared by capacity: only a room with no space left is
    unavailable. A held draft does not consume space."""
    from api.v1.facility.models import ReservationState

    partner = _make_partner(db, seeded_company)
    room_a = _make_room(db, seeded_company, name="Room A", capacity=20)
    room_b = _make_room(db, seeded_company, name="Room B", capacity=50)
    window = {"checkin_date": date(2026, 3, 1), "checkout_date": date(2026, 3, 5)}
    full = _make_reservation(
        db, seeded_company, partner, state=ReservationState.tentative, **window
    )
    _make_reservation_line(db, seeded_company, full, room_a)
    shared = _make_reservation(
        db, seeded_company, partner, state=ReservationState.confirm, **window
    )
    _make_reservation_line(db, seeded_company, shared, room_b)
    draft = _make_reservation(db, seeded_company, partner, **window)
    _make_reservation_line(db, seeded_company, draft, room_b)

    resp = client.get(
        "/facility/rooms/availability",
        params={"date_from": "2026-03-02", "date_to": "2026-03-03"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    by_id = {row["room_id"]: row for row in resp.json()}
    assert by_id[str(room_a.id)]["available"] is False
    assert by_id[str(room_a.id)]["remaining_capacity"] == 0
    assert by_id[str(room_b.id)]["available"] is True
    assert by_id[str(room_b.id)]["booked"] == 20
    assert by_id[str(room_b.id)]["remaining_capacity"] == 30

    # Asking for more than is left marks the shared room unavailable too.
    resp = client.get(
        "/facility/rooms/availability",
        params={
            "date_from": "2026-03-02",
            "date_to": "2026-03-03",
            "test_systems": 31,
        },
        headers=facility_coordinator_headers,
    )
    by_id = {row["room_id"]: row for row in resp.json()}
    assert by_id[str(room_b.id)]["available"] is False


def test_room_availability_uses_species_capacity(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.facility.models import RoomSpeciesCapacity

    from .conftest import _make_species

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

    resp = client.get(
        "/facility/rooms/availability",
        params={
            "date_from": "2026-03-02",
            "date_to": "2026-03-03",
            "species_id": str(dog.id),
        },
        headers=facility_coordinator_headers,
    )
    row = next(r for r in resp.json() if r["room_id"] == str(room.id))
    assert row["capacity"] == 100
    assert row["effective_capacity"] == 60
    assert row["remaining_capacity"] == 60


def test_room_availability_excludes_own_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 3, 1),
        checkout_date=date(2026, 3, 5),
    )
    _make_reservation_line(db, seeded_company, reservation, room)

    resp = client.get(
        "/facility/rooms/availability",
        params={
            "date_from": "2026-03-02",
            "date_to": "2026-03-03",
            "exclude_reservation_id": str(reservation.id),
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    by_id = {row["room_id"]: row for row in resp.json()}
    assert by_id[str(room.id)]["available"] is True


def test_room_availability_excludes_inactive_rooms(
    client, db, seeded_company, facility_coordinator_headers
):
    room = _make_room(db, seeded_company)
    room.is_active = False
    db.commit()

    resp = client.get(
        "/facility/rooms/availability",
        params={"date_from": "2026-03-02", "date_to": "2026-03-03"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert str(room.id) not in {row["room_id"] for row in resp.json()}
