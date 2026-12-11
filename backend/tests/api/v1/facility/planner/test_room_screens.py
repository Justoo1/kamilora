"""Room screens: an enrolled tablet (no Kamilora login) shows a room's planned tasks
for today; people record with their phone (QR) or a room PIN that is never
their e-signature PIN, with lockouts."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from tests.helpers.users import bearer_for_email

from .test_progress import _applied

pytestmark = pytest.mark.usefixtures("configured")


def _today(db, task):
    """Move a planned task to now, so it is on the room's list today."""
    now = datetime.now(UTC)
    task.scheduled_start, task.scheduled_end = now, now + timedelta(minutes=30)
    db.commit()


def _enrolled(client, room_id, manager):
    made = client.post(
        "/facility/room-screens",
        json={"room_id": str(room_id), "name": f"Screen {uuid.uuid4().hex[:8]}"},
        headers=manager,
    )
    assert made.status_code == 201, made.text
    code = made.json()["code"]
    resp = client.post("/facility/room-screen/enrol", json={"code": code.lower()})
    assert resp.status_code == 200, resp.text
    return made.json()["screen"], code, {"X-Room-Screen-Token": resp.json()["token"]}


def _headers(db, user_id):
    from api.v1.users.models import User

    return bearer_for_email(db.get(User, user_id).email)


@pytest.fixture
def screen_on_task(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
    facility_manager_headers,
):
    task, who = _applied(
        client, db, reservation, facility_coordinator_headers, approver_headers
    )
    _today(db, task)
    screen, code, device = _enrolled(client, task.room_id, facility_manager_headers)
    return task, who, screen, code, device


def test_a_tablet_enrols_once_and_can_be_revoked(
    client, screen_on_task, facility_manager_headers, facility_user_headers
):
    task, who, screen, code, device = screen_on_task
    again = client.post("/facility/room-screen/enrol", json={"code": code})
    assert again.status_code == 422, "a code works once"

    agenda = client.get("/facility/room-screen/agenda", headers=device)
    assert agenda.status_code == 200, agenda.text
    body = agenda.json()
    assert (
        body["qr_svg"].startswith("<svg")
        and "/facility/my-tasks?room=" in body["phone_url"]
    )
    row = next(t for t in body["tasks"] if t["task_id"] == str(task.id))
    assert any(p["user_id"] == str(who) for p in row["people"])

    assert client.get("/facility/room-screen/agenda").status_code == 403
    assert (
        client.get(
            "/facility/room-screen/agenda", headers={"X-Room-Screen-Token": "nope"}
        ).status_code
        == 403
    )
    assert (
        client.get("/facility/room-screens", headers=facility_user_headers).status_code
        == 403
    )

    listed = client.get(
        "/facility/room-screens", headers=facility_manager_headers
    ).json()
    assert next(s for s in listed if s["id"] == screen["id"])["status"] == "enrolled"
    revoked = client.post(
        "/facility/room-screens/revoke",
        json={"ids": [screen["id"]]},
        headers=facility_manager_headers,
    )
    assert revoked.json() == {"revoked": 1}
    assert client.get("/facility/room-screen/agenda", headers=device).status_code == 403


def test_a_new_code_ends_the_old_tablet(
    client, screen_on_task, facility_manager_headers
):
    task, who, screen, code, device = screen_on_task
    fresh = client.post(
        f"/facility/room-screens/{screen['id']}/code", headers=facility_manager_headers
    )
    assert fresh.status_code == 200 and fresh.json()["screen"]["status"] == "waiting"
    assert client.get("/facility/room-screen/agenda", headers=device).status_code == 403


def test_room_pin_rules(client, db, screen_on_task):
    from api.v1.users.models import User
    from core.security import hash_password

    task, who, *_ = screen_on_task
    me = _headers(db, who)
    for weak in ("111111", "123456", "987654", "12345", "abcdef"):
        assert (
            client.put(
                "/facility/me/room-pin", json={"pin": weak}, headers=me
            ).status_code
            == 422
        ), weak
    user = db.get(User, who)
    user.validation_pin = hash_password("482913")
    db.commit()
    same = client.put("/facility/me/room-pin", json={"pin": "482913"}, headers=me)
    assert (
        same.status_code == 422
        and "e-signature" in same.json()["details"]["fields"]["pin"]
    )
    ok = client.put("/facility/me/room-pin", json={"pin": "730418"}, headers=me)
    assert ok.status_code == 200 and ok.json()["has_pin"] is True
    assert client.get("/facility/me/room-pin", headers=me).json()["has_pin"] is True


def test_check_in_with_a_room_pin_and_the_lockout(
    client, db, screen_on_task, trained_people
):
    from api.v1.chatter.models import Message
    from api.v1.facility.planner.models import FacilityTaskCheckin

    task, who, screen, code, device = screen_on_task
    client.put(
        "/facility/me/room-pin", json={"pin": "730418"}, headers=_headers(db, who)
    )

    def check(user_id, pin):
        return client.post(
            "/facility/room-screen/check-in",
            json={
                "task_id": str(task.id),
                "user_id": str(user_id),
                "pin": pin,
                "action": "started",
            },
            headers=device,
        )

    outsider = next(
        (u for u in trained_people if u.id != who and str(u.id) not in str(task.id)),
        None,
    )
    on_task = {
        p["user_id"]
        for t in client.get("/facility/room-screen/agenda", headers=device).json()[
            "tasks"
        ]
        if t["task_id"] == str(task.id)
        for p in t["people"]
    }
    if outsider is not None and str(outsider.id) not in on_task:
        assert check(outsider.id, "730418").status_code == 422, (
            "only people on the task"
        )

    for _ in range(4):
        bad = check(who, "000999")
        assert (
            bad.status_code == 422
            and "isn't right" in bad.json()["details"]["fields"]["pin"]
        )
    last = check(who, "000999")
    assert "locked out" in last.json()["details"]["fields"]["pin"]
    locked = check(who, "730418")
    assert locked.status_code == 429, "even the right PIN waits out the lock"
    notes = [
        m.body or ""
        for m in db.query(Message).filter(Message.res_id == task.reservation_id)
    ]
    assert any("Room PIN locked" in n for n in notes)

    from api.v1.facility.planner.models import FacilityRoomPinAttempt

    db.query(FacilityRoomPinAttempt).filter(
        FacilityRoomPinAttempt.user_id == who
    ).delete()
    db.commit()
    ok = check(who, "730418")
    assert ok.status_code == 200, ok.text
    row = (
        db.query(FacilityTaskCheckin)
        .filter(FacilityTaskCheckin.task_id == task.id)
        .one()
    )
    assert (
        str(row.room_screen_id) == screen["id"]
        and row.user_id == who
        and row.action == "started"
    )


def test_the_screen_locks_after_many_wrong_pins(client, db, screen_on_task):
    from uuid import UUID

    from api.v1.facility.planner.models import FacilityRoomPinAttempt

    task, who, screen, code, device = screen_on_task
    for _ in range(10):
        db.add(
            FacilityRoomPinAttempt(
                company_id=task.company_id,
                user_id=who,
                room_screen_id=UUID(screen["id"]),
                task_id=task.id,
                ok=False,
            )
        )
    db.commit()
    resp = client.post(
        "/facility/room-screen/check-in",
        json={
            "task_id": str(task.id),
            "user_id": str(who),
            "pin": "730418",
            "action": "started",
        },
        headers=device,
    )
    assert resp.status_code == 429 and "this screen" in resp.json()["message"]
