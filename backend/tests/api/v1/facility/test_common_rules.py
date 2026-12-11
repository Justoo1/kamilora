"""QA common-bug rules (CLAUDE.md "QA common bugs", CB-01…CB-30) applied to
Facility: search that treats % and _ literally, column sorting, date order
under the right field, past-only necropsy dates, near-duplicate config names,
in-use deletes, closed-reservation locks and labels instead of state codes."""

import datetime as dt
import uuid

from api.v1.facility.models import ReservationState

from .conftest import (
    _make_amenity,
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
    _make_room_type,
    _make_service,
    _make_task_type,
    _required_reservation_fields,
)


def _payload(partner, room_id, **overrides):
    payload = {
        **_required_reservation_fields(partner),
        "partner_id": str(partner.id),
        "checkin_date": "2026-06-01",
        "checkout_date": "2026-06-05",
        "study_number": "STU-CB",
        "study_type": "in_life",
        "lines": [
            {
                "room_id": str(room_id),
                "check_in": "2026-06-01",
                "check_out": "2026-06-05",
            }
        ],
    }
    payload.update(overrides)
    return payload


# ── Search (CB-15) and sort ────────────────────────────────────────────────


def test_reservation_search_treats_percent_and_underscore_literally(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    tag = uuid.uuid4().hex[:6]
    literal = _make_reservation(
        db, seeded_company, partner, reservation_no=f"RES/{tag}/50%_OFF"
    )
    _make_reservation(db, seeded_company, partner, reservation_no=f"RES/{tag}/5000")

    resp = client.get(
        "/facility/reservations",
        params={"q": f"{tag}/50%_"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert [r["id"] for r in resp.json()["items"]] == [str(literal.id)]

    # A bare "%" matches only rows that actually contain one.
    resp = client.get(
        "/facility/reservations",
        params={"q": "%", "size": 100},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert all("%" in r["reservation_no"] for r in resp.json()["items"])


def test_reservation_list_sorts_by_clicked_column(
    client, db, seeded_company, facility_coordinator_headers
):
    tag = uuid.uuid4().hex[:6]
    zed = _make_partner(db, seeded_company, name=f"zed sponsor {tag}")
    alpha = _make_partner(db, seeded_company, name=f"Alpha sponsor {tag}")
    early = _make_reservation(
        db,
        seeded_company,
        zed,
        reservation_no=f"RES/{tag}/B",
        checkin_date=dt.date(2026, 3, 1),
        checkout_date=dt.date(2026, 3, 2),
    )
    late = _make_reservation(
        db,
        seeded_company,
        alpha,
        reservation_no=f"RES/{tag}/a",
        checkin_date=dt.date(2026, 4, 1),
        checkout_date=dt.date(2026, 4, 2),
    )

    def ids(sort):
        resp = client.get(
            "/facility/reservations",
            params={"q": tag, "sort": sort},
            headers=facility_coordinator_headers,
        )
        assert resp.status_code == 200, resp.text
        return [r["id"] for r in resp.json()["items"]]

    assert ids("checkin_date") == [str(early.id), str(late.id)]
    assert ids("-checkin_date") == [str(late.id), str(early.id)]
    # Case-insensitive text sort: "a" before "B", "Alpha" before "zed".
    assert ids("reservation_no") == [str(late.id), str(early.id)]
    assert ids("partner_name") == [str(late.id), str(early.id)]
    assert ids("-partner_name") == [str(early.id), str(late.id)]
    # Unknown key falls back to the default (newest check-in first).
    assert ids("bogus") == [str(late.id), str(early.id)]


def test_reservation_room_filter_still_works_with_partner_sort(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)
    resp = client.get(
        "/facility/reservations",
        params={"room_id": str(room.id), "sort": "-partner_name"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert [r["id"] for r in resp.json()["items"]] == [str(reservation.id)]


def test_config_lists_take_a_search_param(
    client, db, seeded_company, facility_manager_headers
):
    tag = uuid.uuid4().hex[:6]
    from api.v1.facility.models import Floor

    for floor_name in (f"Floor 10%{tag}", f"Floor 100{tag}"):
        db.add(Floor(company_id=seeded_company.id, name=floor_name))
    db.commit()
    _make_room_type(db, seeded_company, name=f"Suite {tag}")
    _make_amenity(db, seeded_company, name=f"Autoclave {tag}")
    _make_service(db, seeded_company, name=f"Blood draw {tag}")
    _make_room(db, seeded_company, name=f"Room_{tag}")
    _make_room(db, seeded_company, name=f"RoomX{tag}")

    def names(path, q):
        resp = client.get(path, params={"q": q}, headers=facility_manager_headers)
        assert resp.status_code == 200, resp.text
        return [row.get("name") or row.get("skill_name") for row in resp.json()]

    assert names("/facility/floors", f"10%{tag}") == [f"Floor 10%{tag}"]
    assert names("/facility/room-types", f"suite {tag}") == [f"Suite {tag}"]
    assert names("/facility/amenities", tag) == [f"Autoclave {tag}"]
    assert names("/facility/services", tag.upper()) == [f"Blood draw {tag}"]
    assert names("/facility/rooms", f"_{tag}") == [f"Room_{tag}"]


def test_task_type_list_searches_skill_name(
    client, db, seeded_company, facility_manager_headers
):
    from .conftest import _make_training_skill

    tag = uuid.uuid4().hex[:6]
    skill = _make_training_skill(db, seeded_company, name=f"Dosing {tag}")
    task_type = _make_task_type(db, seeded_company, skill=skill)
    resp = client.get(
        "/facility/task-types",
        params={"q": f"dosing {tag}"},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 200, resp.text
    assert [row["id"] for row in resp.json()] == [str(task_type.id)]


# ── Dates (CB-01 / CB-02) ──────────────────────────────────────────────────


def test_create_refuses_checkout_before_checkin_under_the_field(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    resp = client.post(
        "/facility/reservations",
        json=_payload(
            partner, room.id, checkin_date="2026-06-05", checkout_date="2026-06-01"
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    body = resp.json()
    assert (
        body["details"]["fields"]["checkout_date"]
        == "Check-out must be on or after Check-in."
    )


def test_patch_compares_merged_dates(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    created = client.post(
        "/facility/reservations",
        json=_payload(partner, room.id),
        headers=facility_coordinator_headers,
    )
    assert created.status_code == 201, created.text
    # Only check-in moves — past the stored check-out.
    resp = client.patch(
        f"/facility/reservations/{created.json()['id']}",
        json={"checkin_date": "2026-06-10"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["details"]["fields"]["checkout_date"] == (
        "Check-out must be on or after Check-in."
    )


def test_necropsy_date_cannot_be_in_the_future(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    today = dt.date.today()
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        state=ReservationState.confirm,
        checkin_date=today - dt.timedelta(days=2),
        checkout_date=today + dt.timedelta(days=30),
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation,
        room,
        check_in=reservation.checkin_date,
        check_out=reservation.checkout_date,
    )
    resp = client.post(
        f"/facility/reservations/{reservation.id}/necropsies",
        json={
            "date": (today + dt.timedelta(days=5)).isoformat(),
            "group": "main",
            "sex": "both",
            "count_removed": 1,
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["details"]["fields"]["date"] == (
        "Necropsy date can't be in the future."
    )


def test_invoice_due_date_before_invoice_date_is_a_field_error(
    client, db, seeded_company, facility_accountant_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db, seeded_company, partner, state=ReservationState.confirm
    )
    resp = client.post(
        f"/facility/reservations/{reservation.id}/generate-invoice",
        json={
            "journal_id": str(uuid.uuid4()),
            "account_id": str(uuid.uuid4()),
            "invoice_date": "2026-06-10",
            "due_date": "2026-06-01",
        },
        headers=facility_accountant_headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["details"]["fields"]["due_date"] == (
        "Due date must be on or after Invoice date."
    )


# ── Names (CB-13) ──────────────────────────────────────────────────────────


def test_config_names_are_trimmed_and_unique_ignoring_case_and_spaces(
    client, facility_manager_headers
):
    tag = uuid.uuid4().hex[:6]
    for path in (
        "/facility/floors",
        "/facility/room-types",
        "/facility/amenities",
        "/facility/services",
    ):
        first = client.post(
            path,
            json={"name": f"  Main   Wing {tag} "},
            headers=facility_manager_headers,
        )
        assert first.status_code == 201, first.text
        assert first.json()["name"] == f"Main Wing {tag}"

        dup = client.post(
            path,
            json={"name": f"main wing {tag.upper()}"},
            headers=facility_manager_headers,
        )
        assert dup.status_code == 409, dup.text
        assert "already exists" in dup.json()["details"]["fields"]["name"]

        blank = client.post(
            path, json={"name": "   "}, headers=facility_manager_headers
        )
        assert blank.status_code == 422, blank.text
        assert blank.json()["details"]["fields"]["name"] == "Name is required."


def test_room_rename_to_existing_name_is_refused(
    client, db, seeded_company, facility_manager_headers
):
    tag = uuid.uuid4().hex[:6]
    _make_room(db, seeded_company, name=f"Room A {tag}")
    other = _make_room(db, seeded_company, name=f"Room B {tag}")
    resp = client.put(
        f"/facility/rooms/{other.id}",
        json={"name": f"room a {tag}"},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["details"]["fields"]["name"] == (
        f"A room named 'room a {tag}' already exists."
    )
    # Renaming a room to its own name (different case) is fine.
    resp = client.put(
        f"/facility/rooms/{other.id}",
        json={"name": f"ROOM B {tag}"},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 200, resp.text


# ── In-use deletes (CB-28) ─────────────────────────────────────────────────


def test_room_type_delete_names_how_many_rooms_use_it(
    client, db, seeded_company, facility_admin_headers
):
    room_type = _make_room_type(db, seeded_company)
    _make_room(db, seeded_company, room_type_id=room_type.id)
    _make_room(db, seeded_company, room_type_id=room_type.id)
    resp = client.delete(
        f"/facility/room-types/{room_type.id}", headers=facility_admin_headers
    )
    assert resp.status_code == 409, resp.text
    assert "used by 2 rooms" in resp.json()["message"]


def test_task_type_delete_in_use_is_a_clear_409(
    client, db, seeded_company, facility_admin_headers
):
    from api.v1.facility.models import FacilityTask

    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    task_type = _make_task_type(db, seeded_company)
    db.add(
        FacilityTask(
            company_id=seeded_company.id,
            reservation_id=reservation.id,
            task_type_id=task_type.id,
            room_id=room.id,
            scheduled_start=dt.datetime(2026, 1, 2, 9, tzinfo=dt.UTC),
            scheduled_end=dt.datetime(2026, 1, 2, 10, tzinfo=dt.UTC),
        )
    )
    db.commit()
    resp = client.delete(
        f"/facility/task-types/{task_type.id}", headers=facility_admin_headers
    )
    assert resp.status_code == 409, resp.text
    assert "used by 1 task" in resp.json()["message"]


# ── Lifecycle (CB-27) ──────────────────────────────────────────────────────


def test_services_locked_once_invoiced_or_cancelled(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    service = _make_service(db, seeded_company)
    cancelled = _make_reservation(
        db, seeded_company, partner, state=ReservationState.cancel
    )
    resp = client.post(
        f"/facility/reservations/{cancelled.id}/services",
        json={"service_id": str(service.id), "quantity": 1},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert "cancelled" in resp.json()["message"]


def test_occupancy_locked_on_done_reservation(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db, seeded_company, partner, state=ReservationState.done
    )
    line = _make_reservation_line(db, seeded_company, reservation, room)
    resp = client.patch(
        f"/facility/reservation-lines/{line.id}/occupancy",
        json={"entries": [{"date": "2026-01-02", "test_system_count": 3}]},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert "'Done'" in resp.json()["message"]


def test_inactive_room_cannot_be_booked(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company, is_active=False)
    resp = client.post(
        "/facility/reservations",
        json=_payload(partner, room.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "inactive" in resp.json()["details"]["fields"]["room_ids"]


def test_other_tenants_room_cannot_be_booked(
    client, db, seeded_company, fresh_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    foreign_room = _make_room(db, fresh_company)
    resp = client.post(
        "/facility/reservations",
        json=_payload(partner, foreign_room.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 404, resp.text


def test_alert_list_search_is_literal(client, facility_manager_headers):
    resp = client.get(
        "/facility/alerts", params={"q": "%"}, headers=facility_manager_headers
    )
    assert resp.status_code == 200, resp.text
    assert all(
        "%" in a["employee_name"] or "%" in (a["manager_name"] or "")
        for a in resp.json()
    )
