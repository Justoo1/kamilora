"""Structured Floor Layout — Sprint 9 (ERP-529)."""

from contextlib import contextmanager

from sqlalchemy import event

from .conftest import _make_floor, _make_room


@contextmanager
def _count_selects(db):
    """Same query-counting harness test_facility_summary_endpoints.py uses."""
    statements = []

    def _record(conn, cursor, statement, params, context, executemany):
        if statement.strip().upper().startswith("SELECT"):
            statements.append(statement)

    bind = db.get_bind()
    event.listen(bind, "before_cursor_execute", _record)
    try:
        yield statements
    finally:
        event.remove(bind, "before_cursor_execute", _record)


def test_update_room_layout_persists_coordinates(
    client, db, seeded_company, facility_manager_headers
):
    room = _make_room(db, seeded_company)

    resp = client.patch(
        f"/facility/rooms/{room.id}/layout",
        json={
            "layout_top": "10.50",
            "layout_left": "20.25",
            "layout_width": "100",
            "layout_height": "80",
        },
        headers=facility_manager_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == str(room.id)
    assert float(body["layout_top"]) == 10.5
    assert float(body["layout_left"]) == 20.25
    assert float(body["layout_width"]) == 100
    assert float(body["layout_height"]) == 80

    # PATCH semantics: an omitted field is untouched, an explicit null clears.
    resp = client.patch(
        f"/facility/rooms/{room.id}/layout",
        json={"layout_top": "42", "layout_height": None},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert float(body["layout_top"]) == 42
    assert float(body["layout_left"]) == 20.25
    assert body["layout_height"] is None


def test_update_room_layout_requires_manage_config(
    client, db, seeded_company, facility_user_headers
):
    room = _make_room(db, seeded_company)
    resp = client.patch(
        f"/facility/rooms/{room.id}/layout",
        json={"layout_top": "1"},
        headers=facility_user_headers,
    )
    assert resp.status_code == 403, resp.text


def test_room_layout_is_company_scoped(
    client, db, seeded_company, other_tenant_headers
):
    room = _make_room(db, seeded_company)
    resp = client.patch(
        f"/facility/rooms/{room.id}/layout",
        json={"layout_top": "1"},
        headers=other_tenant_headers,
    )
    assert resp.status_code == 404, resp.text


def test_connection_pair_is_normalized_regardless_of_creation_order(
    client, db, seeded_company, facility_manager_headers
):
    floor = _make_floor(db, seeded_company)
    room_a = _make_room(db, seeded_company, floor=floor)
    room_b = _make_room(db, seeded_company, floor=floor)
    smaller, larger = sorted([str(room_a.id), str(room_b.id)])

    # Deliberately posted "backwards" — the larger UUID first.
    resp = client.post(
        "/facility/room-connections",
        json={
            "room_a_id": larger,
            "room_b_id": smaller,
            "connection_type": "hallway",
        },
        headers=facility_manager_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["room_a_id"] == smaller
    assert body["room_b_id"] == larger
    assert body["connection_type"] == "hallway"


def test_duplicate_connection_in_either_order_is_409(
    client, db, seeded_company, facility_manager_headers
):
    floor = _make_floor(db, seeded_company)
    room_a = _make_room(db, seeded_company, floor=floor)
    room_b = _make_room(db, seeded_company, floor=floor)

    resp = client.post(
        "/facility/room-connections",
        json={"room_a_id": str(room_a.id), "room_b_id": str(room_b.id)},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 201, resp.text

    # Same edge, opposite orientation — normalization must catch it.
    resp = client.post(
        "/facility/room-connections",
        json={"room_a_id": str(room_b.id), "room_b_id": str(room_a.id)},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 409, resp.text


def test_self_connection_is_rejected(
    client, db, seeded_company, facility_manager_headers
):
    room = _make_room(db, seeded_company)
    resp = client.post(
        "/facility/room-connections",
        json={"room_a_id": str(room.id), "room_b_id": str(room.id)},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 422, resp.text


def test_delete_connection(client, db, seeded_company, facility_manager_headers):
    floor = _make_floor(db, seeded_company)
    room_a = _make_room(db, seeded_company, floor=floor)
    room_b = _make_room(db, seeded_company, floor=floor)

    resp = client.post(
        "/facility/room-connections",
        json={"room_a_id": str(room_a.id), "room_b_id": str(room_b.id)},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 201, resp.text
    connection_id = resp.json()["id"]

    resp = client.delete(
        f"/facility/room-connections/{connection_id}",
        headers=facility_manager_headers,
    )
    assert resp.status_code == 204, resp.text

    resp = client.delete(
        f"/facility/room-connections/{connection_id}",
        headers=facility_manager_headers,
    )
    assert resp.status_code == 404, resp.text

    # The pair is now free again.
    resp = client.post(
        "/facility/room-connections",
        json={"room_a_id": str(room_b.id), "room_b_id": str(room_a.id)},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 201, resp.text


def test_floor_layout_payload_shape(
    client, db, seeded_company, facility_manager_headers, facility_user_headers
):
    floor = _make_floor(db, seeded_company)
    room_a = _make_room(db, seeded_company, floor=floor, name="AAA Layout Room")
    room_b = _make_room(db, seeded_company, floor=floor, name="BBB Layout Room")
    # A room on another floor must not leak into this floor's plan.
    other_floor = _make_floor(db, seeded_company)
    _make_room(db, seeded_company, floor=other_floor)

    for room in (room_a, room_b):
        resp = client.patch(
            f"/facility/rooms/{room.id}/layout",
            json={"layout_top": "5", "layout_left": "5"},
            headers=facility_manager_headers,
        )
        assert resp.status_code == 200, resp.text

    resp = client.post(
        "/facility/room-connections",
        json={
            "room_a_id": str(room_a.id),
            "room_b_id": str(room_b.id),
            "connection_type": "door",
        },
        headers=facility_manager_headers,
    )
    assert resp.status_code == 201, resp.text

    # facility.read is enough — ERP-530's read-only view mode.
    resp = client.get(
        f"/facility/floors/{floor.id}/layout", headers=facility_user_headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["floor_id"] == str(floor.id)
    assert body["floor_name"] == floor.name
    assert {room["id"] for room in body["rooms"]} == {str(room_a.id), str(room_b.id)}
    first = next(r for r in body["rooms"] if r["id"] == str(room_a.id))
    assert first["name"] == "AAA Layout Room"
    assert float(first["layout_top"]) == 5
    assert first["capacity"] == room_a.capacity
    assert first["status"] == "available"
    assert len(body["connections"]) == 1
    assert body["connections"][0]["connection_type"] == "door"


def test_floor_layout_is_company_scoped(
    client, db, seeded_company, other_tenant_headers
):
    floor = _make_floor(db, seeded_company)
    resp = client.get(
        f"/facility/floors/{floor.id}/layout", headers=other_tenant_headers
    )
    assert resp.status_code == 404, resp.text


def test_floor_layout_query_count_does_not_scale_with_room_count(db, seeded_company):
    """ERP-529's explicit N+1-avoidance AC: the whole plan in one call."""
    from api.v1.facility.schemas import RoomConnectionCreate
    from api.v1.facility.services import create_room_connection, get_floor_layout

    small_floor = _make_floor(db, seeded_company)
    _make_room(db, seeded_company, floor=small_floor)

    big_floor = _make_floor(db, seeded_company)
    big_rooms = [_make_room(db, seeded_company, floor=big_floor) for _ in range(5)]
    for left, right in zip(big_rooms, big_rooms[1:], strict=False):
        create_room_connection(
            db,
            RoomConnectionCreate(room_a_id=left.id, room_b_id=right.id),
            company_id=seeded_company.id,
        )

    # Read the ids out before expiring: touching an expired ORM object inside
    # the counting block would refresh it and be counted as the service's query.
    small_floor_id, big_floor_id = small_floor.id, big_floor.id
    company_id = seeded_company.id

    db.expire_all()
    with _count_selects(db) as small:
        get_floor_layout(db, small_floor_id, company_id=company_id)

    db.expire_all()
    with _count_selects(db) as big:
        get_floor_layout(db, big_floor_id, company_id=company_id)

    assert len(small) == len(big), "\n---\n".join(big)
    # floor lookup + rooms + connections
    assert len(big) == 3, "\n---\n".join(big)
