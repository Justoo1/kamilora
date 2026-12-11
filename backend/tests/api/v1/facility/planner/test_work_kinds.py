"""Kinds of work from HR's Training Skills: a Task Type is made when a skill
is chosen, suggestions by name (and a "Dose ..." skill for each dosing route),
and dose tasks booked by their groups' route."""

from ..conftest import _make_training_skill


def _kinds(client, headers):
    resp = client.get("/facility/planner/work-kinds", headers=headers)
    assert resp.status_code == 200, resp.text
    return {k["skill"]: k for k in resp.json()}


def test_choosing_a_training_skill_makes_its_task_type(
    client, db, fresh_company, other_tenant_headers
):
    from api.v1.facility.models import FacilityTaskType

    skill = _make_training_skill(db, fresh_company, name="Eye exams")
    resp = client.put(
        "/facility/planner/work-kinds",
        json={"skill": "Ophthalmology", "training_skill_id": str(skill.id)},
        headers=other_tenant_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["task_type_name"] == "Eye exams"
    assert body["training_skill_id"] == str(skill.id)
    tt = db.query(FacilityTaskType).filter(FacilityTaskType.skill_id == skill.id).one()
    assert tt.default_duration_minutes == 30 and tt.is_active

    again = client.put(
        "/facility/planner/work-kinds",
        json={"skill": "Ophthalmology", "training_skill_id": str(skill.id)},
        headers=other_tenant_headers,
    )
    assert again.json()["task_type_id"] == str(tt.id), (
        "the same Task Type, not a second"
    )

    stranger = client.put(
        "/facility/planner/work-kinds",
        json={"skill": "Ophthalmology", "training_skill_id": str(fresh_company.id)},
        headers=other_tenant_headers,
    )
    assert stranger.status_code == 422
    assert "training_skill_id" in stranger.json()["details"]["fields"]


def test_suggestions_by_name_and_dosing_route(
    client, db, fresh_company, other_tenant_headers
):
    eyes = _make_training_skill(db, fresh_company, name="Ophthalmology")
    sc = _make_training_skill(db, fresh_company, name="Dose - SC")
    gavage = _make_training_skill(db, fresh_company, name="Dose - PO Gavage")
    _make_training_skill(db, fresh_company, name="Blood Collection - SC")  # not a dose

    kinds = _kinds(client, other_tenant_headers)
    assert kinds["Ophthalmology"]["suggested_skill_id"] == str(eyes.id)
    assert kinds["Dosing (SC)"]["suggested_skill_id"] == str(sc.id)
    assert kinds["Dosing (Oral gavage)"]["suggested_skill_id"] == str(gavage.id)
    assert (
        kinds["Dosing (SC)"]["route"] and kinds["Dosing (SC)"]["task_type_id"] is None
    )

    used = client.post(
        "/facility/planner/work-kinds/use-suggestions", headers=other_tenant_headers
    )
    assert used.status_code == 200 and used.json()["saved"] >= 3
    kinds = _kinds(client, other_tenant_headers)
    assert (
        kinds["Dosing (SC)"]["saved"]
        and kinds["Dosing (SC)"]["task_type_name"] == "Dose - SC"
    )
    assert kinds["Ophthalmology"]["task_type_name"] == "Ophthalmology"


def test_dose_tasks_are_booked_by_route():
    from api.v1.facility.planner.staffing import dose_by_route

    model = {
        "groups": [
            {"number": 1, "method": "sc"},
            {"number": 2, "method": "sc"},
            {"number": 3, "method": "gavage"},
        ]
    }
    tasks = [
        {"kind": "dose", "skill": "Dosing", "groups": [1, 2]},
        {"kind": "dose", "skill": "Dosing", "groups": [3]},
        {"kind": "dose", "skill": "Dosing", "groups": [2, 3]},  # two routes: unchanged
        {"kind": "procedure", "skill": "Body weights", "groups": [1]},
    ]
    kinds = {
        "dosing (sc)": {"task_type_id": "tt-sc"},
        "dosing (oral gavage)": {"task_type_id": None},  # not mapped: unchanged
    }
    dose_by_route(tasks, model, kinds)
    assert [t["skill"] for t in tasks] == [
        "Dosing (SC)",
        "Dosing",
        "Dosing",
        "Body weights",
    ]


def test_a_kind_of_work_can_be_made_and_deleted_by_hand(
    client, db, fresh_company, other_tenant_headers
):
    skill = _make_training_skill(db, fresh_company, name="Cage changing")
    made = client.post(
        "/facility/planner/work-kinds",
        json={"skill": "  Cage   change ", "training_skill_id": str(skill.id)},
        headers=other_tenant_headers,
    )
    assert made.status_code == 201, made.text
    assert made.json()["skill"] == "Cage change" and made.json()["custom"] is True
    assert made.json()["task_type_name"] == "Cage changing"

    dup = client.post(
        "/facility/planner/work-kinds",
        json={"skill": "cage CHANGE"},
        headers=other_tenant_headers,
    )
    assert (
        dup.status_code == 422
        and "already exists" in dup.json()["details"]["fields"]["skill"]
    )
    builtin = client.post(
        "/facility/planner/work-kinds",
        json={"skill": "Dosing (SC)"},
        headers=other_tenant_headers,
    )
    assert builtin.status_code == 422

    kinds = _kinds(client, other_tenant_headers)
    assert kinds["Cage change"]["custom"] and not kinds["Dosing (SC)"]["custom"]

    # A kind the planner always has can't be deleted, even once saved.
    client.put(
        "/facility/planner/work-kinds",
        json={"skill": "Dosing (SC)", "training_skill_id": str(skill.id)},
        headers=other_tenant_headers,
    )
    refused = client.post(
        "/facility/planner/work-kinds/delete",
        json={"skills": ["Dosing (SC)"]},
        headers=other_tenant_headers,
    )
    assert refused.status_code == 422
    gone = client.post(
        "/facility/planner/work-kinds/delete",
        json={"skills": ["cage change"]},
        headers=other_tenant_headers,
    )
    assert gone.status_code == 200 and gone.json() == {"deleted": 1}
    assert "Cage change" not in _kinds(client, other_tenant_headers)


def test_creating_a_kind_can_move_procedures_to_it(
    client, db, fresh_company, other_tenant_headers
):
    library = client.get(
        "/facility/planner/library", headers=other_tenant_headers
    ).json()
    proc = next(e for e in library if e["skill"])
    made = client.post(
        "/facility/planner/work-kinds",
        json={"skill": "Cage change", "procedure_keys": [proc["key"]]},
        headers=other_tenant_headers,
    )
    assert made.status_code == 201, made.text
    assert proc["name"] in made.json()["procedures"]
    assert made.json()["custom"] is False, "a procedure names it now"

    after = {
        e["key"]: e
        for e in client.get(
            "/facility/planner/library", headers=other_tenant_headers
        ).json()
    }
    assert (
        after[proc["key"]]["skill"] == "Cage change"
        and after[proc["key"]]["customised"]
    )
    refused = client.post(
        "/facility/planner/work-kinds/delete",
        json={"skills": ["Cage change"]},
        headers=other_tenant_headers,
    )
    assert refused.status_code == 422

    unknown = client.post(
        "/facility/planner/work-kinds",
        json={"skill": "Something else", "procedure_keys": ["no_such_procedure"]},
        headers=other_tenant_headers,
    )
    assert (
        unknown.status_code == 422
        and "procedure_keys" in unknown.json()["details"]["fields"]
    )
    assert "Something else" not in _kinds(client, other_tenant_headers), "nothing saved"
