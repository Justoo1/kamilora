"""SOAP notes (sign / amend / immutability, weight write-through) and
treatment plans (colony-record mirror, dose generation, the MAR, sweeps)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from .conftest import BASE, SIGNATURE_PIN, headers_for, new_case


@pytest.fixture
def open_case(client, tech, vet, colony, care_types):
    case = new_case(
        client,
        tech,
        [colony["animals"][0].id, colony["animals"][1].id],
        care_types["checkup"],
    )
    taken = client.post(f"{BASE}/cases/{case['id']}/take", headers=headers_for(vet))
    assert taken.status_code == 200, taken.text
    return taken.json()


# ── SOAP notes ───────────────────────────────────────────────────────────


def test_signed_note_writes_weight_to_colony_record(client, db, vet, open_case, colony):
    from api.v1.test_management.models import Weight

    animal = colony["animals"][0]
    response = client.post(
        f"{BASE}/cases/{open_case['id']}/notes",
        headers=headers_for(vet),
        json={
            "test_system_id": str(animal.id),
            "subjective": "Quiet, eating less.",
            "assessment": "Mild dehydration",
            "temperature_c": "38.9",
            "weight_grams": "9850",
            "bcs_score": "3.5",
            "sign": True,
            "pin": SIGNATURE_PIN,
        },
    )
    assert response.status_code == 201, response.text
    note = response.json()
    assert note["signed_by"]["id"] == str(vet.id)
    assert note["weight_recorded"] is True

    weights = db.query(Weight).filter(Weight.test_system_id == animal.id).all()
    assert any(float(w.grams) == 9850 and float(w.bcs_score) == 3.5 for w in weights)


@pytest.fixture
def weighed_case(client, db, tech, vet, care_types, vet_company):
    """A case on two animals of their own species: one weighed at 350 g, one
    never weighed — so other tests' weights can't move the species range."""
    from api.v1.hr.models import Species
    from api.v1.test_management.models import TestSystem, Weight, WeightUnit

    species = Species(company_id=vet_company.id, name=f"Rat {uuid.uuid4().hex[:4]}")
    db.add(species)
    db.flush()
    weighed, unweighed = (
        TestSystem(
            company_id=vet_company.id,
            name=f"R{n}-{uuid.uuid4().hex[:4]}",
            species_id=species.id,
            is_active=True,
        )
        for n in range(2)
    )
    db.add_all([weighed, unweighed])
    db.flush()
    db.add(
        Weight(
            company_id=vet_company.id,
            test_system_id=weighed.id,
            grams=350,
            unit_entered=WeightUnit.grams,
            weighed_on=date.today() - timedelta(days=2),
        )
    )
    db.commit()
    case = new_case(client, tech, [weighed.id, unweighed.id], care_types["checkup"])
    taken = client.post(f"{BASE}/cases/{case['id']}/take", headers=headers_for(vet))
    assert taken.status_code == 200, taken.text
    return {"case": taken.json(), "weighed": weighed, "unweighed": unweighed}


def _note(client, vet, case_id, animal, grams, **extra):
    return client.post(
        f"{BASE}/cases/{case_id}/notes",
        headers=headers_for(vet),
        json={"test_system_id": str(animal.id), "weight_grams": grams, **extra},
    )


def test_implausible_note_weight_needs_confirmation(client, vet, weighed_case):
    """QA: 9 999 999 g on a 350 g rat was saved and shown as 10000.00 kg."""
    case_id = weighed_case["case"]["id"]
    animal = weighed_case["weighed"]

    refused = _note(client, vet, case_id, animal, "9999999")
    assert refused.status_code == 422, refused.text
    body = refused.json()
    assert body["code"] == "weight_needs_confirmation"
    assert "350 g" in body["details"]["fields"]["weight_grams"]

    # Checked before the PIN: a wrong PIN isn't what the person is told about.
    signing = _note(client, vet, case_id, animal, "9999999", sign=True, pin="000000")
    assert signing.json()["code"] == "weight_needs_confirmation"

    assert _note(client, vet, case_id, animal, "380").status_code == 201
    confirmed = _note(client, vet, case_id, animal, "9999999", confirm_weight=True)
    assert confirmed.status_code == 201, confirmed.text


def test_first_weight_is_compared_with_the_species(client, vet, weighed_case):
    case_id = weighed_case["case"]["id"]
    animal = weighed_case["unweighed"]
    refused = _note(client, vet, case_id, animal, "9999999")
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "weight_needs_confirmation"
    assert _note(client, vet, case_id, animal, "410").status_code == 201


def test_draft_weight_rechecked_only_when_it_changes(client, vet, weighed_case):
    case_id = weighed_case["case"]["id"]
    animal = weighed_case["weighed"]
    draft = _note(client, vet, case_id, animal, "9999999", confirm_weight=True).json()

    # Editing the text keeps the confirmed weight without asking again.
    kept = client.patch(
        f"{BASE}/notes/{draft['id']}",
        headers=headers_for(vet),
        json={
            "test_system_id": str(animal.id),
            "weight_grams": "9999999",
            "plan": "Recheck",
        },
    )
    assert kept.status_code == 200, kept.text

    changed = client.patch(
        f"{BASE}/notes/{draft['id']}",
        headers=headers_for(vet),
        json={"weight_grams": "35"},
    )
    assert changed.status_code == 422, changed.text
    assert changed.json()["code"] == "weight_needs_confirmation"


def test_signed_note_is_immutable_and_amendable(client, vet, open_case, colony):
    created = client.post(
        f"{BASE}/cases/{open_case['id']}/notes",
        headers=headers_for(vet),
        json={
            "test_system_id": str(colony["animals"][1].id),
            "objective": "HR 120",
            "sign": True,
            "pin": SIGNATURE_PIN,
        },
    ).json()

    edit = client.patch(
        f"{BASE}/notes/{created['id']}",
        headers=headers_for(vet),
        json={"objective": "HR 90"},
    )
    assert edit.status_code == 409
    assert (
        client.delete(
            f"{BASE}/notes/{created['id']}", headers=headers_for(vet)
        ).status_code
        == 409
    )

    amended = client.post(
        f"{BASE}/notes/{created['id']}/amend",
        headers=headers_for(vet),
        json={"objective": "HR 90 (re-counted)", "sign": True, "pin": SIGNATURE_PIN},
    )
    assert amended.status_code == 201
    assert amended.json()["amends_id"] == created["id"]
    assert amended.json()["test_system_id"] == str(colony["animals"][1].id)

    listed = client.get(
        f"{BASE}/cases/{open_case['id']}/notes", headers=headers_for(vet)
    ).json()
    original = next(n for n in listed if n["id"] == created["id"])
    assert original["amended_by_ids"] == [amended.json()["id"]]


def test_draft_note_edit_and_sign(client, vet, open_case, colony):
    draft = client.post(
        f"{BASE}/cases/{open_case['id']}/notes",
        headers=headers_for(vet),
        json={
            "test_system_id": str(colony["animals"][0].id),
            "plan": "Recheck tomorrow",
        },
    ).json()
    assert draft["signed_at"] is None
    assert (
        client.patch(
            f"{BASE}/notes/{draft['id']}",
            headers=headers_for(vet),
            json={"plan": "Recheck in 12 h"},
        ).status_code
        == 200
    )
    sign_url = f"{BASE}/notes/{draft['id']}/sign"
    wrong = client.post(sign_url, headers=headers_for(vet), json={"pin": "0000"})
    assert wrong.status_code == 401
    # A refused PIN leaves the note a draft — signing it now still works
    # (an already-signed note would 409).
    signed = client.post(
        sign_url, headers=headers_for(vet), json={"pin": SIGNATURE_PIN}
    )
    assert signed.status_code == 200
    assert signed.json()["plan"] == "Recheck in 12 h"


def test_signing_on_save_needs_the_signature_pin(client, vet, open_case, colony):
    url = f"{BASE}/cases/{open_case['id']}/notes"
    body = {
        "test_system_id": str(colony["animals"][0].id),
        "plan": "Recheck",
        "sign": True,
    }
    no_pin = client.post(url, headers=headers_for(vet), json=body)
    assert no_pin.status_code == 422, no_pin.text
    wrong = client.post(url, headers=headers_for(vet), json={**body, "pin": "0000"})
    assert wrong.status_code == 401, wrong.text
    notes = client.get(url, headers=headers_for(vet)).json()
    assert all(n["plan"] != "Recheck" for n in notes)  # nothing was saved


def test_users_cannot_write_clinical_notes(client, tech, open_case):
    response = client.post(
        f"{BASE}/cases/{open_case['id']}/notes",
        headers=headers_for(tech),
        json={"subjective": "x"},
    )
    assert response.status_code == 403


def test_empty_note_rejected(client, vet, open_case, colony):
    response = client.post(
        f"{BASE}/cases/{open_case['id']}/notes",
        headers=headers_for(vet),
        json={"test_system_id": str(colony["animals"][0].id)},
    )
    assert response.status_code == 422


def test_note_animal_must_be_on_case(client, vet, open_case, colony):
    response = client.post(
        f"{BASE}/cases/{open_case['id']}/notes",
        headers=headers_for(vet),
        json={"test_system_id": str(colony["animals"][2].id), "subjective": "x"},
    )
    assert response.status_code == 422


# ── Treatments ───────────────────────────────────────────────────────────


def _plan(client, user, case_id, animal_id, **extra):
    payload = {
        "test_system_id": str(animal_id),
        "drug_name": "Meloxicam",
        "dose": "0.1",
        "dose_unit": "mg/kg",
        "route": "po",
        "frequency": "once",
        "start_date": (date.today() + timedelta(days=1)).isoformat(),
        **extra,
    }
    return client.post(
        f"{BASE}/cases/{case_id}/plans", headers=headers_for(user), json=payload
    )


def test_plan_mirrors_into_colony_treatments_and_generates_doses(
    client, db, vet, open_case, colony
):
    from api.v1.test_management.models import VeterinaryTreatment

    animal = colony["animals"][0]
    response = _plan(client, vet, open_case["id"], animal.id)
    assert response.status_code == 201, response.text
    plan = response.json()
    assert plan["doses_total"] == 1
    assert plan["dose_times"] == ["08:00"]

    mirrored = (
        db.query(VeterinaryTreatment)
        .filter(VeterinaryTreatment.test_system_id == animal.id)
        .all()
    )
    assert any(
        "Meloxicam" in (t.prescribed or "") and open_case["number"] in (t.comment or "")
        for t in mirrored
    )


def test_bid_generates_two_a_day(client, vet, open_case, colony):
    plan = _plan(
        client,
        vet,
        open_case["id"],
        colony["animals"][1].id,
        drug_name="Enrofloxacin",
        frequency="bid",
        end_date=(date.today() + timedelta(days=1)).isoformat(),
    ).json()
    doses = client.get(
        f"{BASE}/plans/{plan['id']}/doses", headers=headers_for(vet)
    ).json()
    assert len(doses) == 2
    assert plan["end_date"] == (date.today() + timedelta(days=1)).isoformat()


def test_wrong_number_of_times_rejected(client, vet, open_case, colony):
    response = _plan(
        client,
        vet,
        open_case["id"],
        colony["animals"][0].id,
        frequency="tid",
        dose_times=["08:00", "20:00"],
    )
    assert response.status_code == 422


def test_plan_animal_must_be_on_case(client, vet, open_case, colony):
    assert (
        _plan(client, vet, open_case["id"], colony["animals"][2].id).status_code == 422
    )


def test_users_record_doses_but_cannot_prescribe(client, tech, vet, open_case, colony):
    assert (
        _plan(client, tech, open_case["id"], colony["animals"][0].id).status_code == 403
    )

    plan = _plan(client, vet, open_case["id"], colony["animals"][0].id).json()
    dose = client.get(
        f"{BASE}/plans/{plan['id']}/doses", headers=headers_for(vet)
    ).json()[0]

    no_reason = client.post(
        f"{BASE}/doses/{dose['id']}/record",
        headers=headers_for(tech),
        json={"status": "refused"},
    )
    assert no_reason.status_code == 422

    given = client.post(
        f"{BASE}/doses/{dose['id']}/record",
        headers=headers_for(tech),
        json={"status": "given"},
    )
    assert given.status_code == 200
    body = given.json()
    assert body["status"] == "given"
    assert body["given_by"]["id"] == str(tech.id)
    assert float(body["actual_dose"]) == 0.1  # prefilled from the plan

    again = client.post(
        f"{BASE}/doses/{dose['id']}/record",
        headers=headers_for(vet),
        json={"status": "given"},
    )
    assert again.status_code == 409


def test_prn_dose_recorded_when_given(client, tech, vet, open_case, colony):
    plan = _plan(
        client, vet, open_case["id"], colony["animals"][0].id, frequency="prn"
    ).json()
    assert plan["doses_total"] == 0
    response = client.post(
        f"{BASE}/plans/{plan['id']}/prn",
        headers=headers_for(tech),
        json={"note": "Scratching"},
    )
    assert response.status_code == 201
    assert response.json()["status"] == "given"


def test_discontinue_drops_future_doses(client, vet, open_case, colony):
    plan = _plan(
        client,
        vet,
        open_case["id"],
        colony["animals"][1].id,
        frequency="sid",
        end_date=(date.today() + timedelta(days=5)).isoformat(),
    ).json()
    assert plan["doses_total"] >= 1
    stopped = client.post(
        f"{BASE}/plans/{plan['id']}/discontinue",
        headers=headers_for(vet),
        json={"reason": "Adverse reaction"},
    )
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "discontinued"
    assert stopped.json()["doses_total"] == 0


def test_missed_dose_sweep(db, client, vet, open_case, colony, vet_company):
    from api.v1.veterinary.models import DoseStatus, VetTreatmentDose
    from api.v1.veterinary.services.treatments import missed_dose_sweep

    plan = _plan(client, vet, open_case["id"], colony["animals"][0].id).json()
    late = VetTreatmentDose(
        company_id=vet_company.id,
        plan_id=uuid.UUID(plan["id"]),
        test_system_id=colony["animals"][0].id,
        due_at=datetime.now(UTC) - timedelta(hours=3),
        status=DoseStatus.due,
    )
    db.add(late)
    db.commit()

    assert missed_dose_sweep(db, company_id=vet_company.id) >= 1
    db.refresh(late)
    assert late.status == DoseStatus.missed
    assert missed_dose_sweep(db, company_id=vet_company.id) == 0


def test_board_lists_the_days_doses(client, tech, vet, open_case, colony):
    plan = _plan(client, vet, open_case["id"], colony["animals"][0].id).json()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    board = client.get(
        f"{BASE}/doses/board?day={tomorrow}", headers=headers_for(tech)
    ).json()
    row = next(d for d in board if d["plan_id"] == plan["id"])
    assert row["drug_name"] == "Meloxicam"
    assert row["animal"]["id"] == str(colony["animals"][0].id)
    assert row["room"]["id"] == str(colony["room"].id)
    assert row["case_number"] == open_case["number"]


# ── Closing a case stops its treatments ──────────────────────────────────


def _complete(client, vet, case_id, **extra):
    return client.post(
        f"{BASE}/cases/{case_id}/transition",
        headers=headers_for(vet),
        json={
            "action": "complete",
            "outcome": "resolved",
            "completion_notes": "Done.",
            **extra,
        },
    )


def test_case_lists_active_treatments(client, vet, open_case, colony):
    _plan(client, vet, open_case["id"], colony["animals"][0].id, frequency="sid")
    body = client.get(
        f"{BASE}/cases/{open_case['id']}", headers=headers_for(vet)
    ).json()
    assert body["active_treatments"] == [f"Meloxicam — {colony['animals'][0].name}"]


def test_completing_stops_treatments_by_default(client, vet, open_case, colony):
    plan = _plan(
        client, vet, open_case["id"], colony["animals"][0].id, frequency="sid"
    ).json()
    assert _complete(client, vet, open_case["id"]).status_code == 200
    plans = client.get(
        f"{BASE}/cases/{open_case['id']}/plans", headers=headers_for(vet)
    ).json()
    stopped = next(p for p in plans if p["id"] == plan["id"])
    assert stopped["status"] == "discontinued"
    assert stopped["doses_total"] == 0  # the future slots went with it


def test_completing_can_keep_a_course_running(client, vet, open_case, colony):
    plan = _plan(
        client, vet, open_case["id"], colony["animals"][0].id, frequency="sid"
    ).json()
    assert (
        _complete(client, vet, open_case["id"], stop_treatments=False).status_code
        == 200
    )
    plans = client.get(
        f"{BASE}/cases/{open_case['id']}/plans", headers=headers_for(vet)
    ).json()
    assert next(p for p in plans if p["id"] == plan["id"])["status"] == "active"


def test_euthanized_always_stops_treatments(client, vet, open_case, colony):
    plan = _plan(
        client, vet, open_case["id"], colony["animals"][0].id, frequency="sid"
    ).json()
    done = _complete(
        client, vet, open_case["id"], outcome="euthanized", stop_treatments=False
    )
    assert done.status_code == 200
    plans = client.get(
        f"{BASE}/cases/{open_case['id']}/plans", headers=headers_for(vet)
    ).json()
    assert next(p for p in plans if p["id"] == plan["id"])["status"] == "discontinued"


def test_cancelling_stops_treatments(client, vet, open_case, colony):
    plan = _plan(
        client, vet, open_case["id"], colony["animals"][1].id, frequency="sid"
    ).json()
    cancel = client.post(
        f"{BASE}/cases/{open_case['id']}/transition",
        headers=headers_for(vet),
        json={"action": "cancel", "reason": "Animal moved to another facility"},
    )
    assert cancel.status_code == 200
    plans = client.get(
        f"{BASE}/cases/{open_case['id']}/plans", headers=headers_for(vet)
    ).json()
    assert next(p for p in plans if p["id"] == plan["id"])["status"] == "discontinued"
