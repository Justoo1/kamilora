"""Facility summary endpoints for calendar popovers (ERP-511)."""

from contextlib import contextmanager

from .conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
    _make_training_skill,
)


@contextmanager
def _count_selects(db):
    """Collect the SELECTs issued inside the block — mirrors the pattern in
    tests/api/v1/inventory/test_physical_inventory.py."""
    from sqlalchemy import event

    statements: list[str] = []

    def _record(conn, cursor, statement, params, context, executemany):
        if statement.strip().upper().startswith("SELECT"):
            statements.append(statement)

    bind = db.get_bind()
    event.listen(bind, "before_cursor_execute", _record)
    try:
        yield statements
    finally:
        event.remove(bind, "before_cursor_execute", _record)


def test_reservation_summary_payload(
    client, db, seeded_company, facility_coordinator_headers
):
    partner = _make_partner(db, seeded_company, name="Acme Labs")
    room = _make_room(db, seeded_company, name="Vivarium 3")
    reservation = _make_reservation(db, seeded_company, partner, study_number="STU-99")
    _make_reservation_line(db, seeded_company, reservation, room)

    resp = client.get(
        f"/facility/reservations/{reservation.id}/summary",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["reservation_no"] == reservation.reservation_no
    assert body["partner_name"] == "Acme Labs"
    assert body["room_names"] == ["Vivarium 3"]
    assert body["study_number"] == "STU-99"
    assert body["state"] == "draft"


def test_reservation_summary_carries_species_and_study_reference(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.study_radar.models import Study

    from .conftest import _make_species

    partner = _make_partner(db, seeded_company, name="Acme Labs")
    room = _make_room(db, seeded_company)
    species = _make_species(db, seeded_company, name="Mouse")
    study = Study(company_id=seeded_company.id, title="Chronic Toxicity Study")
    db.add(study)
    db.commit()
    db.refresh(study)

    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        species_id=species.id,
        study_reference_id=study.id,
    )
    _make_reservation_line(db, seeded_company, reservation, room)

    resp = client.get(
        f"/facility/reservations/{reservation.id}/summary",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["species_name"] == "Mouse"
    assert body["study_reference_id"] == str(study.id)
    assert body["study_title"] == "Chronic Toxicity Study"
    assert body["checkin_date"] == str(reservation.checkin_date)
    assert body["checkout_date"] == str(reservation.checkout_date)
    # No date/room_id query params given — occupancy is meaningless without both.
    assert body["occupancy_count"] is None
    assert body["occupancy_capacity"] is None


def test_reservation_summary_occupancy_ratio_for_a_given_room_and_date(
    client, db, seeded_company, facility_coordinator_headers
):
    from api.v1.facility.services import _seed_line_occupancy

    from .conftest import _make_species

    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company, capacity=20)
    species = _make_species(db, seeded_company)
    from datetime import date

    reservation = _make_reservation(
        db,
        seeded_company,
        partner,
        species_id=species.id,
        checkin_date=date(2026, 6, 1),
        checkout_date=date(2026, 6, 5),
    )
    line = _make_reservation_line(db, seeded_company, reservation, room)
    _seed_line_occupancy(db, line, count=7)
    db.commit()

    resp = client.get(
        f"/facility/reservations/{reservation.id}/summary",
        params={"room_id": str(room.id), "date": "2026-06-02"},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["occupancy_date"] == "2026-06-02"
    assert body["occupancy_count"] == 7
    assert body["occupancy_capacity"] == 20
    # A draft holds no room space, so nothing is taken off what's left.
    assert body["occupancy_others"] == 0
    assert body["occupancy_remaining"] == 20
    assert body["occupancy_capacity_basis"] == "room default"


def test_reservation_summary_spells_out_shared_room_occupancy(
    client, db, seeded_company, facility_coordinator_headers
):
    """'3 / 200' was ambiguous; the summary now says how many are this
    booking's, how many other bookings hold, and how many places are left."""
    from datetime import date

    from api.v1.facility.models import ReservationState
    from api.v1.facility.services import _seed_line_occupancy

    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company, capacity=200)
    window = {"checkin_date": date(2026, 7, 1), "checkout_date": date(2026, 7, 5)}
    mine = _make_reservation(
        db, seeded_company, partner, state=ReservationState.confirm, **window
    )
    _seed_line_occupancy(
        db, _make_reservation_line(db, seeded_company, mine, room), count=3
    )
    other = _make_reservation(
        db, seeded_company, partner, state=ReservationState.confirm, **window
    )
    _seed_line_occupancy(
        db, _make_reservation_line(db, seeded_company, other, room), count=50
    )
    db.commit()

    body = client.get(
        f"/facility/reservations/{mine.id}/summary",
        params={"room_id": str(room.id), "date": "2026-07-02"},
        headers=facility_coordinator_headers,
    ).json()
    assert body["occupancy_count"] == 3
    assert body["occupancy_others"] == 50
    assert body["occupancy_capacity"] == 200
    assert body["occupancy_remaining"] == 147


def test_reservation_summary_query_count_does_not_scale_with_line_count(
    client, db, seeded_company
):
    from api.v1.facility.services import get_reservation_summary

    partner = _make_partner(db, seeded_company)

    reservation_one_line = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(
        db, seeded_company, reservation_one_line, _make_room(db, seeded_company)
    )

    reservation_many_lines = _make_reservation(db, seeded_company, partner)
    for _ in range(4):
        _make_reservation_line(
            db, seeded_company, reservation_many_lines, _make_room(db, seeded_company)
        )

    # Expire the identity map before each measurement so neither call benefits
    # from objects the other already cached in this shared session — otherwise
    # the two counts aren't a fair apples-to-apples comparison.
    db.expire_all()
    with _count_selects(db) as one:
        get_reservation_summary(
            db, reservation_one_line.id, company_id=seeded_company.id
        )
    db.expire_all()
    with _count_selects(db) as many:
        get_reservation_summary(
            db, reservation_many_lines.id, company_id=seeded_company.id
        )

    assert len(many) == len(one), (
        f"query count grew with line count ({len(one)} -> {len(many)}): "
        "room names are no longer batched"
    )


def test_task_summary_payload(
    client, db, seeded_company, facility_coordinator_headers, facility_manager_headers
):
    partner = _make_partner(db, seeded_company)
    room = _make_room(db, seeded_company, name="Vivarium 3")
    reservation = _make_reservation(db, seeded_company, partner)
    _make_reservation_line(db, seeded_company, reservation, room)

    skill = _make_training_skill(db, seeded_company, name="Summary Dosing")
    task_type_resp = client.post(
        "/facility/task-types",
        json={"skill_id": str(skill.id)},
        headers=facility_manager_headers,
    )
    task_resp = client.post(
        "/facility/tasks",
        json={
            "reservation_id": str(reservation.id),
            "task_type_id": task_type_resp.json()["id"],
            "room_id": str(room.id),
            "scheduled_start": "2026-06-01T09:00:00Z",
            "scheduled_end": "2026-06-01T09:30:00Z",
        },
        headers=facility_coordinator_headers,
    )
    task_id = task_resp.json()["id"]

    resp = client.get(
        f"/facility/tasks/{task_id}/summary", headers=facility_coordinator_headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["task_type_name"] == "Summary Dosing"
    assert body["room_name"] == "Vivarium 3"
    assert body["reservation_no"] == reservation.reservation_no
