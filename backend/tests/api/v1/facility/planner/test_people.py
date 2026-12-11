"""Study planner: consultants' terms, staff day preferences and whether HR's
"approved to train" qualifies a person (docs/FACILITY_STUDY_PLANNER_DESIGN.md)."""

from datetime import date, timedelta

import pytest

from .test_apply import _approved, _preview, _safe_first_dose, _url


def _person(db, seeded_company, task_types, species, *, contractor=False, perform=True):
    """An employee with a Kamilora login, trained on every kind of work for rats."""
    from api.v1.hr.models import ApprovalState, Employee, EmploymentType, HandsOnRecord
    from tests.helpers.users import create_verified_user

    user = create_verified_user(db, company_id=seeded_company.id)
    emp = Employee(
        company_id=seeded_company.id,
        first_name="Consultant" if contractor else "Trainer",
        last_name=f"Planner {user.id.hex[:4]}",
        employment_type=EmploymentType.contractor
        if contractor
        else EmploymentType.full_time,
        user_id=user.id,
        max_daily_hours=8,
        max_weekly_hours=40,
    )
    db.add(emp)
    db.flush()
    for tt in task_types.values():
        db.add(
            HandsOnRecord(
                company_id=seeded_company.id,
                employee_id=emp.id,
                skill_id=tt.skill_id,
                species_id=species.id,
                state_perform=ApprovalState.approved
                if perform
                else ApprovalState.submitted,
                state_train=ApprovalState.submitted
                if perform
                else ApprovalState.approved,
            )
        )
    db.commit()
    return user


def _first_slot(client, reservation, headers, safe):
    p = _preview(client, reservation, headers, safe)
    ev = next(e for e in p["staffing"]["events"] if e["slots"])
    return ev, ev["slots"][0]


