"""Study-number → colour schemes, and the colour they denormalize onto the
scheduler's task blocks (legacy Odoo's "Color Scheme", rebuilt).

The load-bearing behaviour under test throughout: a colour scheme is *authored*
against one reservation but *consumed* by matching the study number as text,
company-wide — so two reservations sharing a study number share its colour
without either re-entering it. A reservation's *own* colour row takes
precedence, though: two reservations on one study that each set a colour each
show their own. See FacilityReservationColorScheme's own note.
"""

import uuid
from datetime import date, datetime

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
    _make_task_type,
)

COLOR_DAY = date(2026, 10, 5)  # a Monday, clear of the other facility tests' days


def _iso(day: date, hour: int, minute: int = 0) -> str:
    return datetime(day.year, day.month, day.day, hour, minute).isoformat() + "Z"


def _reservation_with_study(client, db, company, headers, study_number, *, hour=9):
    """A reservation carrying `study_number`, plus one standalone FacilityTask
    on COLOR_DAY. The task is unstaffed, so it shows up in the open-tasks queue
    the scheduler renders from."""
    partner = _make_partner(db, company)
    room = _make_room(db, company)
    reservation = _make_reservation(
        db,
        company,
        partner,
        checkin_date=COLOR_DAY,
        checkout_date=COLOR_DAY,
        study_number=study_number,
    )
    _make_reservation_line(db, company, reservation, room)
    task_type = _make_task_type(db, company)

    resp = client.post(
        "/facility/tasks",
        json={
            "reservation_id": str(reservation.id),
            "task_type_id": str(task_type.id),
            "room_id": str(room.id),
            "scheduled_start": _iso(COLOR_DAY, hour),
            "scheduled_end": _iso(COLOR_DAY, hour, 30),
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return reservation, resp.json()


def _open_tasks(client, headers, *, day=COLOR_DAY):
    resp = client.get(
        f"/facility/tasks/open?date_from={day.isoformat()}&date_to={day.isoformat()}",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return {item["id"]: item for item in resp.json()}


# ── CRUD ───────────────────────────────────────────────────────────────────


def test_create_color_scheme_defaults_study_number_from_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db, seeded_company, partner, study_number=f"S-{uuid.uuid4().hex[:6]}"
    )

    resp = client.post(
        f"/facility/reservations/{reservation.id}/color-scheme",
        json={"color": "#ff8800"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    schemes = resp.json()["color_schemes"]
    assert len(schemes) == 1
    assert schemes[0]["study_number"] == reservation.study_number
    assert schemes[0]["color"] == "#ff8800"


def test_create_color_scheme_accepts_explicit_study_number(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db, seeded_company, partner, study_number="RESERVATION-OWN"
    )
    other_study = f"OTHER-{uuid.uuid4().hex[:6]}"

    resp = client.post(
        f"/facility/reservations/{reservation.id}/color-scheme",
        json={"study_number": other_study, "color": "#00aaff"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["color_schemes"][0]["study_number"] == other_study


def test_create_color_scheme_requires_a_study_number_somewhere(
    client, db, seeded_company, facility_coordinator_headers
):
    """No study number on the reservation and none supplied — nothing to key
    the colour on, so 422 rather than a row that can never be matched."""
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner, study_number=None)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/color-scheme",
        json={"color": "#123456"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_create_color_scheme_rejects_non_hex_color(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner, study_number="S-HEX")

    for bad in ["red", "#fff", "ff8800", "#gggggg", "#ff88000"]:
        resp = client.post(
            f"/facility/reservations/{reservation.id}/color-scheme",
            json={"color": bad},
            headers=facility_coordinator_headers,
        )
        assert resp.status_code == 422, f"{bad!r} should be rejected: {resp.text}"


def test_list_and_delete_color_scheme(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db, seeded_company, partner, study_number=f"S-{uuid.uuid4().hex[:6]}"
    )
    create_resp = client.post(
        f"/facility/reservations/{reservation.id}/color-scheme",
        json={"color": "#abcdef"},
        headers=facility_coordinator_headers,
    )
    scheme_id = create_resp.json()["color_schemes"][0]["id"]

    # The list is folded into the reservation detail read, not a separate GET.
    detail_resp = client.get(
        f"/facility/reservations/{reservation.id}",
        headers=facility_coordinator_headers,
    )
    assert [s["id"] for s in detail_resp.json()["color_schemes"]] == [scheme_id]

    delete_resp = client.delete(
        f"/facility/reservations/{reservation.id}/color-scheme/{scheme_id}",
        headers=facility_coordinator_headers,
    )
    assert delete_resp.status_code == 200, delete_resp.text
    assert delete_resp.json()["color_schemes"] == []


def test_delete_unknown_color_scheme_404s(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner, study_number="S-404")
    resp = client.delete(
        f"/facility/reservations/{reservation.id}/color-scheme/{uuid.uuid4()}",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 404, resp.text


def test_color_scheme_write_requires_facility_update(
    client, db, seeded_company, facility_user_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner, study_number="S-PERM")
    resp = client.post(
        f"/facility/reservations/{reservation.id}/color-scheme",
        json={"color": "#010203"},
        headers=facility_user_headers,
    )
    assert resp.status_code == 403, resp.text


def test_color_scheme_cross_tenant_reservation_404s(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner, study_number="S-XT")
    other_partner = _make_partner(db, seeded_company)
    _ = other_partner
    resp = client.post(
        f"/facility/reservations/{uuid.uuid4()}/color-scheme",
        json={"color": "#040506"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 404, resp.text
    # Sanity: the real one still works, so the 404 above was about the id.
    assert (
        client.post(
            f"/facility/reservations/{reservation.id}/color-scheme",
            json={"color": "#040506"},
            headers=facility_coordinator_headers,
        ).status_code
        == 201
    )


# ── denormalization onto the scheduler's blocks ─────────────────────────────


def test_open_task_carries_study_color(
    client, db, seeded_company, facility_coordinator_headers
):
    study = f"COLOR-{uuid.uuid4().hex[:6]}"
    reservation, task = _reservation_with_study(
        client, db, seeded_company, facility_coordinator_headers, study
    )

    # Before any colour scheme: the field is present but null.
    assert (
        _open_tasks(client, facility_coordinator_headers)[task["id"]]["study_color"]
        is None
    )

    client.post(
        f"/facility/reservations/{reservation.id}/color-scheme",
        json={"color": "#3366cc"},
        headers=facility_coordinator_headers,
    )
    assert (
        _open_tasks(client, facility_coordinator_headers)[task["id"]]["study_color"]
        == "#3366cc"
    )


def test_study_color_matches_by_text_across_reservations(
    client, db, seeded_company, facility_coordinator_headers
):
    """The legacy lookup shape: the colour is keyed on the study *number*, not
    on the reservation it was entered against — so a second reservation with
    the same study number inherits it without its own colour-scheme row."""
    study = f"SHARED-{uuid.uuid4().hex[:6]}"
    reservation_a, task_a = _reservation_with_study(
        client, db, seeded_company, facility_coordinator_headers, study, hour=9
    )
    _reservation_b, task_b = _reservation_with_study(
        client, db, seeded_company, facility_coordinator_headers, study, hour=11
    )

    # Authored against reservation A only.
    create_resp = client.post(
        f"/facility/reservations/{reservation_a.id}/color-scheme",
        json={"color": "#7733aa"},
        headers=facility_coordinator_headers,
    )
    assert create_resp.status_code == 201, create_resp.text

    items = _open_tasks(client, facility_coordinator_headers)
    assert items[task_a["id"]]["study_color"] == "#7733aa"
    assert items[task_b["id"]]["study_color"] == "#7733aa"


def test_each_reservation_keeps_its_own_color_on_a_shared_study(
    client, db, seeded_company, facility_coordinator_headers
):
    """Two reservations on the same study, each with its own colour: each
    shows the colour set on it, not whichever was entered first."""
    study = f"OWN-{uuid.uuid4().hex[:6]}"
    reservation_a, task_a = _reservation_with_study(
        client, db, seeded_company, facility_coordinator_headers, study, hour=9
    )
    reservation_b, task_b = _reservation_with_study(
        client, db, seeded_company, facility_coordinator_headers, study, hour=11
    )
    for reservation, color in ((reservation_a, "#5b0a7a"), (reservation_b, "#e8a6a3")):
        resp = client.post(
            f"/facility/reservations/{reservation.id}/color-scheme",
            json={"color": color},
            headers=facility_coordinator_headers,
        )
        assert resp.status_code == 201, resp.text

    items = _open_tasks(client, facility_coordinator_headers)
    assert items[task_a["id"]]["study_color"] == "#5b0a7a"
    assert items[task_b["id"]]["study_color"] == "#e8a6a3"


def test_study_color_does_not_leak_to_a_different_study(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation_a, task_a = _reservation_with_study(
        client,
        db,
        seeded_company,
        facility_coordinator_headers,
        f"MINE-{uuid.uuid4().hex[:6]}",
        hour=13,
    )
    _reservation_b, task_b = _reservation_with_study(
        client,
        db,
        seeded_company,
        facility_coordinator_headers,
        f"THEIRS-{uuid.uuid4().hex[:6]}",
        hour=15,
    )
    client.post(
        f"/facility/reservations/{reservation_a.id}/color-scheme",
        json={"color": "#0f0f0f"},
        headers=facility_coordinator_headers,
    )

    items = _open_tasks(client, facility_coordinator_headers)
    assert items[task_a["id"]]["study_color"] == "#0f0f0f"
    assert items[task_b["id"]]["study_color"] is None


def test_personnel_schedule_carries_study_color(
    client, db, seeded_company, facility_coordinator_headers
):
    """SchedulerGrid renders assigned blocks from the personnel-schedule read,
    so the tint has to be on that response too — not just /tasks/open."""
    from .test_schedule_details import _make_user

    study = f"SCHED-{uuid.uuid4().hex[:6]}"
    reservation, task = _reservation_with_study(
        client, db, seeded_company, facility_coordinator_headers, study, hour=17
    )
    client.post(
        f"/facility/reservations/{reservation.id}/color-scheme",
        json={"color": "#22bb55"},
        headers=facility_coordinator_headers,
    )
    user = _make_user(client, db, seeded_company)
    assign_resp = client.post(
        f"/facility/tasks/{task['id']}/assign",
        json={"user_id": str(user.id)},
        headers=facility_coordinator_headers,
    )
    assert assign_resp.status_code == 200, assign_resp.text

    resp = client.get(
        f"/facility/personnel/{user.id}/schedule"
        f"?date_from={COLOR_DAY.isoformat()}&date_to={COLOR_DAY.isoformat()}",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    blocks = {item["id"]: item for item in resp.json()}
    assert blocks[task["id"]]["study_color"] == "#22bb55"


def test_study_color_is_company_scoped(
    client, db, seeded_company, fresh_company, facility_coordinator_headers
):
    """A colour authored in another tenant must not tint this tenant's blocks,
    even when the study numbers happen to match."""
    from api.v1.facility.models import FacilityReservationColorScheme

    study = f"TENANT-{uuid.uuid4().hex[:6]}"
    _reservation, task = _reservation_with_study(
        client, db, seeded_company, facility_coordinator_headers, study, hour=8
    )
    other_partner = _make_partner(db, fresh_company)
    other_reservation = _make_reservation(
        db, fresh_company, other_partner, study_number=study
    )
    db.add(
        FacilityReservationColorScheme(
            company_id=fresh_company.id,
            reservation_id=other_reservation.id,
            study_number=study,
            color="#ffffff",
        )
    )
    db.commit()

    assert (
        _open_tasks(client, facility_coordinator_headers)[task["id"]]["study_color"]
        is None
    )
