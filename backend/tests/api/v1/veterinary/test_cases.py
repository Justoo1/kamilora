"""Care cases: the ported `veterinary.care.task` — numbering, the addon's
record rule, the workflow and its actor rules, overdue, and the fixed Odoo
defects (docs/VETERINARY_PORT_SPEC.md §3)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from .conftest import BASE, headers_for, make_user, new_case


def _transition(client, user, case_id, action, **extra):
    return client.post(
        f"{BASE}/cases/{case_id}/transition",
        headers=headers_for(user),
        json={"action": action, **extra},
    )


def test_seeded_care_types_are_the_addons_eight(care_types):
    assert set(care_types) == {
        "checkup",
        "vaccination",
        "surgery",
        "dental",
        "grooming",
        "emergency",
        "laboratory",
        "other",
    }


def test_create_numbers_derives_room_and_due(client, tech, colony, care_types):
    animal = colony["animals"][0]
    case = new_case(client, tech, [animal.id], care_types["checkup"])

    assert re.fullmatch(r"VET\d{5}", case["number"])
    assert case["state"] == "submitted"
    assert case["priority"] == "medium"  # care type default
    assert case["requested_by"]["id"] == str(tech.id)
    assert case["room"]["id"] == str(colony["room"].id)
    assert case["animals"][0]["id"] == str(animal.id)
    # Checkup SLA is 168 h.
    due = datetime.fromisoformat(case["due_at"])
    assert timedelta(hours=167) < due - datetime.now(UTC) <= timedelta(hours=168)
    assert case["is_overdue"] is False


def test_save_as_draft(client, tech, colony, care_types):
    case = new_case(
        client, tech, [colony["animals"][0].id], care_types["grooming"], submit=False
    )
    assert case["state"] == "draft"
    assert "submit" in case["available_actions"]


def test_request_date_cannot_be_in_future(client, tech, colony, care_types):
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
    assert "future" in response.json()["message"]


def test_record_rule_users_see_only_their_own(
    client, tech, tech2, vet, colony, care_types
):
    case = new_case(client, tech, [colony["animals"][0].id], care_types["dental"])

    assert (
        client.get(f"{BASE}/cases/{case['id']}", headers=headers_for(tech2)).status_code
        == 404
    )
    listed = client.get(f"{BASE}/cases?size=100", headers=headers_for(tech2)).json()[
        "items"
    ]
    assert case["id"] not in {c["id"] for c in listed}

    # read_all (Veterinarian) sees everything.
    assert (
        client.get(f"{BASE}/cases/{case['id']}", headers=headers_for(vet)).status_code
        == 200
    )


def test_no_group_no_access(client, outsider):
    assert client.get(f"{BASE}/cases", headers=headers_for(outsider)).status_code == 403


def test_only_requester_submits(client, tech, vet, colony, care_types):
    case = new_case(
        client, tech, [colony["animals"][0].id], care_types["checkup"], submit=False
    )
    refused = _transition(client, vet, case["id"], "submit")
    assert refused.status_code == 403
    assert _transition(client, tech, case["id"], "submit").status_code == 200


def test_start_requires_assignee_and_take_does_both(
    client, tech, vet, colony, care_types
):
    case = new_case(client, tech, [colony["animals"][1].id], care_types["checkup"])
    refused = _transition(client, vet, case["id"], "start")
    assert refused.status_code == 403
    assert "assigned" in refused.json()["message"]

    taken = client.post(f"{BASE}/cases/{case['id']}/take", headers=headers_for(vet))
    assert taken.status_code == 200, taken.text
    body = taken.json()
    assert body["state"] == "in_progress"
    assert body["assigned_to"]["id"] == str(vet.id)
    assert body["started_at"] is not None


def test_users_cannot_take(client, tech, tech2, colony, care_types):
    case = new_case(client, tech, [colony["animals"][1].id], care_types["checkup"])
    assert (
        client.post(
            f"{BASE}/cases/{case['id']}/take", headers=headers_for(tech2)
        ).status_code
        == 403
    )


def test_clinical_completion_needs_outcome_and_notes(
    client, tech, vet, colony, care_types
):
    case = new_case(client, tech, [colony["animals"][0].id], care_types["checkup"])
    client.post(f"{BASE}/cases/{case['id']}/take", headers=headers_for(vet))

    missing = _transition(client, vet, case["id"], "complete")
    assert missing.status_code == 422
    assert "outcome" in missing.json()["message"].lower()

    done = _transition(
        client,
        vet,
        case["id"],
        "complete",
        outcome="resolved",
        completion_notes="Responded to fluids.",
        diagnosis="Mild dehydration",
    )
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["state"] == "completed"
    assert body["completed_by"]["id"] == str(vet.id)
    assert body["completed_at"] is not None
    assert body["diagnosis"] == "Mild dehydration"
    assert body["can_edit"] is False


def test_non_clinical_completes_without_outcome(client, tech, vet, colony, care_types):
    case = new_case(client, tech, [colony["animals"][0].id], care_types["grooming"])
    client.post(f"{BASE}/cases/{case['id']}/take", headers=headers_for(vet))
    assert _transition(client, vet, case["id"], "complete").status_code == 200


def test_reset_only_from_cancelled_and_only_manager(
    client, tech, vet, manager, colony, care_types
):
    case = new_case(client, tech, [colony["animals"][0].id], care_types["grooming"])
    client.post(f"{BASE}/cases/{case['id']}/take", headers=headers_for(vet))
    _transition(client, vet, case["id"], "complete")
    # The addon could reset a *completed* task, wiping its completion date.
    assert _transition(client, manager, case["id"], "reset").status_code == 409

    other = new_case(client, tech, [colony["animals"][0].id], care_types["grooming"])
    assert (
        _transition(
            client, tech, other["id"], "cancel", reason="Filed twice"
        ).status_code
        == 200
    )
    assert _transition(client, vet, other["id"], "reset", reason="x").status_code == 403
    # Reopening a closed record needs a reason (CB-27).
    no_reason = _transition(client, manager, other["id"], "reset")
    assert no_reason.status_code == 422
    assert "reason" in no_reason.json()["details"]["fields"]
    reset = _transition(client, manager, other["id"], "reset", reason="Wrong cage")
    assert reset.status_code == 200
    assert reset.json()["state"] == "draft"


def test_edit_rules(client, tech, tech2, vet, colony, care_types):
    case = new_case(client, tech, [colony["animals"][0].id], care_types["checkup"])
    # The requester edits their own; a diagnosis is a vet's call.
    ok = client.patch(
        f"{BASE}/cases/{case['id']}",
        headers=headers_for(tech),
        json={"title": "Cage 1 dog"},
    )
    assert ok.status_code == 200
    assert ok.json()["title"] == "Cage 1 dog"
    refused = client.patch(
        f"{BASE}/cases/{case['id']}", headers=headers_for(tech), json={"diagnosis": "x"}
    )
    assert refused.status_code == 403
    # Reassigning recomputes nothing but tracks the assignee.
    assigned = client.patch(
        f"{BASE}/cases/{case['id']}",
        headers=headers_for(vet),
        json={"assigned_to_id": str(vet.id)},
    )
    assert assigned.status_code == 200
    assert assigned.json()["assigned_to"]["id"] == str(vet.id)


def test_overdue_is_evaluated_now_not_at_write_time(
    client, db, tech, vet, colony, care_types
):
    from api.v1.veterinary.models import VetCase

    case = new_case(client, tech, [colony["animals"][2].id], care_types["checkup"])
    row = db.query(VetCase).filter(VetCase.id == uuid.UUID(case["id"])).one()
    row.due_at = datetime.now(UTC) - timedelta(hours=1)
    db.commit()

    fresh = client.get(f"{BASE}/cases/{case['id']}", headers=headers_for(vet)).json()
    assert fresh["is_overdue"] is True
    overdue = client.get(
        f"{BASE}/cases?overdue=true&size=100", headers=headers_for(vet)
    ).json()
    assert case["id"] in {c["id"] for c in overdue["items"]}
    assert (
        client.get(f"{BASE}/dashboard", headers=headers_for(vet)).json()[
            "overdue_tasks"
        ]
        >= 1
    )


def test_dashboard_my_tasks_ignores_cancelled(
    client, db, vet_company, colony, care_types
):
    me = make_user(db, vet_company, ["Veterinarian"])
    case = new_case(
        client,
        me,
        [colony["animals"][0].id],
        care_types["checkup"],
        assigned_to_id=str(me.id),
    )
    assert (
        client.get(f"{BASE}/dashboard", headers=headers_for(me)).json()["my_tasks"] == 1
    )
    _transition(client, me, case["id"], "cancel", reason="Not needed")
    # The addon counted `state != 'completed'`, so a cancelled task stayed.
    assert (
        client.get(f"{BASE}/dashboard", headers=headers_for(me)).json()["my_tasks"] == 0
    )


def test_sort_and_fallback(client, vet):
    assert (
        client.get(f"{BASE}/cases?sort=-number", headers=headers_for(vet)).status_code
        == 200
    )
    assert (
        client.get(f"{BASE}/cases?sort=bogus", headers=headers_for(vet)).status_code
        == 200
    )
    rows = client.get(
        f"{BASE}/cases?sort=number&size=100", headers=headers_for(vet)
    ).json()["items"]
    numbers = [r["number"] for r in rows]
    assert numbers == sorted(numbers)


def test_bulk_delete_is_manager_only(client, tech, manager, colony, care_types):
    case = new_case(client, tech, [colony["animals"][0].id], care_types["other"])
    body = {"ids": [case["id"]]}
    assert (
        client.post(
            f"{BASE}/cases/bulk-delete", headers=headers_for(tech), json=body
        ).status_code
        == 403
    )
    result = client.post(
        f"{BASE}/cases/bulk-delete", headers=headers_for(manager), json=body
    )
    assert result.status_code == 200
    assert result.json()["done_ids"] == [case["id"]]


def test_bulk_assign(client, tech, vet, colony, care_types):
    a = new_case(client, tech, [colony["animals"][0].id], care_types["other"])
    b = new_case(client, tech, [colony["animals"][1].id], care_types["other"])
    result = client.post(
        f"{BASE}/cases/bulk-assign",
        headers=headers_for(vet),
        json={"ids": [a["id"], b["id"]], "assigned_to_id": str(vet.id)},
    )
    assert result.status_code == 200
    assert set(result.json()["done_ids"]) == {a["id"], b["id"]}


def test_tenant_isolation(client, db, tech, colony, care_types):
    from api.v1.company.models import Company

    other = Company(id=uuid.uuid4(), company_name=f"Other Vet {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.commit()
    foreign_vet = make_user(db, other, ["Manager"])

    case = new_case(client, tech, [colony["animals"][0].id], care_types["checkup"])
    assert (
        client.get(
            f"{BASE}/cases/{case['id']}", headers=headers_for(foreign_vet)
        ).status_code
        == 404
    )
    # An animal from another tenant cannot be put on a case.
    response = client.post(
        f"{BASE}/cases",
        headers=headers_for(foreign_vet),
        json={
            "care_type_id": str(care_types["checkup"].id),
            "animal_ids": [str(colony["animals"][0].id)],
            "description": "x",
        },
    )
    assert response.status_code == 404


def test_overdue_sweep_is_idempotent(db, client, tech, colony, care_types, vet_company):
    from api.v1.veterinary.models import VetCase
    from api.v1.veterinary.services.cases import overdue_sweep

    case = new_case(client, tech, [colony["animals"][0].id], care_types["checkup"])
    row = db.query(VetCase).filter(VetCase.id == uuid.UUID(case["id"])).one()
    row.due_at = datetime.now(UTC) - timedelta(days=1)
    db.commit()

    first = overdue_sweep(db, company_id=vet_company.id)
    assert first >= 1
    assert overdue_sweep(db, company_id=vet_company.id) == 0


@pytest.mark.parametrize("q_field", ["number", "animal"])
def test_search(client, tech, vet, colony, care_types, q_field):
    case = new_case(client, tech, [colony["animals"][2].id], care_types["laboratory"])
    q = case["number"] if q_field == "number" else colony["animals"][2].name
    rows = client.get(f"{BASE}/cases?q={q}&size=100", headers=headers_for(vet)).json()[
        "items"
    ]
    assert case["id"] in {r["id"] for r in rows}
