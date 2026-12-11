"""Today's Activity Dashboard — the company-wide "what's happening today"
kiosk view (legacy parity: the `facility_reservation` module's Events
Dashboard client action).

Unlike `/tasks/my-today` (ERP-527, one technician's own day), this endpoint
is unfiltered by assignee — it must show every occurrence in the company —
and it carries personnel display names plus a study colour, neither of which
`/tasks/my-today` needs since the caller already knows who they are.
"""

from datetime import date, timedelta

from .test_today_tasks import (
    _child_task_assigned_to,
    _make_technician,
    _task_assigned_to,
)

TODAY = date(2026, 9, 21)  # a Monday, clear of the other facility tests' days
TOMORROW = TODAY + timedelta(days=1)


def _today_dashboard(client, headers, *, today):
    resp = client.get(
        "/facility/dashboard/today",
        params={"today": today.isoformat()},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_dashboard_is_company_wide_not_filtered_by_caller(
    client, db, seeded_company, facility_coordinator_headers
):
    """The whole point of the kiosk view: two different technicians' tasks
    both show up for a caller who is neither of them (the coordinator)."""
    tech_a, _ = _make_technician(client, db, seeded_company)
    tech_b, _ = _make_technician(client, db, seeded_company)
    task_a, res_a, room_a, type_a = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech_a, day=TODAY
    )
    task_b, res_b, room_b, type_b = _task_assigned_to(
        client,
        db,
        seeded_company,
        facility_coordinator_headers,
        tech_b,
        day=TODAY,
        hour=13,
    )

    body = _today_dashboard(client, facility_coordinator_headers, today=TODAY)

    assert body["date"] == TODAY.isoformat()
    ids = [item["id"] for item in body["items"]]
    assert task_a["id"] in ids
    assert task_b["id"] in ids
    # Sorted by scheduled_start — task_a (09:00) before task_b (13:00).
    assert ids.index(task_a["id"]) < ids.index(task_b["id"])


def test_dashboard_includes_both_occurrence_kinds_with_personnel_names(
    client, db, seeded_company, facility_coordinator_headers
):
    tech, _ = _make_technician(client, db, seeded_company)
    task, task_reservation, room, task_type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )
    child_task, child_reservation, child_type = _child_task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    body = _today_dashboard(client, facility_coordinator_headers, today=TODAY)
    by_id = {item["id"]: item for item in body["items"]}

    task_item = by_id[task["id"]]
    assert task_item["kind"] == "task"
    assert task_item["room_name"] == room.name
    assert task_item["reservation_no"] == task_reservation.reservation_no
    assert task_item["personnel_names"] != []

    child_item = by_id[child_task["id"]]
    assert child_item["kind"] == "child_task"
    # A child task has no room column of its own; the card shows the room(s)
    # its reservation is booked in, where the work happens.
    from api.v1.facility.models import FacilityReservationLine, Room

    child_rooms = [
        name
        for (name,) in db.query(Room.name)
        .join(FacilityReservationLine, FacilityReservationLine.room_id == Room.id)
        .filter(FacilityReservationLine.reservation_id == child_reservation.id)
    ]
    assert child_item["room_name"] == ", ".join(child_rooms)
    assert child_item["child_task_kind"] is not None
    assert child_item["reservation_no"] == child_reservation.reservation_no
    assert child_item["personnel_names"] != []


def test_dashboard_lists_everyone_involved_with_their_role(
    client, db, seeded_company, facility_coordinator_headers
):
    """The card names the organizer (who created the activity) alongside the
    assigned technician and the reservation's study team, each with a role."""
    tech, _ = _make_technician(client, db, seeded_company)
    task, reservation, _room, _type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )
    reservation.study_director = "Dr. Director"
    db.commit()

    body = _today_dashboard(client, facility_coordinator_headers, today=TODAY)
    item = next(i for i in body["items"] if i["id"] == task["id"])
    roles = {person["name"]: person["roles"] for person in item["people"]}

    assert any("Organizer (created this activity)" in r for r in roles.values()), roles
    assert any("Assigned to perform the task" in r for r in roles.values()), roles
    assert roles["Dr. Director"] == ["Study Director"]


def test_dashboard_excludes_occurrences_outside_the_requested_day(
    client, db, seeded_company, facility_coordinator_headers
):
    tech, _ = _make_technician(client, db, seeded_company)
    today_task, _res, _room, _type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )
    tomorrow_task, _res2, _room2, _type2 = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TOMORROW
    )

    today_ids = [
        item["id"]
        for item in _today_dashboard(client, facility_coordinator_headers, today=TODAY)[
            "items"
        ]
    ]
    assert today_task["id"] in today_ids
    assert tomorrow_task["id"] not in today_ids

    tomorrow_ids = [
        item["id"]
        for item in _today_dashboard(
            client, facility_coordinator_headers, today=TOMORROW
        )["items"]
    ]
    assert tomorrow_task["id"] in tomorrow_ids
    assert today_task["id"] not in tomorrow_ids


def test_dashboard_resolves_study_colour_from_reservation_study_number(
    client, db, seeded_company, facility_coordinator_headers
):
    tech, _ = _make_technician(client, db, seeded_company)
    task, reservation, _room, _type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    color_resp = client.post(
        f"/facility/reservations/{reservation.id}/color-scheme",
        json={"color": "#ff9900", "study_number": "STU-DASH-1"},
        headers=facility_coordinator_headers,
    )
    assert color_resp.status_code == 201, color_resp.text

    db.expire_all()
    reservation.study_number = "STU-DASH-1"
    db.add(reservation)
    db.commit()

    body = _today_dashboard(client, facility_coordinator_headers, today=TODAY)
    item = next(i for i in body["items"] if i["id"] == task["id"])
    assert item["color"] == "#ff9900"
    assert item["study_number"] == "STU-DASH-1"


def test_dashboard_read_only_facility_user_can_view(
    client, db, seeded_company, facility_coordinator_headers
):
    """A Facility User (read-only) is exactly who a lobby kiosk logs in as —
    the endpoint must not require anything beyond facility.read."""
    tech, tech_headers = _make_technician(client, db, seeded_company)
    _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    resp = client.get(
        "/facility/dashboard/today",
        params={"today": TODAY.isoformat()},
        headers=tech_headers,
    )
    assert resp.status_code == 200, resp.text


def test_dashboard_card_carries_reservation_context(
    client, db, seeded_company, facility_coordinator_headers
):
    """The card explains the activity: sponsor, species, how many test
    systems, and the reservation's dates — not just bare codes."""
    tech, _ = _make_technician(client, db, seeded_company)
    task, reservation, _room, _type = _task_assigned_to(
        client, db, seeded_company, facility_coordinator_headers, tech, day=TODAY
    )

    body = _today_dashboard(client, facility_coordinator_headers, today=TODAY)
    item = next(i for i in body["items"] if i["id"] == task["id"])

    assert item["sponsor_name"] == reservation.partner.name
    assert item["checkin_date"] == reservation.checkin_date.isoformat()
    assert item["checkout_date"] == reservation.checkout_date.isoformat()
    assert item["test_system_count"] is not None
    assert item["child_task_kind"] is None
