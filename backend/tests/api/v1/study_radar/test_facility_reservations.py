"""The study detail page's read-only "Rooms" tab —
GET /study_radar/studies/{id}/facility-reservations.

Gated only by Study Radar's own `read` verb: a Study Coordinator viewing
their own study must never need a Facility permission just to see what's
booked, mirroring how substance_tracker never asks a caller to hold a
study_radar verb.
"""

import uuid
from datetime import date

import pytest


@pytest.fixture
def fresh_company(db):
    """A brand-new tenant with no study_radar/facility data yet, for
    cross-tenant scoping tests (facility/conftest.py's fixture of the same
    name, duplicated here since fixtures do not cross test packages)."""
    from api.v1.company.models import Company

    company = Company(
        id=uuid.uuid4(), company_name=f"SR Facility Test {uuid.uuid4().hex[:8]}"
    )
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _create_study(client, headers, **overrides):
    payload = {"title": "Study With Rooms", **overrides}
    response = client.post("/study_radar/studies", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _make_room(db, company):
    from api.v1.facility.models import Floor, Room

    floor = Floor(company_id=company.id, name=f"Floor {uuid.uuid4().hex[:6]}")
    db.add(floor)
    db.commit()
    db.refresh(floor)
    room = Room(
        company_id=company.id,
        floor_id=floor.id,
        name=f"Room {uuid.uuid4().hex[:6]}",
        capacity=5,
    )
    db.add(room)
    db.commit()
    db.refresh(room)
    return room


def _make_linked_reservation(db, company, study_id, room, **overrides):
    from api.v1.facility.models import FacilityReservation, FacilityReservationLine

    defaults = {
        "reservation_no": f"RES/SR/{uuid.uuid4().hex[:8]}",
        "checkin_date": date(2026, 6, 1),
        "checkout_date": date(2026, 6, 5),
        "is_study_related": True,
        "study_reference_id": study_id,
    }
    defaults.update(overrides)
    reservation = FacilityReservation(company_id=company.id, **defaults)
    db.add(reservation)
    db.commit()
    db.refresh(reservation)

    line = FacilityReservationLine(
        company_id=company.id,
        reservation_id=reservation.id,
        room_id=room.id,
        check_in=reservation.checkin_date,
        check_out=reservation.checkout_date,
    )
    db.add(line)
    db.commit()
    return reservation


def test_a_studys_linked_reservation_is_listed(
    client, db, seeded_config, seeded_company, sr_admin_headers, sr_guest_headers
):
    study = _create_study(client, sr_admin_headers)
    room = _make_room(db, seeded_company)
    reservation = _make_linked_reservation(db, seeded_company, study["id"], room)

    resp = client.get(
        f"/study_radar/studies/{study['id']}/facility-reservations",
        headers=sr_guest_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body) == 1
    assert body[0]["id"] == str(reservation.id)
    assert body[0]["room_names"] == [room.name]


def test_needs_no_facility_permission(
    client, db, seeded_config, seeded_company, sr_admin_headers, sr_guest_headers
):
    """sr_guest_headers holds only Study Radar's "Guest" role (read). No
    facility group at all -- the endpoint must not care."""
    study = _create_study(client, sr_admin_headers)
    resp = client.get(
        f"/study_radar/studies/{study['id']}/facility-reservations",
        headers=sr_guest_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == []


def test_a_study_with_no_bookings_returns_empty(
    client, sr_admin_headers, seeded_config
):
    study = _create_study(client, sr_admin_headers)
    resp = client.get(
        f"/study_radar/studies/{study['id']}/facility-reservations",
        headers=sr_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == []


def test_is_scoped_to_the_caller_s_company(
    client, db, fresh_company, seeded_config, seeded_company, sr_admin_headers
):
    """A reservation booked under a different company must never surface,
    even if it (implausibly) pointed at this company's study id."""
    study = _create_study(client, sr_admin_headers)
    room = _make_room(db, fresh_company)
    _make_linked_reservation(db, fresh_company, study["id"], room)

    resp = client.get(
        f"/study_radar/studies/{study['id']}/facility-reservations",
        headers=sr_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == []
