"""An animal's colony records, entered from Veterinary Care.

User feedback, 2026-11-18: a care request was filed here and its outcome then
retyped under a tab of the test system. The fourteen record kinds are now
entered here, through Test Management's own services, under the veterinary
verbs; a record entered from a case is linked to it.
"""

from __future__ import annotations

import uuid

import pytest

from .conftest import BASE, headers_for, new_case

TMS = "/test_management"

#: Every kind, with the smallest body Test Management accepts for it.
BODIES = {
    "temperatures": {"taken_on": "2026-09-01", "degrees_c": "38.6"},
    "blood-work": {"drawn_on": "2026-09-01"},
    "wormings": {"wormed_on": "2026-09-01"},
    "tb-tests": {"tested_on": "2026-09-01"},
    "fecal-tests": {"tested_on": "2026-09-01"},
    "procedures": {"performed_on": "2026-09-01"},
    "supplementations": {"given_on": "2026-09-01"},
    "veterinary-treatments": {"treated_on": "2026-09-01"},
    "notable-events": {"occurred_on": "2026-09-01", "notable_event": "Escaped"},
    "birth-records": {"born_on": "2026-09-01"},
    "physical-exams": {"examined_on": "2026-09-01"},
    "dental-records": {"recorded_on": "2026-09-01"},
    "vaccinations": {"given_on": "2026-09-01", "vaccine_type": "rabies"},
}


def _url(animal, kind, record_id=None):
    base = f"{BASE}/animals/{animal.id}/records/{kind}"
    return f"{base}/{record_id}" if record_id else base


def _add(client, user, animal, kind, body, expect=201, **params):
    response = client.post(
        _url(animal, kind), headers=headers_for(user), json=body, params=params
    )
    assert response.status_code == expect, response.text
    return response.json()


def _listed(client, user, animal, kind):
    response = client.get(_url(animal, kind), headers=headers_for(user))
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def open_case(client, tech, vet, colony, care_types):
    case = new_case(
        client,
        tech,
        [colony["animals"][0].id, colony["animals"][1].id],
        care_types["vaccination"],
    )
    taken = client.post(f"{BASE}/cases/{case['id']}/take", headers=headers_for(vet))
    assert taken.status_code == 200, taken.text
    return taken.json()


# ── Every kind goes through ──────────────────────────────────────────────


@pytest.mark.parametrize("kind", sorted(BODIES))
def test_a_technician_records_each_kind_and_reads_it_back(client, tech, colony, kind):
    """Under the veterinary `record` verb: the technician holds no Test
    Management group that could write."""
    animal = colony["animals"][0]
    created = _add(client, tech, animal, kind, BODIES[kind])
    assert created["id"]
    assert created["case"] is None
    assert created["id"] in [r["id"] for r in _listed(client, tech, animal, kind)]


def test_a_cage_movement_moves_the_animal(client, db, tech, colony):
    animal = colony["animals"][2]
    cage1, _cage2 = colony["cages"]
    assert animal.location_id != cage1.id
    _add(
        client,
        tech,
        animal,
        "cage-movements",
        {"moved_on": "2026-09-01", "move_to_id": str(cage1.id)},
    )
    db.refresh(animal)
    # Test Management's own rule ran: the latest movement decides the cage.
    assert animal.location_id == cage1.id


def test_the_record_is_the_one_test_management_shows(client, db, manager, colony):
    """Nothing is stored twice: what is entered here is what the animal's page
    in Test Management reads."""
    from api.v1.test_management.models import Vaccination

    animal = colony["animals"][0]
    created = _add(
        client,
        manager,
        animal,
        "vaccinations",
        {
            "given_on": "2026-03-01",
            "vaccine_type": "rabies",
            "next_due_on": "2027-03-01",
        },
    )
    row = db.query(Vaccination).filter(Vaccination.id == created["id"]).one()
    assert row.test_system_id == animal.id
    assert row.next_due_on.isoformat() == "2027-03-01"
    assert created["vaccine"]["name"] == "Rabies"


# ── Test Management's rules still apply ──────────────────────────────────


def test_a_value_test_management_refuses_is_refused_here_per_field(
    client, tech, colony
):
    animal = colony["animals"][0]
    # A vaccination must name its vaccine.
    refused = _add(
        client, tech, animal, "vaccinations", {"given_on": "2026-09-01"}, expect=422
    )
    assert "Vaccine is required" in str(refused)
    # A missing required field is named, as a typed route would name it.
    refused = _add(client, tech, animal, "temperatures", {}, expect=422)
    assert "fields" in refused.get("details", {}), refused
    assert "taken_on" in refused["details"]["fields"]


def test_an_unknown_kind_is_not_found(client, tech, colony):
    animal = colony["animals"][0]
    response = client.get(_url(animal, "weights"), headers=headers_for(tech))
    assert response.status_code == 404, response.text
    _add(client, tech, animal, "study-assignments", {}, expect=404)


# ── Edit, delete, review ─────────────────────────────────────────────────


def test_a_record_is_corrected_here(client, tech, colony):
    animal = colony["animals"][0]
    created = _add(client, tech, animal, "notable-events", BODIES["notable-events"])
    response = client.patch(
        _url(animal, "notable-events", created["id"]),
        headers=headers_for(tech),
        json={"notable_event": "Escaped during cage change, recaptured unharmed"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["notable_event"].startswith("Escaped")


def test_only_a_manager_deletes_a_record(client, tech, vet, manager, colony):
    animal = colony["animals"][0]
    created = _add(client, tech, animal, "wormings", {"wormed_on": "2026-09-01"})
    url = _url(animal, "wormings", created["id"])

    assert client.delete(url, headers=headers_for(tech)).status_code == 403
    assert client.delete(url, headers=headers_for(vet)).status_code == 403
    assert client.delete(url, headers=headers_for(manager)).status_code == 204
    assert created["id"] not in [
        r["id"] for r in _listed(client, tech, animal, "wormings")
    ]


def test_a_veterinarian_countersigns_an_exam_but_never_their_own(
    client, tech, vet, colony
):
    animal = colony["animals"][0]
    by_tech = _add(
        client, tech, animal, "physical-exams", {"examined_on": "2026-09-01"}
    )
    review = f"{_url(animal, 'physical-exams', by_tech['id'])}/review"

    # Recording is not attesting: a technician cannot countersign.
    assert client.post(review, headers=headers_for(tech)).status_code == 403
    signed = client.post(review, headers=headers_for(vet))
    assert signed.status_code == 200, signed.text
    assert signed.json()["reviewed_by"]["id"] == str(vet.id)

    by_vet = _add(client, vet, animal, "physical-exams", {"examined_on": "2026-09-02"})
    own = client.post(
        f"{_url(animal, 'physical-exams', by_vet['id'])}/review",
        headers=headers_for(vet),
    )
    assert own.status_code in (403, 409, 422), own.text


# ── Who may ──────────────────────────────────────────────────────────────


def test_a_user_with_no_veterinary_group_reads_and_records_nothing(
    client, outsider, colony
):
    animal = colony["animals"][0]
    assert (
        client.get(_url(animal, "wormings"), headers=headers_for(outsider)).status_code
        == 403
    )
    _add(client, outsider, animal, "wormings", {"wormed_on": "2026-09-01"}, expect=403)


def test_another_tenants_animal_is_not_found(client, db, tech):
    from api.v1.company.models import Company
    from api.v1.hr.models import Species
    from api.v1.test_management.models import TestSystem

    other = Company(id=uuid.uuid4(), company_name=f"Elsewhere {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.flush()
    species = Species(company_id=other.id, name="Rabbit")
    db.add(species)
    db.flush()
    theirs = TestSystem(company_id=other.id, name="R-1", species_id=species.id)
    db.add(theirs)
    db.commit()

    response = client.get(_url(theirs, "wormings"), headers=headers_for(tech))
    assert response.status_code == 404, response.text
    _add(client, tech, theirs, "wormings", {"wormed_on": "2026-09-01"}, expect=404)


# ── Entered from a case ──────────────────────────────────────────────────


def test_a_record_entered_from_a_case_is_linked_to_it(
    client, db, tech, vet, open_case, colony
):
    from api.v1.veterinary.models import VetCaseRecord

    animal = colony["animals"][0]
    created = _add(
        client,
        vet,
        animal,
        "vaccinations",
        {"given_on": "2026-09-01", "vaccine_type": "rabies"},
        case_id=open_case["id"],
    )
    assert created["case"] == {"id": open_case["id"], "number": open_case["number"]}

    link = (
        db.query(VetCaseRecord).filter(VetCaseRecord.record_id == created["id"]).one()
    )
    assert str(link.case_id) == open_case["id"]
    assert link.kind == "vaccinations"

    # The list says which case each record came from.
    row = next(
        r
        for r in _listed(client, vet, animal, "vaccinations")
        if r["id"] == created["id"]
    )
    assert row["case"]["number"] == open_case["number"]

    # And the case's timeline says what was done.
    thread = client.get(
        f"/chatter/veterinary_case/{open_case['id']}/messages", headers=headers_for(vet)
    )
    assert thread.status_code == 200, thread.text
    assert any(
        "Vaccination recorded for" in (m["body"] or "")
        and animal.name in (m["body"] or "")
        for m in thread.json()
    )


def test_a_record_cannot_be_entered_from_a_case_the_animal_is_not_on(
    client, vet, open_case, colony
):
    stranger = colony["animals"][2]
    refused = _add(
        client,
        vet,
        stranger,
        "wormings",
        {"wormed_on": "2026-09-01"},
        expect=422,
        case_id=open_case["id"],
    )
    assert "not on case" in str(refused)
    # Nothing was written on the way to the refusal.
    assert _listed(client, vet, stranger, "wormings") == [] or all(
        r["case"] is None for r in _listed(client, vet, stranger, "wormings")
    )


def test_nothing_more_is_recorded_from_a_closed_case(client, vet, open_case, colony):
    animal = colony["animals"][0]
    cancelled = client.post(
        f"{BASE}/cases/{open_case['id']}/transition",
        headers=headers_for(vet),
        json={"action": "cancel", "reason": "Entered in error"},
    )
    assert cancelled.status_code == 200, cancelled.text

    refused = _add(
        client,
        vet,
        animal,
        "wormings",
        {"wormed_on": "2026-09-01"},
        expect=422,
        case_id=open_case["id"],
    )
    assert "nothing more can be recorded" in str(refused)
    # The animal's record itself is still open: without the case it goes in.
    _add(client, vet, animal, "wormings", {"wormed_on": "2026-09-01"})


def test_a_case_the_user_cannot_see_is_not_named(
    client, tech, tech2, vet, colony, care_types
):
    """A technician sees only their own cases (the addon's record rule); a
    record another technician's case produced reads as a record, no case."""
    animal = colony["animals"][1]
    theirs = new_case(client, tech2, [animal.id], care_types["checkup"])
    created = _add(
        client,
        vet,
        animal,
        "fecal-tests",
        {"tested_on": "2026-09-01"},
        case_id=theirs["id"],
    )
    seen_by_tech = next(
        r
        for r in _listed(client, tech, animal, "fecal-tests")
        if r["id"] == created["id"]
    )
    assert seen_by_tech["case"] is None
    seen_by_vet = next(
        r
        for r in _listed(client, vet, animal, "fecal-tests")
        if r["id"] == created["id"]
    )
    assert seen_by_vet["case"]["number"] == theirs["number"]

    # Nor can it be entered from a case they cannot see.
    _add(
        client,
        tech,
        animal,
        "fecal-tests",
        {"tested_on": "2026-09-01"},
        expect=404,
        case_id=theirs["id"],
    )


def test_deleting_a_record_drops_its_link(client, db, vet, manager, open_case, colony):
    from api.v1.veterinary.models import VetCaseRecord

    animal = colony["animals"][0]
    created = _add(
        client,
        vet,
        animal,
        "supplementations",
        {"given_on": "2026-09-01"},
        case_id=open_case["id"],
    )
    gone = client.delete(
        _url(animal, "supplementations", created["id"]), headers=headers_for(manager)
    )
    assert gone.status_code == 204, gone.text
    assert (
        db.query(VetCaseRecord).filter(VetCaseRecord.record_id == created["id"]).count()
        == 0
    )


# ── On the clinical history ──────────────────────────────────────────────


def _timeline(client, user, animal):
    response = client.get(
        f"{BASE}/animals/{animal.id}/history", headers=headers_for(user)
    )
    assert response.status_code == 200, response.text
    return response.json()["timeline"]


def test_a_record_is_a_line_on_the_animals_timeline(client, vet, open_case, colony):
    """User feedback, 2026-11-19: the records were under their own tab only."""
    animal = colony["animals"][0]
    _add(
        client,
        vet,
        animal,
        "vaccinations",
        {"given_on": "2026-09-01", "vaccine_type": "rabies"},
        case_id=open_case["id"],
    )
    _add(
        client,
        vet,
        animal,
        "temperatures",
        {"degrees_c": "38.6", "taken_on": "2026-09-02"},
    )
    lines = [e for e in _timeline(client, vet, animal) if e["kind"] == "record"]

    # The colony is shared by this file's tests: find these two, not any.
    vaccination = next(e for e in lines if e["case_id"] == open_case["id"])
    assert vaccination["record_kind"] == "vaccinations"
    assert vaccination["title"] == "Vaccination: Rabies"
    assert vaccination["at"].startswith("2026-09-01")

    temperature = next(
        e
        for e in lines
        if e["record_kind"] == "temperatures" and e["at"].startswith("2026-09-02")
    )
    assert temperature["title"].startswith("Body temperature 38.6")
    assert temperature["case_id"] is None


def test_every_kind_has_a_line_but_veterinary_treatments(client, tech, colony):
    """A treatment is already on the history, with the plan that wrote it."""
    from api.v1.veterinary.services import record_timeline, records

    assert set(record_timeline._LINES) == set(records.kinds()) - {
        "veterinary-treatments"
    }
    animal = colony["animals"][1]
    _cage, cage = colony["cages"]
    bodies = {
        **BODIES,
        "cage-movements": {"moved_on": "2026-09-01", "move_to_id": str(cage.id)},
    }
    for kind in record_timeline._LINES:
        _add(client, tech, animal, kind, bodies[kind])
    kinds = {
        e["record_kind"]
        for e in _timeline(client, tech, animal)
        if e["kind"] == "record"
    }
    assert kinds == set(record_timeline._LINES)


def test_the_clinical_history_pdf_renders_with_records(client, tech, colony):
    animal = colony["animals"][1]
    _add(client, tech, animal, "physical-exams", BODIES["physical-exams"])
    response = client.get(
        f"{BASE}/animals/{animal.id}/history/pdf", headers=headers_for(tech)
    )
    assert response.status_code == 200, response.text


# ── A record type switched off for the deployment ────────────────────────


@pytest.fixture
def no_tb_tests(monkeypatch):
    """FEATURE_TB_TEST_TAB=false, as a region that keeps no TB tests sets it."""
    from core.config import config

    monkeypatch.setattr(config, "FEATURE_TB_TEST_TAB", False)


def test_every_record_type_has_its_own_switch_on_by_default():
    from api.v1.test_management.record_types import (
        RECORD_TYPE_FLAGS,
        enabled_record_types,
    )
    from api.v1.veterinary.services import records
    from core.config import config

    assert set(RECORD_TYPE_FLAGS) == set(records.kinds())
    assert len(set(RECORD_TYPE_FLAGS.values())) == len(RECORD_TYPE_FLAGS)
    for flag in RECORD_TYPE_FLAGS.values():
        assert flag.startswith("FEATURE_") and flag.endswith("_TAB")
        assert hasattr(config, flag), flag
    assert enabled_record_types() == list(RECORD_TYPE_FLAGS)


def test_a_type_switched_off_takes_no_record_and_is_not_listed(
    client, tech, colony, no_tb_tests
):
    animal = colony["animals"][0]
    _add(client, tech, animal, "tb-tests", BODIES["tb-tests"], expect=404)
    listed = client.get(_url(animal, "tb-tests"), headers=headers_for(tech))
    assert listed.status_code == 404, listed.text
    # Its neighbours are untouched.
    _add(client, tech, animal, "fecal-tests", BODIES["fecal-tests"])


def test_a_type_switched_off_is_not_offered_for_the_animal(
    client, tech, colony, no_tb_tests
):
    """Asked of Veterinary Care, under its own read right: the technician
    holds no Test Management group."""
    animal = colony["animals"][0]
    offered = client.get(
        f"{BASE}/animals/{animal.id}/record-types", headers=headers_for(tech)
    )
    assert offered.status_code == 200, offered.text
    assert "tb-tests" not in offered.json()
    assert "vaccinations" in offered.json()


def test_a_type_switched_off_leaves_the_clinical_history(
    client, tech, colony, monkeypatch
):
    from core.config import config

    animal = colony["animals"][2]
    _add(client, tech, animal, "tb-tests", BODIES["tb-tests"])
    assert "tb-tests" in {e.get("record_kind") for e in _timeline(client, tech, animal)}

    monkeypatch.setattr(config, "FEATURE_TB_TEST_TAB", False)
    assert "tb-tests" not in {
        e.get("record_kind") for e in _timeline(client, tech, animal)
    }
