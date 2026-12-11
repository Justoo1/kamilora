"""Maintenance & Equipment Register: asset numbering, the next-preventive-
maintenance-date rule (spec §3.2), the request workflow, and company scoping.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest

from core.security import generate_otp


@pytest.fixture
def category(db, seeded_company):
    from api.v1.maintenance.models import MtEquipmentCategory

    cat = MtEquipmentCategory(
        name=f"Weighing {uuid.uuid4().hex[:6]}",
        code_variable=uuid.uuid4().hex[:6].upper(),
        company_id=seeded_company.id,
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return cat


@pytest.fixture
def team(db, seeded_company):
    from api.v1.maintenance.models import MtTeam

    t = MtTeam(name=f"Team {uuid.uuid4().hex[:6]}", company_id=seeded_company.id)
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def stages(db, seeded_company):
    """New Request (not done) / Repaired (done), the two this file needs."""
    from api.v1.maintenance.models import MtStage

    new_request = MtStage(
        name=f"New Request {uuid.uuid4().hex[:6]}",
        sequence=1,
        done=False,
        company_id=seeded_company.id,
    )
    repaired = MtStage(
        name=f"Repaired {uuid.uuid4().hex[:6]}",
        sequence=3,
        done=True,
        company_id=seeded_company.id,
    )
    db.add_all([new_request, repaired])
    db.commit()
    db.refresh(new_request)
    db.refresh(repaired)
    return {"new_request": new_request, "repaired": repaired}


def _create_equipment(client, headers, *, category_id, **overrides):
    payload = {
        "name": f"Balance {uuid.uuid4().hex[:6]}",
        "category_id": str(category_id),
        "effective_date": str(date.today()),
        **overrides,
    }
    response = client.post("/maintenance/equipment", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _stage_is_done(db, stage_id: str) -> bool:
    from api.v1.maintenance.models import MtStage

    stage = db.query(MtStage).filter(MtStage.id == uuid.UUID(stage_id)).first()
    assert stage is not None
    return stage.done


def _create_request(client, headers, *, equipment_id, team_id, **overrides):
    payload = {
        "name": f"Fix it {uuid.uuid4().hex[:6]}",
        "equipment_id": str(equipment_id),
        "maintenance_team_id": str(team_id),
        **overrides,
    }
    response = client.post("/maintenance/requests", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# ── Asset numbers (spec §3.1) ────────────────────────────────────────────


def test_asset_number_format_and_increments_per_category(
    client, admin_auth_headers, category
):
    first = _create_equipment(client, admin_auth_headers, category_id=category.id)
    second = _create_equipment(client, admin_auth_headers, category_id=category.id)

    assert first["asset_number"] == f"AS-{category.code_variable}-001"
    assert second["asset_number"] == f"AS-{category.code_variable}-002"


def test_asset_number_never_reused_after_delete(
    client, db, admin_auth_headers, category
):
    from api.v1.maintenance.services.equipment import delete_equipment

    first = _create_equipment(client, admin_auth_headers, category_id=category.id)
    delete_equipment(db, uuid.UUID(first["id"]), company_id=category.company_id)

    second = _create_equipment(client, admin_auth_headers, category_id=category.id)
    assert second["asset_number"] == f"AS-{category.code_variable}-002"


def test_category_change_does_not_renumber_equipment(
    client, admin_auth_headers, category, db, seeded_company
):
    from api.v1.maintenance.models import MtEquipmentCategory

    other_category = MtEquipmentCategory(
        name="Thermometers",
        code_variable="TMP",
        company_id=seeded_company.id,
    )
    db.add(other_category)
    db.commit()
    db.refresh(other_category)

    equipment = _create_equipment(client, admin_auth_headers, category_id=category.id)
    old_number = equipment["asset_number"]

    updated = client.patch(
        f"/maintenance/equipment/{equipment['id']}",
        headers=admin_auth_headers,
        json={"category_id": str(other_category.id)},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["asset_number"] == old_number

    reassigned = client.post(
        f"/maintenance/equipment/{equipment['id']}/reassign-asset-number",
        headers=admin_auth_headers,
    )
    assert reassigned.status_code == 200, reassigned.text
    assert reassigned.json()["asset_number"] == f"AS-{other_category.code_variable}-001"
    assert reassigned.json()["asset_number"] != old_number


def test_code_variable_must_be_unique_per_company(client, admin_auth_headers, category):
    response = client.post(
        "/maintenance/categories",
        headers=admin_auth_headers,
        json={"name": "Duplicate", "code_variable": category.code_variable},
    )
    assert response.status_code == 409, response.text


def test_category_delete_blocked_when_it_has_equipment(
    client, admin_auth_headers, category
):
    _create_equipment(client, admin_auth_headers, category_id=category.id)
    response = client.delete(
        f"/maintenance/categories/{category.id}", headers=admin_auth_headers
    )
    assert response.status_code == 409, response.text
    assert "cannot delete an equipment category" in response.json()["message"]


# ── Equipment create/update rules ────────────────────────────────────────


def test_create_requires_team_when_period_is_set(client, admin_auth_headers, category):
    response = client.post(
        "/maintenance/equipment",
        headers=admin_auth_headers,
        json={
            "name": "Needs a team",
            "category_id": str(category.id),
            "effective_date": str(date.today()),
            "period": 30,
        },
    )
    assert response.status_code == 422, response.text


def test_serial_number_must_be_unique_per_company(client, admin_auth_headers, category):
    _create_equipment(
        client, admin_auth_headers, category_id=category.id, serial_no="SN-1"
    )
    response = client.post(
        "/maintenance/equipment",
        headers=admin_auth_headers,
        json={
            "name": "Dup serial",
            "category_id": str(category.id),
            "effective_date": str(date.today()),
            "serial_no": "SN-1",
        },
    )
    assert response.status_code == 409, response.text


# ── Sorting ───────────────────────────────────────────────────────────────


def test_equipment_sort_by_name_ascending_and_descending(
    client, admin_auth_headers, category
):
    for name in ("Sort Probe Charlie", "Sort Probe Alpha", "Sort Probe Bravo"):
        _create_equipment(
            client, admin_auth_headers, category_id=category.id, name=name
        )

    def names(sort: str) -> list[str]:
        items = client.get(
            f"/maintenance/equipment?search=Sort+Probe&sort={sort}&size=50",
            headers=admin_auth_headers,
        ).json()["items"]
        return [r["name"] for r in items]

    assert names("name") == [
        "Sort Probe Alpha",
        "Sort Probe Bravo",
        "Sort Probe Charlie",
    ]
    assert names("-name") == [
        "Sort Probe Charlie",
        "Sort Probe Bravo",
        "Sort Probe Alpha",
    ]


def test_equipment_unrecognized_sort_key_falls_back_instead_of_erroring(
    client, admin_auth_headers, category
):
    _create_equipment(client, admin_auth_headers, category_id=category.id)
    response = client.get(
        "/maintenance/equipment?sort=not_a_real_column", headers=admin_auth_headers
    )
    assert response.status_code == 200, response.text


def test_request_sort_by_name_ascending_and_descending(
    client, admin_auth_headers, category, team, stages
):
    equipment = _create_equipment(client, admin_auth_headers, category_id=category.id)
    for name in ("Sort Probe Charlie", "Sort Probe Alpha", "Sort Probe Bravo"):
        _create_request(
            client,
            admin_auth_headers,
            equipment_id=equipment["id"],
            team_id=team.id,
            name=name,
        )

    def names(sort: str) -> list[str]:
        items = client.get(
            f"/maintenance/requests?equipment_id={equipment['id']}&sort={sort}&size=50",
            headers=admin_auth_headers,
        ).json()["items"]
        return [r["name"] for r in items]

    assert names("name") == [
        "Sort Probe Alpha",
        "Sort Probe Bravo",
        "Sort Probe Charlie",
    ]
    assert names("-name") == [
        "Sort Probe Charlie",
        "Sort Probe Bravo",
        "Sort Probe Alpha",
    ]


def test_request_unrecognized_sort_key_falls_back_instead_of_erroring(
    client, admin_auth_headers, category, team, stages
):
    equipment = _create_equipment(client, admin_auth_headers, category_id=category.id)
    _create_request(
        client, admin_auth_headers, equipment_id=equipment["id"], team_id=team.id
    )
    response = client.get(
        "/maintenance/requests?sort=not_a_real_column", headers=admin_auth_headers
    )
    assert response.status_code == 200, response.text


# ── Next preventive-maintenance date (spec §3.2) ─────────────────────────


def test_next_action_date_anchors_on_calibration_date_plus_period(
    client, admin_auth_headers, category, team
):
    calibration = date.today() - timedelta(days=10)
    equipment = _create_equipment(
        client,
        admin_auth_headers,
        category_id=category.id,
        period=30,
        maintenance_team_id=str(team.id),
        date_of_calibration=str(calibration),
    )
    assert equipment["next_action_date"] == str(calibration + timedelta(days=30))


def test_next_action_date_is_today_when_overdue(
    client, admin_auth_headers, category, team
):
    calibration = date.today() - timedelta(days=400)
    equipment = _create_equipment(
        client,
        admin_auth_headers,
        category_id=category.id,
        period=30,
        maintenance_team_id=str(team.id),
        date_of_calibration=str(calibration),
    )
    assert equipment["next_action_date"] == str(date.today())


def test_next_action_date_pulled_in_from_a_far_future_open_request(
    client, db, admin_auth_headers, category, team, stages
):
    from api.v1.maintenance.models import MtEquipment
    from api.v1.maintenance.services.equipment import recompute_next_action_date

    equipment_data = _create_equipment(
        client,
        admin_auth_headers,
        category_id=category.id,
        period=30,
        maintenance_team_id=str(team.id),
    )
    far_future_request = _create_request(
        client,
        admin_auth_headers,
        equipment_id=equipment_data["id"],
        team_id=team.id,
        maintenance_type="preventive",
        request_date=str(date.today() + timedelta(days=200)),
    )
    assert far_future_request["request_date"] == str(date.today() + timedelta(days=200))

    equipment = (
        db.query(MtEquipment).filter(MtEquipment.id == equipment_data["id"]).first()
    )
    recompute_next_action_date(db, equipment)
    db.commit()

    # 200 days away is more than 2x the 30-day period, so it gets pulled in
    # to today + period rather than trusting the far-future open ticket.
    assert equipment.next_action_date == date.today() + timedelta(days=30)


def test_no_period_means_no_next_action_date(client, admin_auth_headers, category):
    equipment = _create_equipment(client, admin_auth_headers, category_id=category.id)
    assert equipment["next_action_date"] is None


# ── Request workflow (spec §3.4) ─────────────────────────────────────────


def test_request_defaults_derive_from_equipment(
    client, admin_auth_headers, category, team, stages, db
):
    from api.v1.users.models import User

    technician = db.query(User).first()
    equipment = _create_equipment(
        client,
        admin_auth_headers,
        category_id=category.id,
        technician_user_id=str(technician.id) if technician else None,
        maintenance_team_id=str(team.id),
    )
    request = _create_request(
        client, admin_auth_headers, equipment_id=equipment["id"], team_id=team.id
    )
    assert request["category_id"] == str(category.id)
    assert request["maintenance_team_id"] == str(team.id)
    # Lands in a non-terminal stage. Not asserting the exact stage id: this
    # shared tenant accumulates one "New Request"-like stage per test in this
    # file (all at sequence=1), so which specific row `_first_stage` happens
    # to return among ties is not itself the behaviour under test here.
    assert _stage_is_done(db, request["stage_id"]) is False


def test_stage_change_sets_close_date_when_entering_a_done_stage(
    client, admin_auth_headers, category, team, stages
):
    equipment = _create_equipment(client, admin_auth_headers, category_id=category.id)
    request = _create_request(
        client, admin_auth_headers, equipment_id=equipment["id"], team_id=team.id
    )
    assert request["close_date"] is None

    moved = client.post(
        f"/maintenance/requests/{request['id']}/stage",
        headers=admin_auth_headers,
        json={"stage_id": str(stages["repaired"].id)},
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["close_date"] == str(date.today())
    assert moved.json()["stage_id"] == str(stages["repaired"].id)


def test_cancel_and_reopen_request(
    client, db, admin_auth_headers, category, team, stages
):
    equipment = _create_equipment(client, admin_auth_headers, category_id=category.id)
    request = _create_request(
        client, admin_auth_headers, equipment_id=equipment["id"], team_id=team.id
    )

    cancelled = client.post(
        f"/maintenance/requests/{request['id']}/cancel", headers=admin_auth_headers
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["archive"] is True

    reopened = client.post(
        f"/maintenance/requests/{request['id']}/reopen", headers=admin_auth_headers
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["archive"] is False
    assert _stage_is_done(db, reopened.json()["stage_id"]) is False


def test_equipment_with_requests_cannot_be_deleted(
    client, admin_auth_headers, category, team, stages
):
    equipment = _create_equipment(client, admin_auth_headers, category_id=category.id)
    _create_request(
        client, admin_auth_headers, equipment_id=equipment["id"], team_id=team.id
    )
    response = client.delete(
        f"/maintenance/equipment/{equipment['id']}", headers=admin_auth_headers
    )
    assert response.status_code == 409, response.text


# ── Bulk delete (per-row result) ─────────────────────────────────────────


def test_bulk_delete_equipment_reports_per_row_failures(
    client, admin_auth_headers, category, team, stages
):
    deletable = _create_equipment(client, admin_auth_headers, category_id=category.id)
    blocked = _create_equipment(client, admin_auth_headers, category_id=category.id)
    _create_request(
        client, admin_auth_headers, equipment_id=blocked["id"], team_id=team.id
    )

    response = client.post(
        "/maintenance/equipment/bulk-delete",
        headers=admin_auth_headers,
        json={"ids": [deletable["id"], blocked["id"]]},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["deleted_ids"] == [deletable["id"]]
    assert len(result["failed"]) == 1
    assert result["failed"][0]["id"] == blocked["id"]

    still_there = client.get(
        f"/maintenance/equipment/{blocked['id']}", headers=admin_auth_headers
    )
    assert still_there.status_code == 200


# ── Company scoping ──────────────────────────────────────────────────────


def _admin_headers_for(client, db, company):
    from api.v1.users.models import User

    email = f"mt_admin_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.is_admin = True
    user.company_id = company.id
    db.commit()

    response = client.post(
        "/auth/token", data={"username": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def other_company(db):
    from api.v1.company.models import Company

    existing = (
        db.query(Company)
        .filter(Company.company_name == "Maintenance Other Tenant")
        .first()
    )
    if existing:
        return existing
    company = Company(id=uuid.uuid4(), company_name="Maintenance Other Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def test_equipment_is_scoped_to_the_callers_own_company(
    client, db, admin_auth_headers, category, other_company
):
    equipment = _create_equipment(client, admin_auth_headers, category_id=category.id)
    other_headers = _admin_headers_for(client, db, other_company)

    cross_tenant_read = client.get(
        f"/maintenance/equipment/{equipment['id']}", headers=other_headers
    )
    assert cross_tenant_read.status_code == 404

    their_list = client.get("/maintenance/equipment", headers=other_headers)
    assert equipment["id"] not in [item["id"] for item in their_list.json()["items"]]
