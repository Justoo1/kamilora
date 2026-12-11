"""Cage-side observations, humane-endpoint scoring and daily health rounds."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from .conftest import BASE, headers_for, new_case


@pytest.fixture(scope="module")
def signs(db, vet_company):
    from api.v1.veterinary.models import VetClinicalSign

    rows = (
        db.query(VetClinicalSign)
        .filter(VetClinicalSign.company_id == vet_company.id)
        .all()
    )
    return {r.name: r for r in rows}


def _observe(client, user, **payload):
    return client.post(f"{BASE}/observations", headers=headers_for(user), json=payload)


# ── Observations ─────────────────────────────────────────────────────────


def test_observation_severity_follows_signs(client, tech, colony, signs):
    response = _observe(
        client,
        tech,
        animal_ids=[str(colony["animals"][0].id)],
        sign_ids=[str(signs["Hunched posture"].id), str(signs["Diarrhoea"].id)],
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["severity"] == "moderate"  # the worse of the two defaults
    assert body["status"] == "open"
    assert body["location"]["id"] == str(colony["cages"][0].id)  # from the animal
    assert body["room"]["id"] == str(colony["room"].id)


def test_observation_needs_a_subject_and_a_finding(client, tech, colony, signs):
    assert (
        _observe(client, tech, sign_ids=[str(signs["Alopecia"].id)]).status_code == 422
    )
    assert (
        _observe(client, tech, animal_ids=[str(colony["animals"][0].id)]).status_code
        == 422
    )


def test_escalate_creates_case_once(client, tech, vet, colony, signs):
    obs = _observe(
        client,
        tech,
        animal_ids=[str(colony["animals"][1].id)],
        sign_ids=[str(signs["Laboured breathing"].id)],
        notes="Open-mouth breathing.",
    ).json()
    assert obs["severity"] == "severe"

    assert (
        client.post(
            f"{BASE}/observations/{obs['id']}/escalate",
            headers=headers_for(tech),
            json={},
        ).status_code
        == 403
    )
    escalated = client.post(
        f"{BASE}/observations/{obs['id']}/escalate", headers=headers_for(vet), json={}
    )
    assert escalated.status_code == 200, escalated.text
    case = escalated.json()
    assert case["source"] == "observation"
    assert case["care_type"]["code"] == "emergency"
    assert case["priority"] == "high"
    assert "Laboured breathing" in case["description"]

    after = client.get(
        f"{BASE}/observations/{obs['id']}", headers=headers_for(vet)
    ).json()
    assert after["status"] == "escalated"
    assert after["case"]["id"] == case["id"]
    again = client.post(
        f"{BASE}/observations/{obs['id']}/escalate", headers=headers_for(vet), json={}
    )
    assert again.status_code == 409


def test_critical_sign_escalates_automatically(client, tech, colony, signs):
    obs = _observe(
        client,
        tech,
        animal_ids=[str(colony["animals"][2].id)],
        sign_ids=[str(signs["Moribund / unresponsive"].id)],
    ).json()
    assert obs["status"] == "escalated"
    assert obs["has_critical_sign"] is True
    case = client.get(
        f"{BASE}/cases/{obs['case']['id']}", headers=headers_for(tech)
    ).json()
    assert case["priority"] == "urgent"
    # The reporter is the requester, so they can see what became of it.
    assert case["requested_by"]["id"] == str(tech.id)


def test_dismiss(client, tech, vet, colony, signs):
    obs = _observe(
        client,
        tech,
        animal_ids=[str(colony["animals"][0].id)],
        sign_ids=[str(signs["Alopecia"].id)],
    ).json()
    assert (
        client.post(
            f"{BASE}/observations/{obs['id']}/dismiss",
            headers=headers_for(tech),
            json={},
        ).status_code
        == 403
    )
    dismissed = client.post(
        f"{BASE}/observations/{obs['id']}/dismiss",
        headers=headers_for(vet),
        json={"note": "Normal barbering."},
    )
    assert dismissed.status_code == 200
    assert dismissed.json()["status"] == "no_action"


def test_observation_list_filters(client, vet):
    rows = client.get(
        f"{BASE}/observations?status=open", headers=headers_for(vet)
    ).json()["items"]
    assert all(r["status"] == "open" for r in rows)


# ── Humane endpoints ─────────────────────────────────────────────────────


def _score(client, user, animal_id, **extra):
    payload = {
        "test_system_id": str(animal_id),
        "appearance": 0,
        "behaviour": 0,
        "hydration": 0,
        "respiration": 0,
        "body_condition": 0,
        **extra,
    }
    return client.post(
        f"{BASE}/endpoint-scores", headers=headers_for(user), json=payload
    )


def _fresh_animal(db, colony, vet_company):
    from api.v1.test_management.models import TestSystem

    animal = TestSystem(
        company_id=vet_company.id,
        name=f"E-{uuid.uuid4().hex[:6]}",
        species_id=colony["species"].id,
        location_id=colony["cages"][1].id,
        is_active=True,
    )
    db.add(animal)
    db.commit()
    return animal


def test_normal_and_warn_levels(client, db, tech, colony, vet_company):
    animal = _fresh_animal(db, colony, vet_company)
    normal = _score(client, tech, animal.id, appearance=1)
    assert normal.status_code == 201, normal.text
    assert normal.json()["level"] == "normal"
    warn = _score(client, tech, animal.id, appearance=2, behaviour=2, hydration=2)
    assert warn.json()["level"] == "warn"
    assert warn.json()["total"] == 6
    assert warn.json()["escalated_case"] is None


def test_moribund_is_critical_and_raises_urgent_case(
    client, db, tech, colony, vet_company
):
    animal = _fresh_animal(db, colony, vet_company)
    response = _score(client, tech, animal.id, moribund=True, notes="Unresponsive")
    body = response.json()
    assert body["level"] == "critical"
    assert body["escalated_case"] is not None
    case = client.get(
        f"{BASE}/cases/{body['escalated_case']['id']}", headers=headers_for(tech)
    ).json()
    assert case["priority"] == "urgent"
    assert case["source"] == "endpoint_alert"

    # A second critical score re-uses the open case rather than raising another.
    again = _score(client, tech, animal.id, moribund=True).json()
    assert again["escalated_case"]["id"] == body["escalated_case"]["id"]


def test_weight_loss_scored_from_colony_weights(client, db, tech, colony, vet_company):
    from api.v1.test_management.models import Weight, WeightUnit

    animal = _fresh_animal(db, colony, vet_company)
    db.add(
        Weight(
            company_id=vet_company.id,
            test_system_id=animal.id,
            grams=1000,
            unit_entered=WeightUnit.grams,
            weighed_on=date.today() - timedelta(days=10),
        )
    )
    db.commit()
    # 780 g against a 1000 g peak is a 22% loss — past the 20% hard stop.
    body = _score(client, tech, animal.id, current_weight_grams="780").json()
    assert float(body["weight_loss_pct"]) == pytest.approx(22.0)
    assert body["weight_loss"] == 3
    assert body["level"] == "critical"
    # The weighing went into the colony record.
    assert db.query(Weight).filter(Weight.test_system_id == animal.id).count() == 2


def test_critical_score_names_only_the_study_director_actually_alerted(
    client, db, tech, vet, colony, vet_company
):
    """QA: the dialog said the Study Director was alerted for an animal not on
    a study. The response now names the director who was told, or nobody."""
    from api.v1.study_radar.models import Study
    from api.v1.test_management.models import StudyAssignment

    alone = _fresh_animal(db, colony, vet_company)
    body = _score(client, tech, alone.id, moribund=True).json()
    assert body["level"] == "critical"
    assert body["study_director_alerted"] is None

    on_study = _fresh_animal(db, colony, vet_company)
    study = Study(
        company_id=vet_company.id,
        title=f"Tox {uuid.uuid4().hex[:6]}",
        study_director_id=vet.id,
    )
    db.add(study)
    db.flush()
    db.add(
        StudyAssignment(
            company_id=vet_company.id,
            test_system_id=on_study.id,
            study_number=f"S{uuid.uuid4().hex[:5]}",
            study_reference_id=study.id,
        )
    )
    db.commit()
    body = _score(client, tech, on_study.id, moribund=True).json()
    assert body["study_director_alerted"]["id"] == str(vet.id)


def test_implausible_score_weight_needs_confirmation(
    client, db, tech, colony, vet_company
):
    from api.v1.test_management.models import Weight, WeightUnit

    animal = _fresh_animal(db, colony, vet_company)
    db.add(
        Weight(
            company_id=vet_company.id,
            test_system_id=animal.id,
            grams=350,
            unit_entered=WeightUnit.grams,
            weighed_on=date.today() - timedelta(days=3),
        )
    )
    db.commit()
    refused = _score(client, tech, animal.id, current_weight_grams="9999999")
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "weight_needs_confirmation"
    assert "current_weight_grams" in refused.json()["details"]["fields"]
    # Nothing was written to the colony record.
    assert db.query(Weight).filter(Weight.test_system_id == animal.id).count() == 1

    confirmed = _score(
        client, tech, animal.id, current_weight_grams="9999999", confirm_weight=True
    )
    assert confirmed.status_code == 201, confirmed.text


def test_endpoint_watch_lists_flagged_animals(
    client, db, tech, vet, colony, vet_company
):
    animal = _fresh_animal(db, colony, vet_company)
    _score(client, tech, animal.id, appearance=3, behaviour=3)
    watch = client.get(f"{BASE}/endpoint-watch", headers=headers_for(vet)).json()
    assert str(animal.id) in {w["animal"]["id"] for w in watch}


# ── Rounds ───────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def round_room(client, manager, colony):
    response = client.post(
        f"{BASE}/round-rooms",
        headers=headers_for(manager),
        json={"room_id": str(colony["room"].id), "due_time": "10:00"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_configuring_rounds_is_manager_only(client, tech, vet, colony):
    body = {"room_id": str(colony["room"].id)}
    assert (
        client.post(
            f"{BASE}/round-rooms", headers=headers_for(tech), json=body
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{BASE}/round-rooms", headers=headers_for(vet), json=body
        ).status_code
        == 403
    )


def test_round_generated_with_a_check_per_housed_animal(
    client, tech, round_room, colony
):
    rounds = client.get(f"{BASE}/rounds", headers=headers_for(tech)).json()
    mine = next(r for r in rounds if r["room"]["id"] == str(colony["room"].id))
    detail = client.get(f"{BASE}/rounds/{mine['id']}", headers=headers_for(tech)).json()
    housed = {c["animal"]["id"] for c in detail["checks"]}
    assert {str(a.id) for a in colony["animals"]} <= housed
    assert detail["status"] == "open"
    # Idempotent: listing again does not create a second round.
    again = client.get(f"{BASE}/rounds", headers=headers_for(tech)).json()
    assert sum(1 for r in again if r["room"]["id"] == str(colony["room"].id)) == 1


def test_abnormal_check_opens_an_observation_then_all_normal_closes(
    client, tech, round_room, colony, signs
):
    rounds = client.get(f"{BASE}/rounds", headers=headers_for(tech)).json()
    rnd = next(r for r in rounds if r["room"]["id"] == str(colony["room"].id))
    detail = client.get(f"{BASE}/rounds/{rnd['id']}", headers=headers_for(tech)).json()
    first = detail["checks"][0]

    recorded = client.post(
        f"{BASE}/round-checks/{first['id']}",
        headers=headers_for(tech),
        json={
            "status": "abnormal",
            "sign_ids": [str(signs["Rough / unkempt coat"].id)],
            "note": "Poor grooming",
        },
    )
    assert recorded.status_code == 200, recorded.text
    check = next(c for c in recorded.json()["checks"] if c["id"] == first["id"])
    assert check["status"] == "abnormal"
    assert check["observation_id"] is not None

    closed = client.post(
        f"{BASE}/rounds/{rnd['id']}/all-normal", headers=headers_for(tech), json={}
    )
    assert closed.status_code == 200
    body = closed.json()
    assert body["status"] == "completed"
    assert body["checked"] == body["total"]
    assert body["abnormal"] == 1


def test_missed_round_sweep(db, vet_company, colony):
    from api.v1.facility.models import Room, RoomStatus
    from api.v1.veterinary.models import RoundStatus, VetHealthRound
    from api.v1.veterinary.services.rounds import missed_round_sweep

    room = Room(
        company_id=vet_company.id,
        name=f"Room M {uuid.uuid4().hex[:4]}",
        floor_id=colony["room"].floor_id,
        capacity=5,
        status=RoomStatus.available,
    )
    db.add(room)
    db.flush()
    rnd = VetHealthRound(
        company_id=vet_company.id,
        room_id=room.id,
        round_date=date.today() - timedelta(days=1),
        due_at=datetime.now(UTC) - timedelta(hours=5),
        status=RoundStatus.open,
    )
    db.add(rnd)
    db.commit()

    assert missed_round_sweep(db, company_id=vet_company.id) >= 1
    db.refresh(rnd)
    assert rnd.status == RoundStatus.missed
    assert missed_round_sweep(db, company_id=vet_company.id) == 0


# ── Settings / reports / history ─────────────────────────────────────────


def test_settings_validation(client, manager, vet):
    assert (
        client.patch(
            f"{BASE}/settings",
            headers=headers_for(vet),
            json={"endpoint_warn_score": 5},
        ).status_code
        == 403
    )
    bad = client.patch(
        f"{BASE}/settings",
        headers=headers_for(manager),
        json={"endpoint_warn_score": 12, "endpoint_critical_score": 10},
    )
    assert bad.status_code == 422
    ok = client.patch(
        f"{BASE}/settings",
        headers=headers_for(manager),
        json={"weight_loss_warn_pct": "12"},
    )
    assert ok.status_code == 200
    assert float(ok.json()["weight_loss_warn_pct"]) == 12
    client.patch(
        f"{BASE}/settings",
        headers=headers_for(manager),
        json={"weight_loss_warn_pct": "15"},
    )


def test_report_summary_and_csv(client, manager, tech, colony, care_types):
    # Self-sufficient: under xdist this test may run on a worker where no
    # other test in this file has created a case in our tenant.
    new_case(client, tech, [colony["animals"][0].id], care_types["checkup"])
    assert (
        client.get(f"{BASE}/reports/summary", headers=headers_for(tech)).status_code
        == 403
    )
    summary = client.get(f"{BASE}/reports/summary", headers=headers_for(manager))
    assert summary.status_code == 200
    assert summary.json()["total_cases"] >= 1
    csv = client.get(f"{BASE}/reports/cases-csv", headers=headers_for(manager))
    assert csv.status_code == 200
    assert csv.text.startswith("Number,Title,Animals")


def test_animal_history_timeline(client, tech, vet, colony, signs):
    # Self-sufficient under xdist: report a critical sign here, which files an
    # observation and raises a case, rather than relying on an earlier test.
    animal = colony["animals"][2]
    reported = _observe(
        client,
        tech,
        animal_ids=[str(animal.id)],
        sign_ids=[str(signs["Moribund / unresponsive"].id)],
    )
    assert reported.status_code == 201, reported.text
    history = client.get(
        f"{BASE}/animals/{animal.id}/history", headers=headers_for(vet)
    )
    assert history.status_code == 200
    body = history.json()
    assert body["animal"]["id"] == str(animal.id)
    kinds = {e["kind"] for e in body["timeline"]}
    assert "case_opened" in kinds
    assert "observation" in kinds


def test_animal_options_gated_on_vet_read(client, tech, outsider, colony):
    rows = client.get(
        f"{BASE}/animals/options?q={colony['animals'][0].name}",
        headers=headers_for(tech),
    ).json()
    assert rows[0]["room"] == colony["room"].name
    assert (
        client.get(f"{BASE}/animals/options", headers=headers_for(outsider)).status_code
        == 403
    )


def test_clinical_history_pdf_renders(client, vet, colony):
    response = client.get(
        f"{BASE}/animals/{colony['animals'][2].id}/history/pdf",
        headers=headers_for(vet),
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
