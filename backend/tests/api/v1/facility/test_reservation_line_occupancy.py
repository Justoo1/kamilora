"""Per-day test-system occupancy on a reservation line.

A line's check_in/check_out never change post-creation (no endpoint edits
them), so occupancy is seeded once at create_reservation time and only ever
edited per-date afterward via GET/PATCH /facility/reservation-lines/{id}/occupancy.
"""

from datetime import date

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
    _required_reservation_fields,
)


def _create_payload(room, **overrides):
    payload = {
        **_required_reservation_fields(room),
        "checkin_date": "2026-06-01",
        "checkout_date": "2026-06-05",
        "no_of_test_systems": 8,
        "lines": [
            {
                "room_id": str(room.id),
                "check_in": "2026-06-01",
                "check_out": "2026-06-05",
            }
        ],
    }
    payload.update(overrides)
    return payload


def test_creating_a_reservation_seeds_occupancy_for_every_date_in_range(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    resp = client.post(
        "/facility/reservations",
        json=_create_payload(
            room,
            partner_id=str(partner.id),
            study_number="STU-OCC-1",
            study_type="in_life",
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    line_id = resp.json()["lines"][0]["id"]

    occ = client.get(
        f"/facility/reservation-lines/{line_id}/occupancy",
        headers=facility_coordinator_headers,
    )
    assert occ.status_code == 200, occ.text
    entries = occ.json()
    assert [e["date"] for e in entries] == [
        "2026-06-01",
        "2026-06-02",
        "2026-06-03",
        "2026-06-04",
    ]
    assert all(e["test_system_count"] == 8 for e in entries)


def test_patch_updates_a_single_dates_count(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    created = client.post(
        "/facility/reservations",
        json=_create_payload(
            room,
            partner_id=str(partner.id),
            study_number="STU-OCC-2",
            study_type="in_life",
        ),
        headers=facility_coordinator_headers,
    ).json()
    line_id = created["lines"][0]["id"]

    resp = client.patch(
        f"/facility/reservation-lines/{line_id}/occupancy",
        json={"entries": [{"date": "2026-06-02", "test_system_count": 5}]},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    by_date = {e["date"]: e["test_system_count"] for e in resp.json()}
    assert by_date["2026-06-01"] == 8
    assert by_date["2026-06-02"] == 5
    assert by_date["2026-06-03"] == 8


def test_patch_rejects_a_date_outside_the_lines_range(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    created = client.post(
        "/facility/reservations",
        json=_create_payload(
            room,
            partner_id=str(partner.id),
            study_number="STU-OCC-3",
            study_type="in_life",
        ),
        headers=facility_coordinator_headers,
    ).json()
    line_id = created["lines"][0]["id"]

    resp = client.patch(
        f"/facility/reservation-lines/{line_id}/occupancy",
        json={"entries": [{"date": "2026-07-01", "test_system_count": 5}]},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "outside" in resp.json()["message"].lower()


def test_occupancy_is_removed_when_the_line_is_deleted(db, seeded_company):
    """ON DELETE CASCADE from facility_reservation_lines."""
    from api.v1.facility.models import FacilityReservationLineOccupancy
    from api.v1.facility.services import _seed_line_occupancy

    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 8, 1),
        checkout_date=date(2026, 8, 4),
    )
    line = _make_reservation_line(db, seeded_company, reservation, room)
    _seed_line_occupancy(db, line, count=6)
    db.commit()

    line_id = line.id
    assert (
        db.query(FacilityReservationLineOccupancy)
        .filter(FacilityReservationLineOccupancy.reservation_line_id == line_id)
        .count()
        == 3
    )

    db.delete(line)
    db.commit()

    assert (
        db.query(FacilityReservationLineOccupancy)
        .filter(FacilityReservationLineOccupancy.reservation_line_id == line_id)
        .count()
        == 0
    )
