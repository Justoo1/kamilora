"""Room & Floor admin CRUD (ERP-508)."""

import uuid

from .conftest import (
    _make_amenity,
    _make_floor,
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_reservation_service_link,
    _make_room,
    _make_room_type,
    _make_service,
)

# ── Floors ──────────────────────────────────────────────────────────────────


def test_floor_crud_happy_path(client, facility_manager_headers):
    resp = client.post(
        "/facility/floors",
        json={"name": "Building A — 1st Floor", "sequence": 5},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 201, resp.text
    floor_id = resp.json()["id"]

    resp = client.get(f"/facility/floors/{floor_id}", headers=facility_manager_headers)
    assert resp.status_code == 200, resp.text

    resp = client.put(
        f"/facility/floors/{floor_id}",
        json={"sequence": 20},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["sequence"] == 20

    resp = client.delete(
        f"/facility/floors/{floor_id}", headers=facility_manager_headers
    )
    assert resp.status_code == 403, resp.text  # delete_config is Admin-only


def test_floor_delete_blocked_by_rooms_then_deactivate_works(
    client, db, seeded_company, facility_admin_headers
):
    floor = _make_floor(db, seeded_company)
    _make_room(db, seeded_company, floor=floor)

    resp = client.delete(f"/facility/floors/{floor.id}", headers=facility_admin_headers)
    assert resp.status_code == 409, resp.text

    resp = client.put(
        f"/facility/floors/{floor.id}",
        json={"name": floor.name},
        headers=facility_admin_headers,
    )
    assert resp.status_code == 200, resp.text


# ── Room Types ──────────────────────────────────────────────────────────────


def test_room_type_crud_happy_path(client, facility_manager_headers):
    resp = client.post(
        "/facility/room-types",
        json={"name": "Vivarium Suite", "default_rate": "200.00"},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["default_rate"] == "200.00"


def test_room_type_delete_blocked_when_in_use(
    client, db, seeded_company, facility_admin_headers
):
    room_type = _make_room_type(db, seeded_company)
    _make_room(db, seeded_company, room_type=room_type)

    resp = client.delete(
        f"/facility/room-types/{room_type.id}", headers=facility_admin_headers
    )
    assert resp.status_code == 409, resp.text


# ── Amenities ───────────────────────────────────────────────────────────────


def test_amenity_delete_blocked_while_on_a_room(
    client, db, seeded_company, facility_manager_headers, facility_admin_headers
):
    resp = client.post(
        "/facility/amenities",
        json={"name": f"Autoclave {uuid.uuid4().hex[:6]}"},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 201, resp.text
    amenity_id = resp.json()["id"]

    room = _make_room(db, seeded_company)
    client.put(
        f"/facility/rooms/{room.id}",
        json={"amenity_ids": [amenity_id]},
        headers=facility_manager_headers,
    )

    # CB-28: the room link cascades, so an unguarded delete would silently
    # strip the amenity from every room. Refused with what uses it instead.
    resp = client.delete(
        f"/facility/amenities/{amenity_id}", headers=facility_admin_headers
    )
    assert resp.status_code == 409, resp.text
    assert "used by 1 room" in resp.json()["message"]

    client.put(
        f"/facility/rooms/{room.id}",
        json={"amenity_ids": []},
        headers=facility_manager_headers,
    )
    resp = client.delete(
        f"/facility/amenities/{amenity_id}", headers=facility_admin_headers
    )
    assert resp.status_code == 204, resp.text


# ── Services ────────────────────────────────────────────────────────────────


def test_service_crud_happy_path(client, facility_manager_headers):
    resp = client.post(
        "/facility/services",
        json={"name": "Blood Draw", "price": "15.00", "unit": "per draw"},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 201, resp.text


def test_service_delete_blocked_when_attached_to_reservation(
    client, db, seeded_company, facility_admin_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    service = _make_service(db, seeded_company)
    _make_reservation_service_link(db, seeded_company, reservation, service)

    # Checked before the write, so the message names what uses it (CB-28).
    resp = client.delete(
        f"/facility/services/{service.id}", headers=facility_admin_headers
    )
    assert resp.status_code == 409, resp.text
    assert "used by 1 reservation" in resp.json()["message"]


# ── Rooms ───────────────────────────────────────────────────────────────────


def test_room_crud_happy_path(client, db, seeded_company, facility_manager_headers):
    floor = _make_floor(db, seeded_company)
    amenity = _make_amenity(db, seeded_company)

    resp = client.post(
        "/facility/rooms",
        json={
            "name": "Room 101",
            "floor_id": str(floor.id),
            "capacity": 10,
            "amenity_ids": [str(amenity.id)],
        },
        headers=facility_manager_headers,
    )
    assert resp.status_code == 201, resp.text
    room_id = resp.json()["id"]
    assert resp.json()["amenity_ids"] == [str(amenity.id)]

    resp = client.put(
        f"/facility/rooms/{room_id}",
        json={"capacity": 15, "amenity_ids": []},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["capacity"] == 15
    assert resp.json()["amenity_ids"] == []


def test_room_delete_blocked_by_reservation_history(
    client, db, seeded_company, facility_admin_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    resp = client.delete(f"/facility/rooms/{room.id}", headers=facility_admin_headers)
    assert resp.status_code == 409, resp.text

    resp = client.put(
        f"/facility/rooms/{room.id}",
        json={"name": room.name},
        headers=facility_admin_headers,
    )
    assert resp.status_code == 200, resp.text


def test_room_filters(client, db, seeded_company, facility_manager_headers):
    floor_a = _make_floor(db, seeded_company)
    floor_b = _make_floor(db, seeded_company)
    room_a = _make_room(db, seeded_company, floor=floor_a)
    _make_room(db, seeded_company, floor=floor_b)

    resp = client.get(
        f"/facility/rooms?floor_id={floor_a.id}", headers=facility_manager_headers
    )
    assert resp.status_code == 200, resp.text
    ids = {r["id"] for r in resp.json()}
    assert str(room_a.id) in ids
    assert len(resp.json()) == 1


def test_admin_crud_tenant_isolation(
    client, db, seeded_company, facility_manager_headers, other_tenant_headers
):
    _make_floor(db, seeded_company)
    resp = client.get("/facility/floors", headers=other_tenant_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json() == []


def test_permission_matrix(client, facility_coordinator_headers, facility_user_headers):
    for headers, expected in (
        (facility_user_headers, 403),
        (facility_coordinator_headers, 403),
    ):
        resp = client.post("/facility/floors", json={"name": "X"}, headers=headers)
        assert resp.status_code == expected, resp.text


def test_over_large_numbers_get_a_validation_error_not_a_db_error(
    client, db, seeded_company, facility_manager_headers
):
    """QA: 99999999999999 in Capacity reached Postgres and failed as an
    integer overflow. Every numeric input now has a ceiling, so it's a 422."""
    floor = _make_floor(db, seeded_company)
    resp = client.post(
        "/facility/rooms",
        json={
            "name": "Huge Room",
            "floor_id": str(floor.id),
            "capacity": 99999999999999,
        },
        headers=facility_manager_headers,
    )
    assert resp.status_code == 422, resp.text

    resp = client.post(
        "/facility/floors",
        json={"name": "Huge Floor", "sequence": 99999999999999},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 422, resp.text
