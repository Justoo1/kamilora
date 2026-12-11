"""Environmental records keep their configuration history in Chatter: device
settings, threshold limits, and room moves (which are new assignment rows,
not column changes, so they are logged explicitly)."""

from api.v1.chatter.models import Message, MessageType
from api.v1.facility.models import Floor, Room


def _messages(db, res_model, res_id, message_type):
    db.expire_all()
    return (
        db.query(Message)
        .filter(
            Message.res_model == res_model,
            Message.res_id == res_id,
            Message.message_type == message_type,
        )
        .all()
    )


def _room(db, company, name):
    floor = Floor(company_id=company.id, name=f"Floor for {name}")
    db.add(floor)
    db.flush()
    room = Room(company_id=company.id, name=name, floor_id=floor.id, capacity=10)
    db.add(room)
    db.commit()
    return room


def test_device_settings_change_is_tracked(
    client, db, seeded_company, env_admin_headers, make_device
):
    device = make_device(seeded_company.id)
    headers = {k: v for k, v in env_admin_headers.items() if not k.startswith("_")}

    resp = client.patch(
        f"/environmental/devices/{device.id}",
        headers=headers,
        json={"label": "AS-L-051", "offline_after_minutes": 45},
    )
    assert resp.status_code == 200, resp.text

    tracking = _messages(db, "env_device", device.id, MessageType.tracking)
    values = {tv.field_name: tv for m in tracking for tv in m.tracking_values}
    assert values["label"].new_value == "AS-L-051"
    assert values["offline_after_minutes"].old_value == "30"
    assert values["offline_after_minutes"].new_value == "45"


def test_room_move_is_logged_on_the_device_thread(
    client, db, seeded_company, env_admin_headers, make_device
):
    device = make_device(seeded_company.id)
    headers = {k: v for k, v in env_admin_headers.items() if not k.startswith("_")}
    first = _room(db, seeded_company, "Animal Room 101")
    second = _room(db, seeded_company, "Animal Room 102")

    for room in (first, second):
        resp = client.post(
            f"/environmental/devices/{device.id}/assign-room",
            headers=headers,
            json={"room_id": str(room.id), "note": "Rack swap"},
        )
        assert resp.status_code == 200, resp.text

    bodies = [m.body for m in _messages(db, "env_device", device.id, MessageType.note)]
    assert any("Unassigned → Animal Room 101" in b for b in bodies), bodies
    move = next(b for b in bodies if "Animal Room 101 → Animal Room 102" in b)
    assert "Rack swap" in move
    note = next(
        m
        for m in _messages(db, "env_device", device.id, MessageType.note)
        if "→ Animal Room 102" in m.body
    )
    assert str(note.author_id) == env_admin_headers["_user_id"]
