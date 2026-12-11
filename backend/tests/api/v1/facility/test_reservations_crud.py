"""Reservation CRUD (ERP-505)."""

import re
from datetime import date

from .conftest import (
    _make_account,
    _make_journal,
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
    _make_species,
    _required_reservation_fields,
)


def _confirm(client, headers, reservation_id):
    client.post(
        f"/facility/reservations/{reservation_id}/set-tentative", headers=headers
    )
    return client.post(
        f"/facility/reservations/{reservation_id}/confirm", headers=headers
    )


def _reservation_payload(partner, room_id, **overrides):
    payload = {
        **_required_reservation_fields(partner),
        "partner_id": str(partner.id),
        "checkin_date": "2026-06-01",
        "checkout_date": "2026-06-05",
        # is_study_related defaults to true, which makes the sponsor, study
        # number and study type mandatory — the default payload therefore
        # carries all three (see test_is_study_related.py for the toggle).
        "study_number": "STU-DEFAULT",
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


def test_create_reservation_happy_path(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    resp = client.post(
        "/facility/reservations",
        json=_reservation_payload(partner, room.id),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["state"] == "draft"
    assert re.fullmatch(r"R/\d{5,}", body["reservation_no"]), (
        "the legacy system's format"
    )
    assert len(body["lines"]) == 1
    assert body["lines"][0]["room_id"] == str(room.id)


def test_new_numbers_carry_on_after_migrated_ones(
    client, db, seeded_company, facility_coordinator_headers
):
    """After the migration brings the legacy system's reservations over ("R/00426"),
    a new reservation takes the next number."""
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)

    def create():
        resp = client.post(
            "/facility/reservations",
            json=_reservation_payload(partner, room.id),
            headers=facility_coordinator_headers,
        )
        assert resp.status_code == 201, resp.text
        return int(resp.json()["reservation_no"][2:])

    first = create()
    # A migrated reservation far ahead of the counter.
    migrated = first + 500
    _make_reservation(db, seeded_company, partner, reservation_no=f"R/{migrated:05d}")
    assert create() == migrated + 1
    # Numbers in another shape (a test's, or the old RES/2026/00017) don't count.
    _make_reservation(db, seeded_company, partner, reservation_no="RES/2099/99999")
    assert create() == migrated + 2


def test_create_reservation_empty_lines_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    payload = _reservation_payload(partner, "00000000-0000-0000-0000-000000000000")
    payload["lines"] = []
    resp = client.post(
        "/facility/reservations", json=payload, headers=facility_coordinator_headers
    )
    assert resp.status_code == 422, resp.text


def test_create_reservation_bad_dates_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    payload = _reservation_payload(
        partner, room.id, checkin_date="2026-06-05", checkout_date="2026-06-01"
    )
    resp = client.post(
        "/facility/reservations", json=payload, headers=facility_coordinator_headers
    )
    assert resp.status_code == 422, resp.text


def test_list_reservations_pagination_cap(
    client, db, seeded_company, facility_coordinator_headers
):
    resp = client.get(
        "/facility/reservations?size=500", headers=facility_coordinator_headers
    )
    assert resp.status_code == 422, resp.text

    resp = client.get(
        "/facility/reservations?size=100", headers=facility_coordinator_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["size"] == 100


def test_list_reservations_filter_by_state(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    _make_reservation(db, seeded_company, partner, state="tentative")
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    # Also scoped to this test's own partner: under the full suite, seeded_company
    # is shared across thousands of tests, so `state=draft` alone can match far
    # more rows than fit on the default page, pushing this test's own reservation
    # off it (see feedback_shared_tenant_test_limit).
    resp = client.get(
        f"/facility/reservations?state=draft&partner_id={partner.id}",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()["items"]}
    assert str(reservation.id) in ids


def test_list_reservations_filter_by_partner(
    client, db, seeded_company, facility_coordinator_headers
):
    partner_a = _make_partner(db, seeded_company)
    partner_b = _make_partner(db, seeded_company)
    reservation_a = _make_reservation(db, seeded_company, partner_a)
    _make_reservation(db, seeded_company, partner_b)

    resp = client.get(
        f"/facility/reservations?partner_id={partner_a.id}",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()["items"]}
    assert str(reservation_a.id) in ids
    assert all(item["partner_id"] == str(partner_a.id) for item in resp.json()["items"])


def test_list_reservations_filter_by_date_range(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    in_range = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 7, 1),
        checkout_date=date(2026, 7, 5),
    )
    out_of_range = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2026, 9, 1),
        checkout_date=date(2026, 9, 5),
    )

    # Also scoped to this test's own partner: under the full suite, seeded_company
    # is shared across thousands of tests, so a hardcoded date range alone can
    # match far more rows than fit on the default page (see
    # feedback_shared_tenant_test_limit).
    resp = client.get(
        f"/facility/reservations?date_from=2026-07-01&date_to=2026-07-31&partner_id={partner.id}",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()["items"]}
    assert str(in_range.id) in ids
    assert str(out_of_range.id) not in ids


def test_list_reservations_filter_by_room(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room_a = _make_room(db, seeded_company)
    room_b = _make_room(db, seeded_company)
    reservation_a = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation_a, room_a)
    reservation_b = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation_b, room_b)

    resp = client.get(
        f"/facility/reservations?room_id={room_a.id}",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()["items"]}
    assert str(reservation_a.id) in ids
    assert str(reservation_b.id) not in ids


