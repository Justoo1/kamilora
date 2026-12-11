"""New Planning: planning starts from a Study Radar study; the reservation is
made from the study and its dates, rooms and numbers are set by the plan."""

import uuid
from datetime import date

import pytest

from ..conftest import _make_partner, _make_room
from .test_apply import _apply, _approved, _preview

pytestmark = pytest.mark.usefixtures("configured")


@pytest.fixture
def study(db, seeded_company):
    from api.v1.study_radar.models import Study
    from tests.helpers.users import create_verified_user

    director = create_verified_user(db, company_id=seeded_company.id)
    sponsor = _make_partner(db, seeded_company)
    s = Study(
        company_id=seeded_company.id,
        title="New Planning study",
        study_number=f"NP-{uuid.uuid4().hex[:6]}",
        sponsor_id=sponsor.id,
        study_director_id=director.id,
    )
    db.add(s)
    db.commit()
    return s


def _start(client, headers, study_id):
    return client.post(
        "/facility/planning/start", json={"study_id": str(study_id)}, headers=headers
    )


def test_starting_a_plan_makes_the_reservation_from_the_study(
    client, db, study, facility_coordinator_headers, facility_user_headers
):
    from api.v1.facility.models import FacilityReservation, StudyType

    resp = _start(client, facility_coordinator_headers, study.id)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["new"] and body["reservation_no"].startswith("R/")
    r = db.get(FacilityReservation, uuid.UUID(body["reservation_id"]))
    assert r.partner_id == study.sponsor_id and r.study_reference_id == study.id
    assert r.study_number == study.study_number and r.study_type == StudyType.in_life
    assert r.is_study_related and r.dates_from_plan and r.study_director
    assert not r.lines

    again = _start(client, facility_coordinator_headers, study.id).json()
    assert again["reservation_id"] == body["reservation_id"] and not again["new"], (
        "an unapplied plan is opened again, not made twice"
    )
    plan = client.get(
        f"/facility/reservations/{r.id}/plan", headers=facility_coordinator_headers
    ).json()
    assert plan["dates_from_plan"] is True

    assert _start(client, facility_user_headers, study.id).status_code == 403
    no_sponsor = _start(client, facility_coordinator_headers, uuid.uuid4())
    assert no_sponsor.status_code == 422


def test_applying_sets_the_reservation_from_the_plan(
    client,
    db,
    seeded_company,
    study,
    configured,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    from api.v1.facility.models import FacilityReservation

    rid = _start(client, facility_coordinator_headers, study.id).json()[
        "reservation_id"
    ]
    r = db.get(FacilityReservation, uuid.UUID(rid))
    r.species_id = configured["species"].id  # Study Radar's species, as HR names it
    db.commit()
    # A big room with no Room Rules: it may house the animals.
    _make_room(db, seeded_company, name=f"Big room {r.id.hex[:6]}", capacity=500)

    _approved(client, r, facility_coordinator_headers, approver_headers)
    p = _preview(client, r, facility_coordinator_headers, "2031-12-02")
    assert not [b for b in p["blockers"] if b["code"] == "outside_reservation"]
    assert any(
        w["key"] == "housing-book" and w["severity"] == "info"
        for w in p["staffing"]["warnings"]
    )
    first = p["necropsy"]["safe"]["dates"][0]
    resp = _apply(client, r, facility_coordinator_headers, first)
    assert resp.status_code == 200, resp.text

    db.expire_all()
    r = db.get(FacilityReservation, uuid.UUID(rid))
    span = _preview(client, r, facility_coordinator_headers, first)["span"]
    assert r.checkin_date == date.fromisoformat(span["arrive"])
    assert r.checkout_date == date.fromisoformat(span["last"])
    assert r.lines and all(
        (ln.check_in, ln.check_out) == (r.checkin_date, r.checkout_date)
        for ln in r.lines
    )
    assert r.no_of_test_systems > 1

    # A new plan for the same study now makes a new reservation.
    fresh = _start(client, facility_coordinator_headers, study.id).json()
    assert fresh["new"] and fresh["reservation_id"] != rid