def _candidates(client, reservation, headers, safe, ev, role):
    resp = client.post(
        _url(reservation, "/candidates"),
        json={"first_dose": safe, "event_key": ev["key"], "role": role},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return {c["user_id"]: c for c in resp.json()}


# ── Consultants ─────────────────────────────────────────────────────────────


@pytest.mark.usefixtures("trained_people")
def test_a_consultants_terms_keep_them_off_other_days(
    client,
    db,
    seeded_company,
    reservation,
    task_types,
    configured,
    facility_coordinator_headers,
    facility_manager_headers,
    approver_headers,
):
    consultant = _person(
        db, seeded_company, task_types, configured["species"], contractor=True
    )
    listed = client.get(
        "/facility/planner/consultants", headers=facility_coordinator_headers
    )
    assert listed.status_code == 200
    row = next(c for c in listed.json() if c["user_id"] == str(consultant.id))
    assert row["last_resort"] and not row["has_terms"], (
        "no terms = any day, last resort"
    )

    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    ev, slot = _first_slot(client, reservation, facility_coordinator_headers, safe)
    before = _candidates(
        client, reservation, facility_coordinator_headers, safe, ev, slot["role"]
    )
    assert before[str(consultant.id)]["consultant"]

    day = date.fromisoformat(ev["date"])
    saved = client.put(
        f"/facility/planner/consultants/{consultant.id}",
        json={
            "available_to": (day - timedelta(days=1)).isoformat(),
            "weekdays": [day.weekday()],
            "last_resort": False,
        },
        headers=facility_manager_headers,
    )
    assert saved.status_code == 200, saved.text
    assert (
        saved.json()["weekdays"] == [day.weekday()] and not saved.json()["last_resort"]
    )

    after = _candidates(
        client, reservation, facility_coordinator_headers, safe, ev, slot["role"]
    )
    c = after[str(consultant.id)]
    assert c["status"] == "unavailable" and "available until" in c["reason"]


def test_consultant_terms_refusals(
    client,
    db,
    seeded_company,
    task_types,
    configured,
    facility_manager_headers,
    facility_coordinator_headers,
):
    consultant = _person(
        db, seeded_company, task_types, configured["species"], contractor=True
    )
    employee = _person(db, seeded_company, task_types, configured["species"])
    url = f"/facility/planner/consultants/{consultant.id}"
    backwards = client.put(
        url,
        json={"available_from": "2031-05-10", "available_to": "2031-05-01"},
        headers=facility_manager_headers,
    )
    assert (
        backwards.status_code == 422
        and "available_to" in backwards.json()["details"]["fields"]
    )
    assert (
        client.put(
            url, json={"weekdays": [7]}, headers=facility_manager_headers
        ).status_code
        == 422
    )
    assert (
        client.put(
            f"/facility/planner/consultants/{employee.id}",
            json={},
            headers=facility_manager_headers,
        ).status_code
        == 404
    ), "only a Contractor has consultant terms"
    assert (
        client.put(url, json={}, headers=facility_coordinator_headers).status_code
        == 403
    )


# ── Day preferences ─────────────────────────────────────────────────────────


def test_a_preference_is_shown_on_the_candidate_list(
    client,
    reservation,
    trained_people,
    facility_coordinator_headers,
    facility_manager_headers,
    approver_headers,
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    ev, slot = _first_slot(client, reservation, facility_coordinator_headers, safe)
    day = date.fromisoformat(ev["date"])
    who = str(trained_people[0].id)

    first = client.post(
        "/facility/planner/preferences",
        json={"user_id": who, "kind": "prefer", "weekday": day.weekday()},
        headers=facility_manager_headers,
    )
    assert first.status_code == 201, first.text
    again = client.post(
        "/facility/planner/preferences",
        json={
            "user_id": who,
            "kind": "avoid",
            "weekday": day.weekday(),
            "note": "School run",
        },
        headers=facility_manager_headers,
    )
    assert again.json()["id"] == first.json()["id"], "one preference per person and day"

    c = _candidates(
        client, reservation, facility_coordinator_headers, safe, ev, slot["role"]
    )[who]
    assert c["preference"] and c["preference"].startswith("Would rather not")

    listed = client.get(
        "/facility/planner/preferences", headers=facility_coordinator_headers
    ).json()
    assert any(
        p["id"] == first.json()["id"] and p["note"] == "School run"
        for p in listed["preferences"]
    )
    gone = client.post(
        "/facility/planner/preferences/bulk-delete",
        json={"ids": [first.json()["id"]]},
        headers=facility_manager_headers,
    )
    assert gone.json() == {"deleted": 1}


def test_preference_refusals(
    client, trained_people, facility_manager_headers, other_tenant_headers
):
    who = str(trained_people[0].id)
    both = client.post(
        "/facility/planner/preferences",
        json={"user_id": who, "kind": "prefer", "weekday": 1, "day": "2031-01-07"},
        headers=facility_manager_headers,
    )
    assert both.status_code == 422
    neither = client.post(
        "/facility/planner/preferences",
        json={"user_id": who, "kind": "prefer"},
        headers=facility_manager_headers,
    )
    assert neither.status_code == 422
    kind = client.post(
        "/facility/planner/preferences",
        json={"user_id": who, "kind": "love", "weekday": 1},
        headers=facility_manager_headers,
    )
    assert kind.status_code == 422 and "kind" in kind.json()["details"]["fields"]
    stranger = client.post(
        "/facility/planner/preferences",
        json={"user_id": who, "kind": "prefer", "weekday": 1},
        headers=other_tenant_headers,
    )
    assert stranger.status_code in (403, 422), (
        "another company's person can't be chosen"
    )


# ── Approved to train ───────────────────────────────────────────────────────


@pytest.mark.usefixtures("trained_people")
def test_approved_to_train_counts_until_switched_off(
    client,
    db,
    seeded_company,
    reservation,
    task_types,
    configured,
    facility_coordinator_headers,
    facility_manager_headers,
    approver_headers,
):
    trainer = _person(
        db, seeded_company, task_types, configured["species"], perform=False
    )
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    ev, slot = _first_slot(client, reservation, facility_coordinator_headers, safe)
    on = _candidates(
        client, reservation, facility_coordinator_headers, safe, ev, slot["role"]
    )[str(trainer.id)]
    assert on["train_only"] and on["status"] != "unavailable"

    put = client.put(
        "/facility/planner/settings",
        json={"train_counts": False},
        headers=facility_manager_headers,
    )
    try:
        assert put.status_code == 200 and put.json()["train_counts"] is False
        off = _candidates(
            client, reservation, facility_coordinator_headers, safe, ev, slot["role"]
        )[str(trainer.id)]
        assert off["status"] == "unavailable" and "Hands-On Training" in off["reason"]
    finally:
        client.put(
            "/facility/planner/settings",
            json={"train_counts": True},
            headers=facility_manager_headers,
        )