def test_list_reservations_tenant_isolation(
    client, db, seeded_company, facility_coordinator_headers, other_tenant_headers
):
    partner = _make_partner(db, seeded_company)
    _make_reservation(db, seeded_company, partner)

    resp = client.get("/facility/reservations", headers=other_tenant_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []


def test_get_reservation_detail(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    resp = client.get(
        f"/facility/reservations/{reservation.id}", headers=facility_coordinator_headers
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["lines"]) == 1


def test_get_reservation_not_found(client, facility_coordinator_headers):
    import uuid

    resp = client.get(
        f"/facility/reservations/{uuid.uuid4()}", headers=facility_coordinator_headers
    )
    assert resp.status_code == 404, resp.text


def test_update_reservation_while_draft_succeeds(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    species = _make_species(db, seeded_company, name="Draft Update Mouse")

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"species_id": str(species.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["species_id"] == str(species.id)
    # Denormalized for display — resolved from HR's catalog, not stored here.
    assert resp.json()["species_name"] == "Draft Update Mouse"


def test_update_reservation_rejects_unknown_species(
    client, db, seeded_company, facility_coordinator_headers
):
    import uuid as _uuid

    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"species_id": str(_uuid.uuid4())},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_update_reservation_rejects_cross_company_species(
    client, db, seeded_company, fresh_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    other_species = _make_species(db, fresh_company)

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"species_id": str(other_species.id)},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text


def test_update_reservation_while_confirmed_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner, state="confirm")

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"no_of_test_systems": 4},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text


def test_delete_removes_reservation_entirely(
    client, db, seeded_company, facility_manager_headers
):
    from api.v1.facility.models import FacilityReservation

    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    reservation_id = reservation.id

    resp = client.delete(
        f"/facility/reservations/{reservation_id}", headers=facility_manager_headers
    )
    assert resp.status_code == 204, resp.text

    list_resp = client.get("/facility/reservations", headers=facility_manager_headers)
    ids = {item["id"] for item in list_resp.json()["items"]}
    assert str(reservation_id) not in ids

    detail_resp = client.get(
        f"/facility/reservations/{reservation_id}", headers=facility_manager_headers
    )
    assert detail_resp.status_code == 404, detail_resp.text

    assert db.query(FacilityReservation).filter_by(id=reservation_id).first() is None


def test_delete_frees_room_in_calendar_grid(
    client, db, seeded_company, facility_manager_headers
):
    """Regression test: a deleted reservation must stop blocking its room in
    the Room Availability grid — previously the delete only flipped
    is_active, which the grid query never filtered on."""
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date="2026-06-01",
        checkout_date="2026-06-05",
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation,
        room,
        check_in="2026-06-01",
        check_out="2026-06-05",
    )

    grid_resp = client.get(
        "/facility/rooms/calendar-grid",
        params={"date_from": "2026-06-01", "date_to": "2026-06-10"},
        headers=facility_manager_headers,
    )
    rows = {row["room_id"]: row for row in grid_resp.json()}
    assert len(rows[str(room.id)]["reservations"]) == 1

    resp = client.delete(
        f"/facility/reservations/{reservation.id}", headers=facility_manager_headers
    )
    assert resp.status_code == 204, resp.text

    grid_resp = client.get(
        "/facility/rooms/calendar-grid",
        params={"date_from": "2026-06-01", "date_to": "2026-06-10"},
        headers=facility_manager_headers,
    )
    rows = {row["room_id"]: row for row in grid_resp.json()}
    assert rows[str(room.id)]["reservations"] == []


