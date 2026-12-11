"""Per-species room capacity: facility_room_species_capacities CRUD, and its
role as the true denominator in check_room_capacity / _effective_room_capacity."""

import uuid

from api.v1.facility.services import _effective_room_capacity, check_room_capacity

from .conftest import _make_room, _make_species


def test_create_list_update_delete_round_trip(
    client, db, seeded_company, facility_admin_headers
):
    room = _make_room(db, seeded_company, capacity=10)
    species = _make_species(db, seeded_company, name="Rat")

    created = client.post(
        f"/facility/rooms/{room.id}/species-capacities",
        json={"species_id": str(species.id), "capacity": 40},
        headers=facility_admin_headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["species_name"] == "Rat"
    assert body["capacity"] == 40
    capacity_id = body["id"]

    listed = client.get(
        f"/facility/rooms/{room.id}/species-capacities",
        headers=facility_admin_headers,
    )
    assert listed.status_code == 200, listed.text
    assert len(listed.json()) == 1

    updated = client.put(
        f"/facility/rooms/{room.id}/species-capacities/{capacity_id}",
        json={"capacity": 25},
        headers=facility_admin_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["capacity"] == 25

    deleted = client.delete(
        f"/facility/rooms/{room.id}/species-capacities/{capacity_id}",
        headers=facility_admin_headers,
    )
    assert deleted.status_code == 204, deleted.text
    assert (
        client.get(
            f"/facility/rooms/{room.id}/species-capacities",
            headers=facility_admin_headers,
        ).json()
        == []
    )


def test_duplicate_room_species_pair_rejected(
    client, db, seeded_company, facility_manager_headers
):
    room = _make_room(db, seeded_company)
    species = _make_species(db, seeded_company)
    payload = {"species_id": str(species.id), "capacity": 10}
    first = client.post(
        f"/facility/rooms/{room.id}/species-capacities",
        json=payload,
        headers=facility_manager_headers,
    )
    assert first.status_code == 201, first.text

    second = client.post(
        f"/facility/rooms/{room.id}/species-capacities",
        json=payload,
        headers=facility_manager_headers,
    )
    assert second.status_code == 409, second.text


def test_unknown_species_rejected(client, db, seeded_company, facility_manager_headers):
    room = _make_room(db, seeded_company)
    resp = client.post(
        f"/facility/rooms/{room.id}/species-capacities",
        json={"species_id": str(uuid.uuid4()), "capacity": 10},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 422, resp.text


def test_facility_coordinator_cannot_manage_species_capacities(
    client, db, seeded_company, facility_coordinator_headers
):
    """manage_config is a Manager/Admin verb — Coordinator only holds
    read/create/update on reservations, not room config."""
    room = _make_room(db, seeded_company)
    species = _make_species(db, seeded_company)
    resp = client.post(
        f"/facility/rooms/{room.id}/species-capacities",
        json={"species_id": str(species.id), "capacity": 10},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 403, resp.text


# ── _effective_room_capacity / check_room_capacity resolution ──────────────


def test_effective_capacity_falls_back_to_room_flat_capacity(db, seeded_company):
    room = _make_room(db, seeded_company, capacity=12)
    species = _make_species(db, seeded_company)
    assert (
        _effective_room_capacity(
            db, room_id=room.id, species_id=species.id, company_id=seeded_company.id
        )
        == 12
    )


def test_effective_capacity_uses_species_specific_row_when_configured(
    client, db, seeded_company, facility_manager_headers
):
    room = _make_room(db, seeded_company, capacity=12)
    species = _make_species(db, seeded_company, name="Rabbit")
    client.post(
        f"/facility/rooms/{room.id}/species-capacities",
        json={"species_id": str(species.id), "capacity": 4},
        headers=facility_manager_headers,
    )
    assert (
        _effective_room_capacity(
            db, room_id=room.id, species_id=species.id, company_id=seeded_company.id
        )
        == 4
    )


def test_effective_capacity_ignores_a_different_rooms_species_row(
    client, db, seeded_company, facility_manager_headers
):
    room_a = _make_room(db, seeded_company, capacity=12)
    room_b = _make_room(db, seeded_company, capacity=12)
    species = _make_species(db, seeded_company)
    client.post(
        f"/facility/rooms/{room_a.id}/species-capacities",
        json={"species_id": str(species.id), "capacity": 4},
        headers=facility_manager_headers,
    )
    assert (
        _effective_room_capacity(
            db, room_id=room_b.id, species_id=species.id, company_id=seeded_company.id
        )
        == 12
    )


def test_check_room_capacity_is_species_aware(
    client, db, seeded_company, facility_manager_headers
):
    room = _make_room(db, seeded_company, capacity=100)
    species = _make_species(db, seeded_company)
    client.post(
        f"/facility/rooms/{room.id}/species-capacities",
        json={"species_id": str(species.id), "capacity": 4},
        headers=facility_manager_headers,
    )
    assert not check_room_capacity(
        db,
        company_id=seeded_company.id,
        room_id=room.id,
        requested_test_systems=5,
        species_id=species.id,
    )
    assert check_room_capacity(
        db,
        company_id=seeded_company.id,
        room_id=room.id,
        requested_test_systems=5,
        species_id=None,
    )
