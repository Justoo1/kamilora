"""QA common-bug rules (CLAUDE.md "QA common bugs", CB-01…CB-30) applied to
Veterinary Care: search that treats `%`/`_` literally, click-a-heading sort,
date order and past-only dates, numeric bounds, unique names, plain per-field
errors, closed records read-only, reasons on cancel/reopen, in-use records
that can't be deleted, and readable change logs."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from .conftest import BASE, headers_for, new_case


def _fields(response) -> dict:
    return (response.json().get("details") or {}).get("fields") or {}


def _transition(client, user, case_id, action, **extra):
    return client.post(
        f"{BASE}/cases/{case_id}/transition",
        headers=headers_for(user),
        json={"action": action, **extra},
    )


@pytest.fixture
def taken_case(client, tech, vet, colony, care_types):
    case = new_case(client, tech, [colony["animals"][0].id], care_types["checkup"])
    taken = client.post(f"{BASE}/cases/{case['id']}/take", headers=headers_for(vet))
    assert taken.status_code == 200, taken.text
    return taken.json()


def _plan(client, user, case_id, animal_id, **extra):
    payload = {
        "test_system_id": str(animal_id),
        "drug_name": "Meloxicam",
        "dose": "0.1",
        "dose_unit": "mg/kg",
        "route": "po",
        "frequency": "sid",
        "start_date": date.today().isoformat(),
        **extra,
    }
    return client.post(
        f"{BASE}/cases/{case_id}/plans", headers=headers_for(user), json=payload
    )


def _notes_on(db, res_id) -> list[str]:
    from api.v1.chatter.models import Message

    db.expire_all()
    return [
        m.body or ""
        for m in db.query(Message).filter(Message.res_id == uuid.UUID(str(res_id)))
    ]


# ── Search (CB-15) and sort ──────────────────────────────────────────────


def test_case_search_treats_percent_literally(client, tech, vet, colony, care_types):
    marked = new_case(
        client,
        tech,
        [colony["animals"][1].id],
        care_types["other"],
        title="Dose 50% reduced",
    )
    plain = new_case(client, tech, [colony["animals"][1].id], care_types["other"])
    rows = client.get(
        f"{BASE}/cases", params={"q": "%", "size": 100}, headers=headers_for(vet)
    ).json()["items"]
    ids = {r["id"] for r in rows}
    assert marked["id"] in ids
    assert plain["id"] not in ids
    # `_` is a single-character wildcard unless escaped.
    under = client.get(
        f"{BASE}/cases", params={"q": "_", "size": 100}, headers=headers_for(vet)
    ).json()["items"]
    assert plain["id"] not in {r["id"] for r in under}


@pytest.mark.parametrize(
    "key", ["animal", "care_type", "assigned_to", "title", "priority", "state"]
)
def test_case_sort_by_every_column(client, vet, key):
    for sort in (key, f"-{key}"):
        response = client.get(
            f"{BASE}/cases",
            params={"sort": sort, "size": 100},
            headers=headers_for(vet),
        )
        assert response.status_code == 200, response.text


def test_case_sort_by_care_type_is_case_insensitive_and_flips(client, vet):
    asc = client.get(
        f"{BASE}/cases",
        params={"sort": "care_type", "size": 100, "state": "all"},
        headers=headers_for(vet),
    ).json()["items"]
    names = [r["care_type"]["name"].lower() for r in asc]
    assert names == sorted(names)
    desc = client.get(
        f"{BASE}/cases",
        params={"sort": "-care_type", "size": 100, "state": "all"},
        headers=headers_for(vet),
    ).json()["items"]
    assert [r["care_type"]["name"].lower() for r in desc] == sorted(names, reverse=True)


def test_bad_assignee_filter_is_a_422_not_a_500(client, vet):
    response = client.get(
        f"{BASE}/cases", params={"assigned_to": "nobody"}, headers=headers_for(vet)
    )
    assert response.status_code == 422


def test_observation_search_and_sort(client, tech, vet, colony):
    animal = colony["animals"][2]
    obs = client.post(
        f"{BASE}/observations",
        headers=headers_for(tech),
        json={"animal_ids": [str(animal.id)], "notes": "Porphyrin 100% around eyes"},
    )
    assert obs.status_code == 201, obs.text
    found = client.get(
        f"{BASE}/observations",
        params={"q": "100%", "status": "open", "size": 100},
        headers=headers_for(vet),
    ).json()["items"]
    assert obs.json()["id"] in {o["id"] for o in found}
    by_animal = client.get(
        f"{BASE}/observations",
        params={"q": animal.name, "size": 100},
        headers=headers_for(vet),
    ).json()["items"]
    assert obs.json()["id"] in {o["id"] for o in by_animal}
    for sort in ("severity", "-severity", "observed_at", "animal", "-status"):
        assert (
            client.get(
                f"{BASE}/observations", params={"sort": sort}, headers=headers_for(vet)
            ).status_code
            == 200
        )


def test_config_lists_search(client, manager):
    rows = client.get(
        f"{BASE}/care-types", params={"q": "surg"}, headers=headers_for(manager)
    ).json()
    assert [r["code"] for r in rows] == ["surgery"]
    none = client.get(
        f"{BASE}/clinical-signs", params={"q": "%"}, headers=headers_for(manager)
    ).json()
    assert none == []
    assert (
        client.get(
            f"{BASE}/round-rooms", params={"q": "zzz"}, headers=headers_for(manager)
        ).json()
        == []
    )


# ── Dates (CB-01 / CB-02) ────────────────────────────────────────────────


def test_request_date_in_future_is_a_field_error(client, tech, colony, care_types):
    response = client.post(
        f"{BASE}/cases",
        headers=headers_for(tech),
        json={
            "care_type_id": str(care_types["checkup"].id),
            "animal_ids": [str(colony["animals"][0].id)],
            "description": "x",
            "request_date": (date.today() + timedelta(days=2)).isoformat(),
        },
    )
    assert response.status_code == 422
    assert "future" in _fields(response)["request_date"]


def test_plan_end_before_start_on_create_and_edit(client, vet, taken_case, colony):
    animal = colony["animals"][0].id
    today = date.today()
    bad = _plan(
        client,
        vet,
        taken_case["id"],
        animal,
        start_date=today.isoformat(),
        end_date=(today - timedelta(days=1)).isoformat(),
    )
    assert bad.status_code == 422
    assert _fields(bad)["end_date"] == "End date must be on or after Start date."

    plan = _plan(
        client,
        vet,
        taken_case["id"],
        animal,
        start_date=(today + timedelta(days=3)).isoformat(),
    ).json()
    # PATCH sends only the end date; the check uses the stored start date.
    patched = client.patch(
        f"{BASE}/plans/{plan['id']}",
        headers=headers_for(vet),
        json={"end_date": (today + timedelta(days=1)).isoformat()},
    )
    assert patched.status_code == 422
    assert "end_date" in _fields(patched)


def test_past_only_dates_refuse_the_future(client, tech, vet, taken_case, colony):
    future = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    note = client.post(
        f"{BASE}/cases/{taken_case['id']}/notes",
        headers=headers_for(vet),
        json={"subjective": "Quiet", "exam_at": future},
    )
    assert note.status_code == 422
    assert "exam_at" in _fields(note)

    obs = client.post(
        f"{BASE}/observations",
        headers=headers_for(tech),
        json={
            "animal_ids": [str(colony["animals"][0].id)],
            "notes": "Hunched",
            "observed_at": future,
        },
    )
    assert obs.status_code == 422
    assert "observed_at" in _fields(obs)

    score = client.post(
        f"{BASE}/endpoint-scores",
        headers=headers_for(tech),
        json={
            "test_system_id": str(colony["animals"][0].id),
            "appearance": 0,
            "behaviour": 0,
            "hydration": 0,
            "respiration": 0,
            "body_condition": 0,
            "scored_at": future,
        },
    )
    assert score.status_code == 422
    assert "scored_at" in _fields(score)


def test_report_window_refuses_to_before_from(client, manager):
    response = client.get(
        f"{BASE}/reports/summary",
        params={"date_from": "2026-05-10", "date_to": "2026-05-01"},
        headers=headers_for(manager),
    )
    assert response.status_code == 422
    assert "date_to" in _fields(response)


# ── Numbers (CB-06 / 07 / 09) ────────────────────────────────────────────


def test_dose_bounds_and_unit(client, vet, taken_case, colony):
    animal = colony["animals"][0].id
    huge = _plan(client, vet, taken_case["id"], animal, dose="1000000000")
    assert huge.status_code == 422
    assert "dose" in _fields(huge)
    negative = _plan(client, vet, taken_case["id"], animal, dose="-1")
    assert negative.status_code == 422
    no_unit = _plan(client, vet, taken_case["id"], animal, dose_unit="  ")
    assert no_unit.status_code == 422
    assert "dose_unit" in _fields(no_unit)
    many_places = _plan(client, vet, taken_case["id"], animal, dose="0.123456")
    assert many_places.status_code == 422


def test_case_duration_bounds(client, tech, colony, care_types):
    body = {
        "care_type_id": str(care_types["checkup"].id),
        "animal_ids": [str(colony["animals"][0].id)],
        "description": "x",
    }
    for bad in ("-1", "10000000", "1.234"):
        response = client.post(
            f"{BASE}/cases",
            headers=headers_for(tech),
            json={**body, "expected_duration_hours": bad},
        )
        assert response.status_code == 422, bad
        assert "expected_duration_hours" in _fields(response)


# ── Text and uniqueness (CB-10 / CB-13) ──────────────────────────────────


def test_whitespace_only_description_is_required(client, tech, colony, care_types):
    response = client.post(
        f"{BASE}/cases",
        headers=headers_for(tech),
        json={
            "care_type_id": str(care_types["checkup"].id),
            "animal_ids": [str(colony["animals"][0].id)],
            "description": "   ",
        },
    )
    assert response.status_code == 422
    assert _fields(response)["description"] == "Description is required."


def test_care_type_names_unique_ignoring_case_and_spaces(client, manager):
    name = f"Post op {uuid.uuid4().hex[:4]}"
    first = client.post(
        f"{BASE}/care-types", headers=headers_for(manager), json={"name": name}
    )
    assert first.status_code == 201, first.text
    dup = client.post(
        f"{BASE}/care-types",
        headers=headers_for(manager),
        json={"name": f"  {name.upper().replace(' ', '   ')} "},
    )
    assert dup.status_code == 409
    assert "already exists" in _fields(dup)["name"]

    other = client.post(
        f"{BASE}/care-types",
        headers=headers_for(manager),
        json={"name": f"Other {uuid.uuid4().hex[:4]}"},
    ).json()
    rename = client.patch(
        f"{BASE}/care-types/{other['id']}",
        headers=headers_for(manager),
        json={"name": name.lower()},
    )
    assert rename.status_code == 409
    assert "name" in _fields(rename)


def test_sign_names_unique_on_rename_and_stored_normalised(client, manager):
    a = client.post(
        f"{BASE}/clinical-signs",
        headers=headers_for(manager),
        json={"name": f"  Head   tilt {uuid.uuid4().hex[:4]} "},
    )
    assert a.status_code == 201, a.text
    assert "  " not in a.json()["name"] and a.json()["name"] == a.json()["name"].strip()
    b = client.post(
        f"{BASE}/clinical-signs",
        headers=headers_for(manager),
        json={"name": f"Circling {uuid.uuid4().hex[:4]}"},
    ).json()
    clash = client.patch(
        f"{BASE}/clinical-signs/{b['id']}",
        headers=headers_for(manager),
        json={"name": a.json()["name"].upper()},
    )
    assert clash.status_code == 409
    assert "already exists" in _fields(clash)["name"]


def test_care_type_in_use_says_how_many(client, manager, tech, colony, care_types):
    # Self-sufficient: under `make test-be` (xdist, loadgroup) the tests that
    # create checkup cases may run on another worker, whose tenant is not ours.
    new_case(client, tech, [colony["animals"][0].id], care_types["checkup"])
    response = client.delete(
        f"{BASE}/care-types/{care_types['checkup'].id}", headers=headers_for(manager)
    )
    assert response.status_code == 409
    assert "used by" in response.json()["message"]
    assert "case" in response.json()["message"]
    # The dialog shows this text and offers Deactivate (QA: it said only
    # "Something went wrong").
    assert "Deactivate it instead" in response.json()["message"]


def test_settings_order_error_is_under_the_field(client, manager):
    response = client.patch(
        f"{BASE}/settings",
        headers=headers_for(manager),
        json={"endpoint_warn_score": 9, "endpoint_critical_score": 9},
    )
    assert response.status_code == 422
    assert "endpoint_critical_score" in _fields(response)


# ── Lifecycle (CB-27 / CB-28) and audit (CB-24) ──────────────────────────


def test_closed_case_is_read_only_on_the_api(client, tech, vet, colony, care_types):
    case = new_case(client, tech, [colony["animals"][0].id], care_types["grooming"])
    client.post(f"{BASE}/cases/{case['id']}/take", headers=headers_for(vet))
    assert _transition(client, vet, case["id"], "complete").status_code == 200
    edit = client.patch(
        f"{BASE}/cases/{case['id']}", headers=headers_for(vet), json={"title": "late"}
    )
    assert edit.status_code == 409
    assert "read-only" in edit.json()["message"]


def test_cancel_needs_a_reason_and_logs_it(client, db, tech, colony, care_types):
    case = new_case(client, tech, [colony["animals"][0].id], care_types["other"])
    missing = _transition(client, tech, case["id"], "cancel", reason="   ")
    assert missing.status_code == 422
    assert "reason" in _fields(missing)
    done = _transition(client, tech, case["id"], "cancel", reason="Filed in error")
    assert done.status_code == 200
    assert any("Filed in error" in body for body in _notes_on(db, case["id"]))


def test_case_with_clinical_record_cannot_be_deleted(
    client, manager, vet, taken_case, colony
):
    assert (
        _plan(client, vet, taken_case["id"], colony["animals"][0].id).status_code == 201
    )
    detail = client.get(
        f"{BASE}/cases/{taken_case['id']}", headers=headers_for(manager)
    ).json()
    assert "treatment plan" in detail["delete_blocker"]
    result = client.post(
        f"{BASE}/cases/bulk-delete",
        headers=headers_for(manager),
        json={"ids": [taken_case["id"]]},
    ).json()
    assert result["done_ids"] == []
    assert "Cancel it instead" in result["failed"][0]["reason"]
    assert (
        client.delete(
            f"{BASE}/cases/{taken_case['id']}", headers=headers_for(manager)
        ).status_code
        == 409
    )


def test_completed_case_cannot_be_deleted(
    client, tech, vet, manager, colony, care_types
):
    case = new_case(client, tech, [colony["animals"][0].id], care_types["grooming"])
    client.post(f"{BASE}/cases/{case['id']}/take", headers=headers_for(vet))
    _transition(client, vet, case["id"], "complete")
    response = client.delete(f"{BASE}/cases/{case['id']}", headers=headers_for(manager))
    assert response.status_code == 409
    assert "completed" in response.json()["message"]


def test_plan_change_is_logged_old_to_new(client, db, vet, taken_case, colony):
    plan = _plan(client, vet, taken_case["id"], colony["animals"][0].id).json()
    patched = client.patch(
        f"{BASE}/plans/{plan['id']}", headers=headers_for(vet), json={"dose": "0.2"}
    )
    assert patched.status_code == 200, patched.text
    assert any("Dose: 0.1 → 0.2" in body for body in _notes_on(db, taken_case["id"]))


def test_case_field_edits_are_tracked(client, db, tech, colony, care_types):
    from api.v1.chatter.models import MessageTrackingValue

    case = new_case(client, tech, [colony["animals"][0].id], care_types["checkup"])
    client.patch(
        f"{BASE}/cases/{case['id']}",
        headers=headers_for(tech),
        json={"title": "Now titled"},
    )
    db.expire_all()
    tracked = (
        db.query(MessageTrackingValue)
        .filter(MessageTrackingValue.new_value == "Now titled")
        .all()
    )
    assert tracked and tracked[0].field_label == "Summary"


def test_dose_board_and_endpoint_watch_search(client, vet, taken_case, colony):
    animal = colony["animals"][0]
    assert (
        _plan(
            client,
            vet,
            taken_case["id"],
            animal.id,
            drug_name="Buprenorphine",
            frequency="once",
        ).status_code
        == 201
    )
    found = client.get(
        f"{BASE}/doses/board", params={"q": "bupren"}, headers=headers_for(vet)
    ).json()
    assert found and all(d["drug_name"] == "Buprenorphine" for d in found)
    assert (
        client.get(
            f"{BASE}/doses/board", params={"q": "%"}, headers=headers_for(vet)
        ).json()
        == []
    )
    assert (
        client.get(
            f"{BASE}/endpoint-watch", params={"q": "%"}, headers=headers_for(vet)
        ).json()
        == []
    )


def test_rounds_list_search(client, vet):
    response = client.get(f"{BASE}/rounds", params={"q": "%"}, headers=headers_for(vet))
    assert response.status_code == 200
    assert response.json() == []