def test_facility_user_gets_403_on_writes(
    client, db, seeded_company, facility_user_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    resp = client.post(
        "/facility/reservations",
        json=_reservation_payload(partner, room.id),
        headers=facility_user_headers,
    )
    assert resp.status_code == 403, resp.text


def test_facility_coordinator_gets_403_on_delete(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    resp = client.delete(
        f"/facility/reservations/{reservation.id}", headers=facility_coordinator_headers
    )
    assert resp.status_code == 403, resp.text


def test_delete_blocked_when_reservation_has_invoice(
    client,
    db,
    seeded_company,
    facility_coordinator_headers,
    facility_manager_headers,
    facility_accountant_headers,
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date="2026-06-01",
        checkout_date="2026-06-03",
    )
    _make_reservation_line(
        db,
        seeded_company,
        reservation,
        room,
        check_in="2026-06-01",
        check_out="2026-06-03",
    )
    assert (
        _confirm(client, facility_coordinator_headers, reservation.id).status_code
        == 200
    )

    journal = _make_journal(db, seeded_company)
    account = _make_account(db, seeded_company)
    invoice_resp = client.post(
        f"/facility/reservations/{reservation.id}/generate-invoice",
        json={
            "journal_id": str(journal.id),
            "account_id": str(account.id),
            "invoice_date": "2026-06-10",
        },
        headers=facility_accountant_headers,
    )
    assert invoice_resp.status_code == 201, invoice_resp.text

    resp = client.delete(
        f"/facility/reservations/{reservation.id}", headers=facility_manager_headers
    )
    assert resp.status_code == 409, resp.text
    assert "invoice" in resp.json()["message"].lower()

    detail_resp = client.get(
        f"/facility/reservations/{reservation.id}", headers=facility_manager_headers
    )
    assert detail_resp.status_code == 200, detail_resp.text


def test_bulk_delete_partial_success_and_failure(
    client,
    db,
    seeded_company,
    facility_coordinator_headers,
    facility_manager_headers,
    facility_accountant_headers,
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)

    deletable = _make_reservation(db, seeded_company, partner)
    invoiced = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date="2026-06-01",
        checkout_date="2026-06-03",
    )
    _make_reservation_line(
        db,
        seeded_company,
        invoiced,
        room,
        check_in="2026-06-01",
        check_out="2026-06-03",
    )
    assert (
        _confirm(client, facility_coordinator_headers, invoiced.id).status_code == 200
    )
    journal = _make_journal(db, seeded_company)
    account = _make_account(db, seeded_company)
    invoice_resp = client.post(
        f"/facility/reservations/{invoiced.id}/generate-invoice",
        json={
            "journal_id": str(journal.id),
            "account_id": str(account.id),
            "invoice_date": "2026-06-10",
        },
        headers=facility_accountant_headers,
    )
    assert invoice_resp.status_code == 201, invoice_resp.text

    resp = client.post(
        "/facility/reservations/bulk-delete",
        json={"reservation_ids": [str(deletable.id), str(invoiced.id)]},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["deleted_ids"] == [str(deletable.id)]
    assert len(body["failed"]) == 1
    assert body["failed"][0]["id"] == str(invoiced.id)
    assert "invoice" in body["failed"][0]["reason"].lower()

    from api.v1.facility.models import FacilityReservation

    assert db.query(FacilityReservation).filter_by(id=deletable.id).first() is None
    db.refresh(invoiced)
    assert invoiced.is_active is True
    assert invoiced.invoice_id is not None


# ── legacy-parity form fields: personnel snapshots + "date entered" ─────────


def test_create_reservation_accepts_personnel_snapshot_fields(
    client, db, seeded_company, facility_coordinator_headers
):
    """study_director/coordinator/lead_technician are plain snapshot text, not
    references — anything a coordinator types is stored verbatim."""
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    resp = client.post(
        "/facility/reservations",
        json=_reservation_payload(
            partner,
            room.id,
            study_director="Dr. Ada Byron",
            coordinator="Grace Hopper",
            lead_technician="Alan Turing",
        ),
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["study_director"] == "Dr. Ada Byron"
    assert body["coordinator"] == "Grace Hopper"
    assert body["lead_technician"] == "Alan Turing"


def test_reservation_response_exposes_created_at(
    client, db, seeded_company, facility_coordinator_headers
):
    """The read-only "Reservation Entered" display — BaseModel's created_at,
    surfaced on the response rather than a new column."""
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    create_resp = client.post(
        "/facility/reservations",
        json=_reservation_payload(partner, room.id),
        headers=facility_coordinator_headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    assert create_resp.json()["created_at"] is not None

    get_resp = client.get(
        f"/facility/reservations/{create_resp.json()['id']}",
        headers=facility_coordinator_headers,
    )
    assert get_resp.json()["created_at"] == create_resp.json()["created_at"]


def test_update_reservation_patches_personnel_snapshot_fields(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        study_director="Original Director",
        coordinator="Original Coordinator",
    )

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"study_director": "New Director", "lead_technician": "New Tech"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["study_director"] == "New Director"
    assert body["lead_technician"] == "New Tech"
    # Omitted from the PATCH body, so untouched (model_dump(exclude_unset=True)).
    assert body["coordinator"] == "Original Coordinator"


def test_update_reservation_can_clear_personnel_snapshot_field(
    client, db, seeded_company, facility_coordinator_headers
):
    """An explicit null clears the field — distinct from omitting it."""
    partner = _make_partner(db, seeded_company)
    reservation = _make_reservation(
        db, seeded_company, partner, coordinator="Someone Who Left"
    )
    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"coordinator": None},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["coordinator"] is None


# ---------------------------------------------------------------------------
# A date-range edit must not strand already-created scheduled work: the PATCH
# is rejected outright (never silently trimmed or shifted) and names the
# offending occurrence.
# ---------------------------------------------------------------------------


def _reservation_with_schedule(client, db, company, headers, *, pattern="every_day"):
    """A draft reservation spanning 2026-06-01..05 with a materialized schedule
    detail, so there is real FacilityTask work inside the original window."""
    from .conftest import _make_reservation_line, _make_task_type
    from .test_schedule_details import _make_user

    partner = _make_partner(db, company)
    room = _make_room(db, company)
    reservation = _make_reservation(
        db,
        company,
        partner,
        checkin_date=date(2026, 6, 1),
        checkout_date=date(2026, 6, 5),
    )
    _make_reservation_line(db, company, reservation, room)
    task_type = _make_task_type(db, company)
    user = _make_user(client, db, company)

    resp = client.post(
        f"/facility/reservations/{reservation.id}/schedule-details",
        json={
            "task_type_id": str(task_type.id),
            "schedule_pattern": pattern,
            "start_date": "2026-06-01",
            "start_time": "09:00:00",
            "personnel_links": [{"user_id": str(user.id), "is_primary": True}],
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return reservation, task_type, resp.json()


def test_update_reservation_rejects_checkout_that_strands_a_task(
    client, db, seeded_company, facility_coordinator_headers
):
    from .conftest import _task_type_name

    reservation, task_type, _detail = _reservation_with_schedule(
        client, db, seeded_company, facility_coordinator_headers
    )

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"checkout_date": "2026-06-03"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    message = resp.json()["message"]
    assert "2026-06-01 to 2026-06-03" in message
    # Names the task type and the day it's scheduled for, not just "a conflict".
    assert _task_type_name(db, task_type) in message
    assert "2026-06-04" in message or "2026-06-05" in message

    # And nothing was written — the reservation keeps its original window.
    db.expire_all()
    assert reservation.checkout_date == date(2026, 6, 5)


def test_update_reservation_rejects_checkin_that_strands_a_task(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, _task_type, _detail = _reservation_with_schedule(
        client, db, seeded_company, facility_coordinator_headers
    )

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"checkin_date": "2026-06-03"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "2026-06-01" in resp.json()["message"]


def test_update_reservation_rejects_range_that_strands_a_child_task(
    client, db, seeded_company, facility_coordinator_headers
):
    """A child task has no time columns of its own — its date lives on its
    calendar event, so it has to be checked through that join rather than
    skipped once the FacilityTask scan comes back clean."""
    from .conftest import _make_task_type, _task_type_name
    from .test_schedule_details import _make_user

    # A `single` pattern so the only FacilityTask sits on 2026-06-01, safely
    # inside the narrowed window; the child task is the sole offender.
    reservation, _parent_type, detail = _reservation_with_schedule(
        client, db, seeded_company, facility_coordinator_headers, pattern="single"
    )
    child_type = _make_task_type(db, seeded_company)
    user = _make_user(client, db, seeded_company)

    child = client.post(
        f"/facility/schedule-details/{detail['id']}/child-tasks",
        json={
            "kind": "blood_collection",
            "task_type_id": str(child_type.id),
            "time_point_value": 72,
            "time_point_unit": "hours",
            "relative_to": "after_dose",
            "personnel_user_ids": [str(user.id)],
        },
        headers=facility_coordinator_headers,
    )
    assert child.status_code == 201, child.text

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"checkout_date": "2026-06-02"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422, resp.text
    message = resp.json()["message"]
    assert "child task" in message
    assert _task_type_name(db, child_type) in message


def test_update_reservation_allows_range_that_still_contains_the_work(
    client, db, seeded_company, facility_coordinator_headers
):
    reservation, _task_type, _detail = _reservation_with_schedule(
        client, db, seeded_company, facility_coordinator_headers
    )

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"checkout_date": "2026-06-09"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["checkout_date"] == "2026-06-09"


def test_update_reservation_unrelated_field_skips_the_range_check(
    client, db, seeded_company, facility_coordinator_headers
):
    """A PATCH that never touches the dates must not be rejected by (or even
    pay for) the stranded-work scan, even when work sits at the window's edge."""
    reservation, _task_type, _detail = _reservation_with_schedule(
        client, db, seeded_company, facility_coordinator_headers
    )

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"notes": "Coordinator handover note"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["notes"] == "Coordinator handover note"


def test_update_reservation_resending_identical_dates_is_not_rejected(
    client, db, seeded_company, facility_coordinator_headers
):
    """The form PATCHes every field, dates included — re-sending the same
    window is a no-op and must not trip the guard."""
    reservation, _task_type, _detail = _reservation_with_schedule(
        client, db, seeded_company, facility_coordinator_headers
    )

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"checkin_date": "2026-06-01", "checkout_date": "2026-06-05"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text


# ── Editing rooms while draft / tentative (QA) ──────────────────────────────


def _room_ids(body):
    return sorted(line["room_id"] for line in body["lines"])


def test_draft_reservation_rooms_can_be_added_and_removed(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    kept, dropped, added = (_make_room(db, seeded_company) for _ in range(3))
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2031, 3, 2),
        checkout_date=date(2031, 3, 4),
    )
    _make_reservation_line(db, seeded_company, reservation, kept)
    _make_reservation_line(db, seeded_company, reservation, dropped)

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"room_ids": [str(kept.id), str(added.id)]},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert _room_ids(resp.json()) == sorted([str(kept.id), str(added.id)])
    new_line = next(
        line for line in resp.json()["lines"] if line["room_id"] == str(added.id)
    )
    # A new room takes the header window.
    assert new_line["check_in"] == "2031-03-02"
    assert new_line["check_out"] == "2031-03-04"


def test_tentative_reservation_cannot_add_a_room_already_held(
    client, db, seeded_company, facility_coordinator_headers
):
    """Adding a room is fine while it has space; a room another booking has
    filled cannot take this one too."""
    partner = _make_partner(db, seeded_company)
    mine = _make_room(db, seeded_company)
    contested = _make_room(db, seeded_company, capacity=30)
    window = {"checkin_date": date(2031, 4, 6), "checkout_date": date(2031, 4, 9)}
    other = _make_reservation(db, seeded_company, partner, **window)
    _make_reservation_line(db, seeded_company, other, contested)
    assert (
        client.post(
            f"/facility/reservations/{other.id}/set-tentative",
            headers=facility_coordinator_headers,
        ).status_code
        == 200
    )
    reservation = _make_reservation(db, seeded_company, partner, **window)
    _make_reservation_line(db, seeded_company, reservation, mine)
    client.post(
        f"/facility/reservations/{reservation.id}/set-tentative",
        headers=facility_coordinator_headers,
    )

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"room_ids": [str(mine.id), str(contested.id)]},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert other.reservation_no in resp.text


def test_confirmed_reservation_rooms_are_locked(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room, other_room = _make_room(db, seeded_company), _make_room(db, seeded_company)
    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        checkin_date=date(2031, 5, 4),
        checkout_date=date(2031, 5, 6),
    )
    _make_reservation_line(db, seeded_company, reservation, room)
    assert (
        _confirm(client, facility_coordinator_headers, reservation.id).status_code
        == 200
    )

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"room_ids": [str(other_room.id)]},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text


def test_room_with_scheduled_tasks_cannot_be_removed(
    client, db, seeded_company, facility_coordinator_headers
):
    from .conftest import _make_task_type

    partner = _make_partner(db, seeded_company)
    room, other_room = _make_room(db, seeded_company), _make_room(db, seeded_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)
    task_type = _make_task_type(db, seeded_company)
    task = client.post(
        "/facility/tasks",
        json={
            "reservation_id": str(reservation.id),
            "task_type_id": str(task_type.id),
            "room_id": str(room.id),
            "scheduled_start": "2026-01-02T09:00:00Z",
            "scheduled_end": "2026-01-02T09:30:00Z",
        },
        headers=facility_coordinator_headers,
    )
    assert task.status_code == 201, task.text

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"room_ids": [str(other_room.id)]},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 409, resp.text
    assert "scheduled tasks" in resp.text


def test_rooms_from_another_company_are_rejected(
    client, db, seeded_company, fresh_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company)
    foreign = _make_room(db, fresh_company)
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    resp = client.patch(
        f"/facility/reservations/{reservation.id}",
        json={"room_ids": [str(foreign.id)]},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 404, resp.text


def test_list_reservations_searches_reservation_and_study_number(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company)
    target = _make_reservation(db, seeded_company, partner, study_number="QRK-7781")
    _make_reservation(db, seeded_company, partner, study_number="OTHER-1")

    resp = client.get(
        "/facility/reservations",
        params={"q": "qrk-77", "size": 100},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert [i["id"] for i in items] == [str(target.id)]
    assert items[0]["study_number"] == "QRK-7781"

    resp = client.get(
        "/facility/reservations",
        params={"q": target.reservation_no, "size": 100},
        headers=facility_coordinator_headers,
    )
    assert [i["id"] for i in resp.json()["items"]] == [str(target.id)]


def test_reservation_list_search_matches_sponsor_and_room(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company, name="Zephyr Pharma Searchable")
    room = _make_room(db, seeded_company, name="Kestrel Suite")
    found = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, found, room)
    other = _make_reservation(db, seeded_company, _make_partner(db, seeded_company))

    for q in ("zephyr pharma", "kestrel", found.reservation_no):
        resp = client.get(
            "/facility/reservations",
            params={"q": q, "size": 100},
            headers=facility_coordinator_headers,
        )
        assert resp.status_code == 200, resp.text
        ids = {r["id"] for r in resp.json()["items"]}
        assert str(found.id) in ids, q
        assert str(other.id) not in ids, q
